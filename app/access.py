# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.

"""Who is signed in, which roles they hold, and the decorators that refuse everybody else.

Roles are worked out per request from the session, the configuration and what is read from the roster
and the directory (`app.offices`, `app.admins`), and never stored on the session: a uid taken off the
configured list loses the role on the next request, and one taken out of a group or an office on the next
reading, rather than when the cookie expires. There are two exceptions, and each stores a choice, never a grant. The
end-to-end harness's test login names the roles it wants (see `e2e_login` in app/client/routes.py),
honoured only while SR_E2E is set, which no deployed instance sets. And an admin on an instance in
dev mode may choose to act as a secretarial role, to test what that role sees (`assumed_roles_of`):
the choice is kept on the session, and honoured only while the person is still an admin.
"""

from __future__ import annotations

import dataclasses
import functools
import os
import urllib.parse
from typing import TYPE_CHECKING, Any, Final

import asfquart.session
import quart
from asfquart.auth import AuthenticationFailed, Requirements
from asfquart.base import ASFQuartException

from app import admins, config, offices
from app.models.role import Role

if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import NoReturn

E2E_ROLES_KEY = "e2e_roles"
"""Where the test login keeps the roles it was asked for, in the session's metadata."""

OFFICES_UNREAD: Final = (
    "Secretary records has not been able to read from the roster who holds the Secretary's offices yet: try again in a"
    " minute"
)
"""What a route that needs an office answers, 503, before the roster's org chart has been read once (app.offices)."""

ADMINS_UNREAD: Final = (
    "Secretary records has not been able to read from the directory who the admins are yet: try again in a minute"
)
"""What a route that needs the admin role answers, 503, before the directory's groups have been read once
(app.admins)."""

ASSUMED_ROLES_KEY = "assumed_roles"
"""Where an admin in dev mode keeps the role they chose to act as, in the session's metadata."""

ASSUMABLE: Final[dict[Role, str]] = {
    Role.SECRETARY: "Secretary",
    Role.SECRETARIAL_TEAM: "Secretarial team",
}
"""The roles an admin may act as in dev mode, and what each is called. Never Admin itself: the admin stays one,
so that what an admin is refused stays true to test."""


def e2e_enabled() -> bool:
    """Whether the dev-only routes and the roles the test login grants are live."""
    return os.environ.get("SR_E2E") == "1"


@dataclasses.dataclass(frozen=True)
class User:
    uid: str
    fullname: str
    roles: frozenset[Role]
    assumed: frozenset[Role] = frozenset()
    """The roles in `roles` that this admin chose to act as, in dev mode, and does not hold."""

    def has_role(self, role: Role) -> bool:
        return role in self.roles

    def has_any_role(self, roles: Sequence[Role]) -> bool:
        return any(role in self.roles for role in roles)

    @property
    def sorted_roles(self) -> list[str]:
        """The roles in the order the enum declares them, for a page to list."""
        return [str(role) for role in Role if role in self.roles]


def roles_of(client_session: asfquart.session.ClientSession) -> frozenset[Role]:
    """What the person holds on this request: their own roles, and those an admin in dev mode acts as."""
    held = _held_roles_of(client_session)
    return held | assumed_roles_of(client_session, held)


def assumed_roles_of(
    client_session: asfquart.session.ClientSession, held: frozenset[Role] | None = None
) -> frozenset[Role]:
    """The roles an admin chose to act as, or none. Only on an instance in dev mode, whose banner says it holds
    no production data, and only for somebody who is an admin on this request: a choice outlives the cookie's
    admin only until the next request. A name that is not an assumable role is ignored."""
    if not config.get().base.dev_mode:
        return frozenset()
    if Role.ADMIN not in (_held_roles_of(client_session) if held is None else held):
        return frozenset()
    chosen = (client_session.metadata or {}).get(ASSUMED_ROLES_KEY, [])
    if not isinstance(chosen, list):
        return frozenset()
    return frozenset(role for role in ASSUMABLE if str(role) in chosen)


def _held_roles_of(client_session: asfquart.session.ClientSession) -> frozenset[Role]:
    uid = str(client_session.uid)
    # the Secretary's offices as the roster's record has them, read from it (app.offices); the team configured
    roles: set[Role] = set(offices.roles_of(uid))
    if uid in config.get().roles.secretarial_team:
        roles.add(Role.SECRETARIAL_TEAM)
    # Tooling maintains the instance, as in BAT; infra-root may too: the members of the directory's groups
    # (app.admins), and not what the session says of the PMCs somebody is on
    if admins.is_admin(uid):
        roles.add(Role.ADMIN)

    if e2e_enabled():
        for name in (client_session.metadata or {}).get(E2E_ROLES_KEY, []):
            try:
                roles.add(Role(name))
            except ValueError:
                continue

    return frozenset(roles)


async def current_user() -> User | None:
    try:
        client_session = await asfquart.session.read()
    except ASFQuartException as ex:
        # Credentials asfquart takes no login by are somebody not signed in: a Basic header, since asfquart 0.2
        # leaves Basic off, is a 401, and a scheme it has no login for at all is a 501
        if ex.errorcode not in (401, 501):
            raise
        return None
    # Secretary records keeps no server-side session store, so what is read is a ClientSession or nothing
    if not isinstance(client_session, asfquart.session.ClientSession):
        return None
    return User(
        uid=str(client_session.uid),
        fullname=str(client_session.fullname or client_session.uid),
        roles=roles_of(client_session),
        assumed=assumed_roles_of(client_session),
    )


async def user_or_abort() -> User:
    """The signed-in user, or a 401 - which asfquart answers by sending the browser to sign in."""
    user = await current_user()
    if user is None:
        raise AuthenticationFailed(Requirements.E_NOT_LOGGED_IN, errorcode=401)
    return user


def role_refusal(roles: Sequence[Role], to: str) -> str:
    """ "Only users with role 'secretary' can file a document", for any number of roles."""
    named = [f"'{role}'" for role in roles]
    listed = named[0] if len(named) == 1 else f"{', '.join(named[:-1])} or {named[-1]}"
    return f"Only users with role {listed} can {to}"


def refuse(roles: Sequence[Role], to: str) -> NoReturn:
    """Refuse somebody who holds none of `roles`: 403 - or 503, where what makes them hold one has not been read yet
    (`app.admins`, `app.offices`), which does not say that they may not."""
    if admins.unread() and Role.ADMIN in roles:
        quart.abort(503, description=ADMINS_UNREAD)
    if offices.unread() and Role.SECRETARY in roles:
        quart.abort(503, description=OFFICES_UNREAD)
    quart.abort(403, description=role_refusal(roles, to))


def require_role(*roles: Role, to: str):
    """Refuse anyone holding none of `roles`, before the route body runs.

    `to` completes the refusal - `to="file a document"` - so the message reads as the thing
    being refused rather than as the check that refused it. Every mutating route carries one
    (REQUIREMENTS.md, section 5), and so does every route that reads the queue (R-1).

    It aborts rather than returning a body, so that each blueprint answers in its own idiom: the
    API as text, the pages through the client's 403 page. Innermost of a route's decorators,
    under any `quart_schema` ones, which inspect the function they wrap.
    """
    if not roles:
        raise ValueError("require_role needs at least one role")

    def decorator(func):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs) -> Any:
            user = await user_or_abort()
            if not user.has_any_role(roles):
                refuse(roles, to)
            return await func(*args, **kwargs)

        return wrapper

    return decorator


def cross_site() -> bool:
    """Whether another site's page sent this request: a form post needs no CORS, so a page anywhere could make
    its visitors post to a route that takes one."""
    site = quart.request.headers.get("Sec-Fetch-Site")
    if site is not None:
        return site not in ("same-origin", "none")
    origin = quart.request.headers.get("Origin")
    return origin is not None and urllib.parse.urlsplit(origin).netloc != quart.request.host

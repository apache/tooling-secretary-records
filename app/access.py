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
"""Who is signed in, which roles they hold, and the source of those roles for the library's gate (`asfauthz`).

The gate is the library's (`asfauthz.quart.access.require_role`). It asks `Roles` over the source here, at each
request, so what makes somebody hold a role is read again for each check: a uid taken off the configured list loses
the role on the next request, and one taken out of a group or an office on the next reading (`app.admins`,
`app.offices`), rather than when the cookie expires. Until the first reading of either, the source says so
(`Holding.unread`), and a check that would refuse for lack of that role answers 503 and not 403.

There are two exceptions to roles worked out per request, and each stores a choice, never a grant. The end-to-end
harness's test login names the roles it wants (see `e2e_login` in app/client/routes.py), honoured only while SR_E2E
is set, which no deployed instance sets. And an admin on an instance in dev mode may choose to act as a secretarial
role, to test what that role sees (`holding_of`): the choice is kept on the session, and honoured only while the
person is still an admin. Both are read from the session of the request, and only where it is the uid's asked about.
"""

from __future__ import annotations

import dataclasses
import os
import urllib.parse
from typing import TYPE_CHECKING, Any, Final

import asfquart
import quart
from asfauthz.quart import access as gate
from asfauthz.quart.session import UserSession, get_dropped_roles
from asfauthz.roles import Holding, Roles
from asfquart.auth import AuthenticationFailed, Requirements

from app import admins, config, offices
from app.models.role import ROLES, Role

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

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


def holding_of(uid: str, metadata: Mapping[str, Any] | None = None) -> Holding:
    """What `uid` holds on this request: their own roles, those an admin in dev mode acts as, and the roles whose
    holders have not been read yet. `metadata` is the session's, where the session is the uid's."""
    metadata = metadata or {}
    roles: set[Role] = set(offices.roles_of(uid))
    if uid in config.get().roles.secretarial_team:
        roles.add(Role.SECRETARIAL_TEAM)
    # Tooling maintains the instance, as in BAT; infra-root may too: the members of the directory's groups
    # (app.admins), and not what the session says of the PMCs somebody is on
    if admins.is_admin(uid):
        roles.add(Role.ADMIN)
    if e2e_enabled():
        for name in metadata.get(E2E_ROLES_KEY, []):
            try:
                role = Role(name)
            except ValueError:
                continue
            if role in ROLES:
                roles.add(role)
    held = frozenset(roles)
    unread = {
        **({Role.SECRETARY: OFFICES_UNREAD} if offices.unread() else {}),
        **({Role.ADMIN: ADMINS_UNREAD} if admins.unread() else {}),
    }
    return Holding(roles=held, assumed=_assumed(held, metadata), unread=unread)


def _assumed(held: frozenset[Role], metadata: Mapping[str, Any]) -> frozenset[Role]:
    """The roles an admin chose to act as, or none. Only on an instance in dev mode, whose banner says it holds
    no production data, and only for somebody who is an admin on this request: a choice outlives the cookie's
    admin only until the next request. A name that is not an assumable role is ignored."""
    if not config.get().base.dev_mode or Role.ADMIN not in held:
        return frozenset()
    chosen = metadata.get(ASSUMED_ROLES_KEY, [])
    if not isinstance(chosen, list):
        return frozenset()
    return frozenset(role for role in ASSUMABLE if str(role) in chosen)


def _metadata_of(uid: str) -> Mapping[str, Any]:
    """The metadata of the signed-in session, where it is `uid`'s: where the test login and the choice to act as a
    role are kept. The cookie's own session, as `asfauthz` reads the roles a session dropped."""
    if not quart.has_request_context():
        return {}
    raw = quart.session.get(asfquart.APP.app_id)  # pyright: ignore [reportAttributeAccessIssue]
    if not isinstance(raw, dict) or str(raw.get("uid")) != uid:  # pyright: ignore [reportUnknownMemberType]
        return {}
    metadata = raw.get("metadata")  # pyright: ignore [reportUnknownMemberType, reportUnknownVariableType]
    return metadata if isinstance(metadata, dict) else {}  # pyright: ignore [reportUnknownVariableType]


class _Source:
    """The roles of everybody signed in: each holds what `holding_of` says, which may be nothing. No uid is unknown
    here, so a person with no role is refused with the roles named, and may still ask who they are (`/api/me`)."""

    def holding(self, uid: str) -> Holding:
        return holding_of(uid, _metadata_of(uid))


def roles() -> Roles:
    return Roles(_Source())


def serve() -> None:
    """Answer every role check of the library's gate from this source."""
    gate.serve_roles(roles)


async def current_user() -> User | None:
    user_session = await UserSession.create()
    client = user_session.client_session
    if client is None:
        return None
    uid = str(client.uid)
    held = gate.roles().without(get_dropped_roles())
    mine = frozenset(role for role in ROLES if held.holds(uid, role))
    return User(
        uid=uid,
        fullname=str(client.fullname or uid),
        roles=mine,
        assumed=frozenset(role for role in mine if not held.holds_of_record(uid, role)),
    )


async def user_or_abort() -> User:
    """The signed-in user, or a 401 - which asfquart answers by sending the browser to sign in."""
    user = await current_user()
    if user is None:
        raise AuthenticationFailed(Requirements.E_NOT_LOGGED_IN, errorcode=401)
    return user


def cross_site() -> bool:
    """Whether another site's page sent this request: a form post needs no CORS, so a page anywhere could make
    its visitors post to a route that takes one."""
    site = quart.request.headers.get("Sec-Fetch-Site")
    if site is not None:
        return site not in ("same-origin", "none")
    origin = quart.request.headers.get("Origin")
    return origin is not None and urllib.parse.urlsplit(origin).netloc != quart.request.host

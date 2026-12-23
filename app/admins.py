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
"""Who is an admin, as the directory's groups have them (#46): the members of `cn=infrastructure-root` and
`cn=tooling` (`GET /api/directory/groups/<cn>/members`, apache/tooling-directory), as BAT core, the directory and the
roster read their admins. The session says who somebody is, and no longer whether they are an admin.

The admins are read as `app.offices` reads the holders of the offices (`app.readings`): as the app starts serving,
every hour, and every minute while the last reading failed or none has succeeded. The route asks the directory by
the JWT this service signs. A reading that fails keeps what was read last. Until the first succeeds nobody can be
said to be an admin or not, and a route that needs the role answers 503 (`asfauthz`'s `require_role`, by
`Holding.unread`) rather than the 403 of somebody who may not. Without a directory (`directory` unset) nobody is an
admin, and nothing is read.
"""

from __future__ import annotations

import dataclasses
import logging
from typing import TYPE_CHECKING, Any, Final

from asfauthz.quart import service_http

from app import config, readings

if TYPE_CHECKING:
    import quart

_LOGGER: Final = logging.getLogger(__name__)

GROUPS: Final = ("infrastructure-root", "tooling")
"""The groups an admin is a member of: Tooling maintains the instance, and infrastructure root may too."""

STALE_SECONDS: Final = 60
"""How soon the admins are read again while `stale`: a directory that restarted with this service answers in
a minute."""

FRESH_SECONDS: Final = 3600
"""How often the admins are read again otherwise: a member taken out of a group loses the role within the hour -
where the directory answers. A reading that fails keeps what was read last, for as long as it fails."""

FIRST_READING_SECONDS: Final = 10.0
"""How long the app's startup waits for the first reading: a directory that does not answer then is read again in a
minute, and the app serves meanwhile."""


@dataclasses.dataclass
class _Read:
    admins: frozenset[str] | None = None
    """The uids in the groups; None until the first reading succeeds."""
    failed: bool = False
    """Whether the last reading failed."""


_READ: Final = _Read()


def unread() -> bool:
    """Whether the admins have never been read: nobody can be said to be an admin, or not."""
    return _READ.admins is None


def stale() -> bool:
    """Whether to read the admins again soon: never read, or the last reading failed."""
    return _READ.admins is None or _READ.failed


def is_admin(uid: str) -> bool:
    """Whether `uid` is in one of the groups, as last read: nobody is until the first reading (`unread`)."""
    return uid in (_READ.admins or ())


def said() -> str:
    """Who the admins are, in words, for the server status page."""
    if config.get().directory is None:
        return "nobody: no directory is configured"
    if _READ.admins is None:
        return "not read from the directory yet"
    held = ", ".join(sorted(_READ.admins)) or "nobody, as the directory has it"
    return f"{held} (the directory's last reading failed)" if _READ.failed else held


def members_in(answer: Any) -> frozenset[str]:
    """The uids a group's route answers. `ValueError` for an answer that is not a list of them."""
    if not isinstance(answer, list) or not all(isinstance(uid, str) for uid in answer):
        raise ValueError("a group's members are not a list of uids")
    return frozenset(answer)


async def refresh() -> None:
    """Read the admins again. A reading that fails keeps what was read last, and is logged."""
    directory = service_http.remote("directory")
    if directory is None:
        _READ.admins, _READ.failed = frozenset(), False
        return
    try:
        found: set[str] = set()
        for group in GROUPS:
            found |= members_in(await directory.get("api", "directory", "groups", group, "members"))
        if not found:
            # an empty answer, from a directory that could not read LDAP or from a stub, would take every admin away
            raise ValueError("both groups are empty: not the directory's answer")
        _READ.admins, _READ.failed = frozenset(found), False
    except (service_http.UnavailableError, service_http.RefusedError, ValueError) as error:
        _READ.failed = True
        _LOGGER.warning(
            "the admins were not read again, %s: %s: %s",
            readings.then(_READ.admins is not None, STALE_SECONDS),
            type(error).__name__,
            error,
        )


async def _refresh_guarded() -> None:
    await readings.guarded(refresh, _failed, "the admins")


def _failed() -> None:
    _READ.failed = True


async def read_again_while_serving() -> None:
    """Until cancelled: the admins read again every `STALE_SECONDS` while `stale`, and every `FRESH_SECONDS`
    otherwise."""
    await readings.again(stale, _refresh_guarded, lambda: STALE_SECONDS, lambda: FRESH_SECONDS)


def _before() -> None:
    if config.get().directory is None:
        _LOGGER.warning("no directory is configured (directory.url): nobody is an admin")


def _timed_out() -> None:
    _READ.failed = True
    _LOGGER.warning("the admins were not read within %ss", FIRST_READING_SECONDS)


def setup(app: quart.Quart) -> None:
    """Read the admins while the app serves: the first reading as it starts serving, waited for up to
    `FIRST_READING_SECONDS`, and the later ones in the background until it shuts down."""
    readings.serve(
        app,
        readings.Notes(before=_before, timed_out=_timed_out),
        first=_refresh_guarded,
        first_seconds=lambda: FIRST_READING_SECONDS,
        later=read_again_while_serving,
    )

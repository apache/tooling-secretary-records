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
"""Who holds the Secretary's offices, as the roster's record has them (REQUIREMENTS.md, R-3; #43): the holder of
the Secretary's office and of the Assistant Secretary's, read from the roster's public org chart
(`GET /api/roster/orgchart`, apache/tooling-roster). The secretarial team is not an office: it stays a configured
list (`roles.secretarial_team`).

The holders are read, not asked at each check: a check is synchronous, and the roster is another service. They are
read as the app starts serving - waited for, for up to `FIRST_READING_SECONDS`, since the org chart is a public route
that asks nothing of this service - then every hour, and every minute while the last reading failed or none has
succeeded (`stale`). A reading that fails keeps what was read last. Until the first succeeds nobody can be said to
hold an office or not, and a route that needs one answers 503 (`access.require_role`) rather than the 403 of somebody
who may not. Without a roster (`roster` unset) nobody holds an office, and nothing is read.
"""

from __future__ import annotations

import asyncio
import dataclasses
import html
import logging
import re
from typing import TYPE_CHECKING, Any, Final

import aiohttp

from app import config
from app.models.role import Role

if TYPE_CHECKING:
    import quart

_LOGGER: Final = logging.getLogger(__name__)

OFFICES: Final[dict[str, Role]] = {"Secretary": Role.SECRETARY, "Assistant Secretary": Role.ASSISTANT_SECRETARY}
"""The roster's offices by the name it gives them, as the roster's own roles read them, and the role each holder
holds here."""

VACANT: Final = "notinavail"
"""The uid the roster's record keeps for a seat nobody holds: never a holder."""

STALE_SECONDS: Final = 60
"""How soon the holders are read again while `stale`: a roster that restarted with this service answers in a
minute, and until they are read a route that needs an office answers 503."""

FRESH_SECONDS: Final = 3600
"""How often the holders are read again otherwise: the board appoints an officer at a meeting, monthly."""

FIRST_READING_SECONDS: Final = 10.0
"""How long the app's startup waits for the first reading: a roster that does not answer then is read again in a
minute, and the app serves meanwhile."""

_TIMEOUT: Final = aiohttp.ClientTimeout(total=15)
_ERROR_BODY_BYTES: Final = 4096
"""How much of an answer that is not the chart is read: enough to quote, and bounded for `_TITLE`, which scans it."""
_HTML_PAGE: Final = re.compile(r"\s*<(?:!doctype\s+html|html)\b", re.IGNORECASE)
_TITLE: Final = re.compile(r"<title\b[^>]*>(.*?)</title\s*>", re.IGNORECASE | re.DOTALL)


@dataclasses.dataclass
class _Read:
    holders: dict[Role, frozenset[str]] | None = None
    """The holders of each office, by the role it gives; None until the first reading succeeds."""
    failed: bool = False
    """Whether the last reading failed."""


_READ: Final = _Read()


class UnreadError(Exception):
    """The roster's org chart could not be read, or not as the roster answers it."""


def unread() -> bool:
    """Whether the holders have never been read: nobody can be said to hold an office, or not."""
    return _READ.holders is None


def stale() -> bool:
    """Whether to read the holders again soon: never read, or the last reading failed."""
    return _READ.holders is None or _READ.failed


def said(role: Role) -> str:
    """Who holds the office that gives `role`, in words, for the server status page."""
    if config.get().roster is None:
        return "nobody: no roster is configured"
    if _READ.holders is None:
        return "not read from the roster yet"
    held = ", ".join(sorted(_READ.holders.get(role, ()))) or "nobody, as the roster has it"
    return f"{held} (the roster's last reading failed)" if _READ.failed else held


def roles_of(uid: str) -> frozenset[Role]:
    """The offices `uid` holds, as last read: none until the first reading (`unread`)."""
    return frozenset(role for role, holders in (_READ.holders or {}).items() if uid in holders)


def holders_in(chart: Any) -> dict[Role, frozenset[str]]:
    """The holders of each office the chart names, but the vacancy: every entry of an office's name, as the roster's
    own roles read them. `UnreadError` for an answer that is not the roster's chart, which always has the board."""
    if not isinstance(chart, list):
        raise UnreadError(f"the org chart is not a list: {type(chart).__name__}")
    found: dict[Role, set[str]] = {}
    board = False
    for entry in chart:
        if not isinstance(entry, dict):
            raise UnreadError(f"an entry of the org chart is not an object: {type(entry).__name__}")
        board = board or entry.get("kind") == "board"
        name = entry.get("name")
        role = OFFICES.get(name) if isinstance(name, str) else None
        holder = entry.get("holder")
        if role is not None and isinstance(holder, str) and holder and holder != VACANT:
            found.setdefault(role, set()).add(holder)
    if not board:
        # an empty list from a proxy or a stub would otherwise take both offices away until the next hourly reading
        raise UnreadError("the org chart has no board: not the roster's answer")
    return {role: frozenset(holders) for role, holders in found.items()}


def _words(text: str) -> str:
    """What an answer says: the title of an HTML page, which is what a proxy answers while the roster starts, or the
    answer as it is."""
    title = _TITLE.search(text) if _HTML_PAGE.match(text) else None
    return " ".join(html.unescape(title.group(1)).split()) or text if title else text


async def _chart(url: str) -> Any:
    async with (
        aiohttp.ClientSession(timeout=_TIMEOUT) as session,
        session.get(f"{url}/api/roster/orgchart") as answer,
    ):
        if answer.status != 200:
            # 503 before the roster has read its record: it says so in words, which are kept for the log
            said = (await answer.content.read(_ERROR_BODY_BYTES)).decode("utf-8", errors="replace")
            raise UnreadError(f"the roster answered {answer.status}: {_words(said)[:200]}")
        return await answer.json(content_type=None)


async def refresh() -> None:
    """Read the holders again. A reading that fails keeps what was read last, and is logged."""
    roster = config.get().roster
    if roster is None:
        _READ.holders, _READ.failed = {}, False
        return
    try:
        _READ.holders = holders_in(await _chart(roster.url))
        _READ.failed = False
    except (aiohttp.ClientError, TimeoutError, ValueError, UnreadError) as error:
        _READ.failed = True
        _LOGGER.warning(
            "the holders of the Secretary's offices were not read again, %s and the next reading is in %d s: %s: %s",
            "the last reading stands" if _READ.holders is not None else "there is no reading yet",
            STALE_SECONDS,
            type(error).__name__,
            error,
        )


async def _refresh_guarded() -> None:
    try:
        await refresh()
    except Exception:
        # one reading that fails as nothing expected does not end the ones after it
        _LOGGER.exception("the holders of the Secretary's offices could not be read again")
        _READ.failed = True


async def read_again_while_serving() -> None:
    """Until cancelled: the holders read again every `STALE_SECONDS` while `stale`, and every `FRESH_SECONDS`
    otherwise."""
    while True:
        await asyncio.sleep(STALE_SECONDS if stale() else FRESH_SECONDS)
        await _refresh_guarded()


def setup(app: quart.Quart) -> None:
    """Read the holders while the app serves: the first reading as it starts serving, waited for up to
    `FIRST_READING_SECONDS`, and the later ones in the background until it shuts down."""
    reading: list[asyncio.Task[None]] = []

    @app.before_serving
    async def start_reading() -> None:
        if config.get().roster is None:
            _LOGGER.warning("no roster is configured (roster.url): nobody holds the Secretary's offices")
        try:
            await asyncio.wait_for(_refresh_guarded(), FIRST_READING_SECONDS)
        except TimeoutError:
            _READ.failed = True
            _LOGGER.warning("the holders of the Secretary's offices were not read within %ss", FIRST_READING_SECONDS)
        reading.append(asyncio.ensure_future(read_again_while_serving()))

    @app.after_serving
    async def stop_reading() -> None:
        for task in reading:
            task.cancel()
        await asyncio.gather(*reading, return_exceptions=True)
        reading.clear()

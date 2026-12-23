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
"""What this service reads from another service and keeps, as the app serves (`app.offices`, `app.admins`): read once
as the app starts serving - waited for, for a while - then in the background until it shuts down, every hour, and
sooner while the last reading failed. What reads it, and what a failed reading keeps, is the caller's."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Final, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    import quart

_LOGGER: Final = logging.getLogger(__name__)


def then(kept: bool, seconds: float) -> str:
    """What a log of a reading that failed goes on to say: whether a reading stands, and when the next is."""
    standing = "the last reading stands" if kept else "there is no reading yet"
    return f"{standing} and the next reading is in {seconds:g} s"


async def guarded(refresh: Callable[[], Awaitable[None]], failed: Callable[[], None], what: str) -> None:
    """`refresh`, where one reading that fails as nothing expected does not end the ones after it: it is logged as
    `what` could not be read again, and `failed` says so."""
    try:
        await refresh()
    except Exception:
        _LOGGER.exception("%s could not be read again", what)
        failed()


async def again(
    stale: Callable[[], bool],
    refresh: Callable[[], Awaitable[None]],
    stale_seconds: Callable[[], float],
    fresh_seconds: Callable[[], float],
) -> None:
    """Until cancelled: `refresh` every `stale_seconds()` while `stale()`, and every `fresh_seconds()` otherwise."""
    while True:
        await asyncio.sleep(stale_seconds() if stale() else fresh_seconds())
        await refresh()


class Notes(NamedTuple):
    """What a reading says as the app starts serving."""

    before: Callable[[], None]
    """Before the first reading: that nothing is configured to read from, say."""
    timed_out: Callable[[], None]
    """Where the first reading is not done in time."""


def serve(
    app: quart.Quart,
    notes: Notes,
    *,
    first: Callable[[], Awaitable[None]],
    first_seconds: Callable[[], float],
    later: Callable[[], Awaitable[None]],
) -> None:
    """Read while the app serves: `notes.before`, then the first reading as it starts serving, waited for up to
    `first_seconds()` and, where that passes, `notes.timed_out`; and `later` in the background until it shuts down."""
    reading: list[asyncio.Task[None]] = []

    @app.before_serving
    async def start_reading() -> None:
        notes.before()
        try:
            await asyncio.wait_for(first(), first_seconds())
        except TimeoutError:
            notes.timed_out()
        reading.append(asyncio.ensure_future(later()))

    @app.after_serving
    async def stop_reading() -> None:
        for task in reading:
            task.cancel()
        await asyncio.gather(*reading, return_exceptions=True)
        reading.clear()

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
"""What a service reads from another as the app serves (`app.readings`): the first reading is waited for, and a
reading that is not done in time is said so; the later ones run until the app stops."""

from __future__ import annotations

import asyncio

import quart

from app import readings


async def test_the_first_reading_is_waited_for_and_the_later_ones_stop_with_the_app() -> None:
    said: list[str] = []
    stopped: list[str] = []

    async def too_slow() -> None:
        await asyncio.sleep(10)

    async def later() -> None:
        said.append("later")
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            stopped.append("later")
            raise

    app = quart.Quart(__name__)
    readings.serve(
        app,
        readings.Notes(before=lambda: said.append("before"), timed_out=lambda: said.append("timed out")),
        first=too_slow,
        first_seconds=lambda: 0.01,
        later=later,
    )

    async with app.test_app():
        await asyncio.sleep(0)
        assert said == ["before", "timed out", "later"], "the app serves once the first reading has had its time"
        assert not stopped

    assert stopped == ["later"], "and the later readings end with it"


async def test_a_first_reading_done_in_time_is_no_timeout() -> None:
    said: list[str] = []

    async def quick() -> None:
        said.append("read")

    async def later() -> None:
        await asyncio.sleep(10)

    app = quart.Quart(__name__)
    readings.serve(
        app,
        readings.Notes(before=lambda: said.append("before"), timed_out=lambda: said.append("timed out")),
        first=quick,
        first_seconds=lambda: 5,
        later=later,
    )

    async with app.test_app():
        pass

    assert said == ["before", "read"]

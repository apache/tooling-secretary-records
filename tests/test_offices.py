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
"""Who holds the Secretary's offices (`app.offices`, #43): the holders of the Secretary's and the Assistant Secretary's
offices, read from the roster's public org chart - the suite's stand-in answers it (tests/fakes/roster.py), with `ada`
and `bea` - and a 503, not a 403, where a route needs an office before the chart has been read once."""

from __future__ import annotations

import asyncio
from typing import Any

import asfquart.session
import pytest

from app import access, config, offices
from app.models.role import Role
from tests.fakes import roster


def _session(uid: str) -> asfquart.session.ClientSession:
    return asfquart.session.ClientSession({"uid": uid, "fullname": uid, "pmcs": [], "isMember": True})


@pytest.fixture
def unread(monkeypatch) -> None:
    """Nothing read yet: the holders are module state, which an earlier test's app may have filled."""
    monkeypatch.setattr(offices, "_READ", offices._Read())


def _nowhere() -> str:
    import socket

    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{unused.getsockname()[1]}"


async def test_the_holders_of_the_two_offices_hold_their_roles(app, unread) -> None:
    async with app.app_context():
        await offices.refresh()

    assert not offices.stale()
    assert access.roles_of(_session("ada")) == {Role.SECRETARY}
    assert access.roles_of(_session("bea")) == {Role.ASSISTANT_SECRETARY}
    assert access.roles_of(_session("dan")) == frozenset(), "the President holds no role here"


def test_a_vacancy_is_nobody_and_an_answer_that_is_no_chart_is_unread() -> None:
    chart = [
        *roster.ORGCHART[:2],
        {**roster.ORGCHART[2], "holder": offices.VACANT},
        {**roster.ORGCHART[3], "holder": None},
    ]

    assert offices.holders_in(chart) == {}
    with pytest.raises(offices.UnreadError):
        offices.holders_in({"error": "not a chart"})
    with pytest.raises(offices.UnreadError):
        offices.holders_in(["not an entry"])


async def test_a_reading_that_fails_keeps_what_was_read_last(app, unread, monkeypatch) -> None:
    async with app.app_context():
        await offices.refresh()
        monkeypatch.setattr(config.get().roster, "url", _nowhere())
        await offices.refresh()

    assert offices.stale(), "read again soon"
    assert access.roles_of(_session("ada")) == {Role.SECRETARY}
    assert offices.said(Role.SECRETARY) == "ada (the roster's last reading failed)"


async def test_without_a_roster_nobody_holds_an_office_and_nothing_is_read(app, unread, monkeypatch) -> None:
    monkeypatch.setattr(config.get(), "roster", None)

    async with app.app_context():
        await offices.refresh()

    assert not offices.stale()
    assert access.roles_of(_session("ada")) == frozenset()
    assert offices.said(Role.SECRETARY) == "nobody, as the roster has it"


@pytest.mark.parametrize(("stale", "read"), [(True, True), (False, False)], ids=["stale", "fresh"])
async def test_the_holders_are_read_again_soon_only_while_stale(monkeypatch, stale, read) -> None:
    readings: list[None] = []

    async def refresh() -> None:
        readings.append(None)

    monkeypatch.setattr(offices, "STALE_SECONDS", 0)
    monkeypatch.setattr(offices, "FRESH_SECONDS", 3600)
    monkeypatch.setattr(offices, "refresh", refresh)
    monkeypatch.setattr(offices, "stale", lambda: stale)

    looping = asyncio.ensure_future(offices.read_again_while_serving())
    await asyncio.sleep(0.05)
    looping.cancel()
    with pytest.raises(asyncio.CancelledError):
        await looping

    assert bool(readings) is read


async def test_a_reading_that_fails_as_nothing_expected_does_not_end_the_ones_after_it(monkeypatch) -> None:
    readings: list[None] = []

    async def refresh() -> None:
        readings.append(None)
        if len(readings) == 1:
            raise RuntimeError("unexpected")

    monkeypatch.setattr(offices, "STALE_SECONDS", 0)
    monkeypatch.setattr(offices, "refresh", refresh)
    monkeypatch.setattr(offices, "stale", lambda: True)

    looping = asyncio.ensure_future(offices.read_again_while_serving())
    await asyncio.sleep(0.05)
    looping.cancel()
    with pytest.raises(asyncio.CancelledError):
        await looping

    assert len(readings) > 1


async def test_the_app_reads_the_holders_as_it_starts_serving(unread, authenticated_client) -> None:
    """Startup waits for the first reading, so the Secretary is the Secretary on the first request."""
    client = await authenticated_client("ada")

    response = await client.get("/api/submissions")

    assert response.status_code == 200


async def _unread_after_startup(authenticated_client, monkeypatch, uid: str) -> Any:
    client = await authenticated_client(uid)
    monkeypatch.setattr(offices, "_READ", offices._Read())
    return client


async def test_before_the_holders_are_read_a_route_that_needs_an_office_answers_503(
    authenticated_client, monkeypatch
) -> None:
    """Not a 403: the roster could not be asked, which does not say that `ada` may not."""
    client = await _unread_after_startup(authenticated_client, monkeypatch, "ada")

    api = await client.get("/api/submissions")
    page = await client.get("/submissions/1")

    assert (api.status_code, page.status_code) == (503, 503)
    assert access.OFFICES_UNREAD in await api.get_data(as_text=True)
    assert access.OFFICES_UNREAD.replace("'", "&#39;") in await page.get_data(as_text=True)


async def test_before_the_holders_are_read_the_team_still_reads_the_queue(authenticated_client, monkeypatch) -> None:
    client = await _unread_after_startup(authenticated_client, monkeypatch, "cy")

    assert (await client.get("/api/submissions")).status_code == 200


async def test_a_route_that_needs_no_office_still_refuses_with_a_403(authenticated_client, monkeypatch) -> None:
    """The admin pages are an admin's: an office would not open them, so unread is no reason for a 503."""
    client = await _unread_after_startup(authenticated_client, monkeypatch, "zed")

    response = await client.get("/admin/server-status")

    assert response.status_code == 403


async def test_the_server_status_page_says_who_holds_each_office(authenticated_client) -> None:
    client = await authenticated_client("eve", roles="admin")

    page = await (await client.get("/admin/server-status")).get_data(as_text=True)

    assert "<td>ada</td>" in page
    assert "<td>bea</td>" in page

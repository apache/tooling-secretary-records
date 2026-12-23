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
import contextlib
import http.server
import threading
import time
from typing import TYPE_CHECKING, Any

import asfquart.session
import pytest

from app import access, config, offices
from app.models.role import Role
from tests.fakes import roster
from tests.role_helpers import roles_of

if TYPE_CHECKING:
    from collections.abc import Iterator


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
    assert roles_of(_session("ada")) == {Role.SECRETARY}
    assert roles_of(_session("bea")) == {Role.SECRETARY}, "the Assistant Secretary holds the same role"
    assert roles_of(_session("dan")) == frozenset(), "the President holds no role here"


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


def test_an_answer_without_the_board_is_not_the_roster_s_chart() -> None:
    """The roster's chart always has the board: an empty list, from a proxy or a stub, would otherwise be read as
    nobody in either office until the next hourly reading."""
    with pytest.raises(offices.UnreadError):
        offices.holders_in([])
    with pytest.raises(offices.UnreadError):
        offices.holders_in(roster.ORGCHART[1:])


def test_two_entries_of_one_office_both_hold_it() -> None:
    """As the roster's own roles read the chart: every entry of the office's name."""
    chart = [*roster.ORGCHART, {**roster.ORGCHART[2], "id": "secretary-2", "holder": "eli"}]

    assert offices.holders_in(chart)["Secretary"] == {"ada", "eli"}


async def test_a_reading_that_fails_keeps_what_was_read_last(app, unread, monkeypatch) -> None:
    async with app.app_context():
        await offices.refresh()
        monkeypatch.setattr(config.get().roster, "url", _nowhere())
        await offices.refresh()

    assert offices.stale(), "read again soon"
    assert roles_of(_session("ada")) == {Role.SECRETARY}
    assert offices.said("Secretary") == "ada (the roster's last reading failed)"


APACHE_503 = (
    '<!DOCTYPE HTML PUBLIC "-//IETF//DTD HTML 2.0//EN">\n<html><head>\n<title>503 Service Unavailable</title>\n'
    "</head><body>\n<h1>Service Unavailable</h1>\n<p>Please try again later.</p>\n</body></html>\n"
)


def test_a_proxy_s_error_page_is_quoted_as_its_title() -> None:
    """A proxy answers 503 with a page while the roster starts: a log holds its title, not its markup."""
    assert offices._words(APACHE_503) == "503 Service Unavailable"
    assert offices._words("the org chart is not read yet") == "the org chart is not read yet"
    untitled = "<html><title> </title><body>down</body></html>"
    assert offices._words(untitled) == untitled, "an empty title says nothing, so the page is quoted as it is"


@contextlib.contextmanager
def _proxy_answering_503(body: str) -> Iterator[str]:
    """A proxy in front of a roster that has not started: every path answers 503 with a page."""

    class Page(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            page = body.encode()
            self.send_response(503)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, *_args: Any) -> None:
            return None

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


async def test_a_reading_that_fails_with_a_proxy_s_page_logs_its_title(app, unread, monkeypatch, caplog) -> None:
    with _proxy_answering_503(APACHE_503) as url:
        async with app.app_context():
            monkeypatch.setattr(config.get().roster, "url", url)
            with caplog.at_level("WARNING", logger="app.offices"):
                await offices.refresh()

    assert "the roster answered 503: 503 Service Unavailable:" not in caplog.text, "the title is not quoted twice"
    assert "UnreadError: the roster answered 503: 503 Service Unavailable" in caplog.text
    assert "<html>" not in caplog.text
    assert "there is no reading yet and the next reading is in 60 s" in caplog.text


async def test_a_page_with_many_unclosed_titles_is_read_in_bounded_part(app, unread, monkeypatch, caplog) -> None:
    """`_TITLE` scans what it is given: a body of a million `<title` is not read whole."""
    with _proxy_answering_503("<html>" + "<title " * 150_000) as url:
        async with app.app_context():
            monkeypatch.setattr(config.get().roster, "url", url)
            began = time.monotonic()
            with caplog.at_level("WARNING", logger="app.offices"):
                await offices.refresh()
            took = time.monotonic() - began

    assert "the roster answered 503" in caplog.text
    assert took < 2, "a scan of the whole body would block the loop for as long as the body is long"


async def test_a_reading_that_fails_after_one_says_that_it_stands(app, unread, monkeypatch, caplog) -> None:
    async with app.app_context():
        await offices.refresh()
        monkeypatch.setattr(config.get().roster, "url", _nowhere())
        with caplog.at_level("WARNING", logger="app.offices"):
            await offices.refresh()

    assert f"the last reading stands and the next reading is in {offices.STALE_SECONDS} s" in caplog.text


async def test_without_a_roster_nobody_holds_an_office_and_nothing_is_read(app, unread, monkeypatch) -> None:
    monkeypatch.setattr(config.get(), "roster", None)

    async with app.app_context():
        await offices.refresh()

    assert not offices.stale()
    assert roles_of(_session("ada")) == frozenset()
    assert offices.said("Secretary") == "nobody: no roster is configured"


def test_a_config_that_still_names_the_officers_says_they_are_not_read(caplog) -> None:
    with caplog.at_level("WARNING", logger="app.config"):
        roles = config.RolesConfig.model_validate({"secretary": ["ada"], "secretarial_team": ["cy"]})

    assert roles.secretarial_team == ["cy"]
    assert "roles.secretary and roles.assistant_secretary are not read" in caplog.text
    assert "roster.url" in caplog.text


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
    """Acting as another role is an admin's: an office would not allow it, so unread is no reason for a 503."""
    client = await _unread_after_startup(authenticated_client, monkeypatch, "zed")
    monkeypatch.setattr(config.get().base, "dev_mode", True)

    response = await client.post("/dev/assume", form={"role": ""})

    assert response.status_code == 403


async def test_after_a_reading_that_fails_somebody_holding_no_office_is_refused_with_a_403(
    authenticated_client, monkeypatch
) -> None:
    """Only the first reading leaves an office unknown: once one has succeeded, a failed one keeps its answer."""
    client = await authenticated_client("zed")
    monkeypatch.setattr(config.get().roster, "url", _nowhere())
    await offices.refresh()
    assert offices.stale()

    assert (await client.get("/api/submissions")).status_code == 403


async def test_before_the_holders_are_read_the_home_page_does_not_say_the_secretary_holds_no_role(
    authenticated_client, monkeypatch
) -> None:
    client = await _unread_after_startup(authenticated_client, monkeypatch, "ada")

    page = await (await client.get("/")).get_data(as_text=True)

    assert 'data-testid="no-access"' not in page
    assert 'data-testid="offices-unread"' in page
    assert access.OFFICES_UNREAD.replace("'", "&#39;") in page


async def test_once_the_holders_are_read_the_home_page_says_who_may_see_the_queue(authenticated_client) -> None:
    client = await authenticated_client("zed")

    page = await (await client.get("/")).get_data(as_text=True)

    assert 'data-testid="offices-unread"' not in page
    assert 'data-testid="no-access"' in page


async def test_the_server_status_page_says_who_holds_each_office(authenticated_client) -> None:
    client = await authenticated_client("eve", roles="admin")

    page = await (await client.get("/admin/server-status")).get_data(as_text=True)

    assert "<td>ada</td>" in page
    assert "<td>bea</td>" in page


def test_a_missing_roster_is_said_as_the_app_starts(app, monkeypatch, caplog) -> None:
    monkeypatch.setattr(config.get(), "roster", None)

    with caplog.at_level("WARNING", logger="app.offices"):
        offices._before()

    assert "nobody holds the Secretary's offices" in caplog.text


def test_a_first_reading_not_done_in_time_is_a_failed_one(unread, caplog) -> None:
    with caplog.at_level("WARNING", logger="app.offices"):
        offices._timed_out()

    assert offices.stale()
    assert "not read within" in caplog.text

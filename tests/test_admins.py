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
"""Who is an admin (`app.admins`, #46): the members of the directory's groups `cn=infrastructure-root` and
`cn=tooling`, which the suite's stand-in answers (`tests/fakes/directory.py`) with `rootonly` and `eve`. What the
session says of the PMCs somebody is on, or of infrastructure root, no longer makes an admin."""

from __future__ import annotations

import asyncio
import http.server
import json
import threading
from typing import TYPE_CHECKING, Any

import asfquart.session
import jwt
import pytest
from asfauthz.quart import service_callers
from asfauthz.service_identity import DIRECTORY, SECRETARY_RECORDS, tokens

from app import access, admins, config, offices
from app.models.role import Role
from tests.fakes import directory
from tests.role_helpers import roles_of

if TYPE_CHECKING:
    from collections.abc import Iterator


def _session(uid: str, **claims: Any) -> asfquart.session.ClientSession:
    return asfquart.session.ClientSession({"uid": uid, "fullname": uid, "pmcs": [], "isMember": True, **claims})


@pytest.fixture
def unread(monkeypatch) -> None:
    """Nothing read yet: the admins are module state, which an earlier test's app may have filled."""
    monkeypatch.setattr(admins, "_READ", admins._Read())


def _nowhere() -> str:
    import socket

    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{unused.getsockname()[1]}"


async def test_the_members_of_the_two_groups_are_admins(app, unread) -> None:
    async with app.app_context():
        await admins.refresh()

    assert not admins.stale()
    assert roles_of(_session("eve")) == {Role.ADMIN}, "on the Tooling PMC"
    assert roles_of(_session("rootonly")) == {Role.ADMIN}, "infrastructure root"
    assert Role.ADMIN not in roles_of(_session("ada")), "the Secretary is no admin"


async def test_the_session_no_longer_makes_an_admin(app, unread) -> None:
    """The Tooling PMC or `isRoot` in the session, for somebody the groups do not name."""
    async with app.app_context():
        await admins.refresh()

    assert roles_of(_session("mallory", pmcs=["tooling"], isRoot=True)) == frozenset()


async def test_somebody_taken_out_of_the_groups_loses_the_role_with_the_next_reading(app, unread, monkeypatch) -> None:
    async with app.app_context():
        await admins.refresh()
        assert roles_of(_session("eve")) == {Role.ADMIN}
        monkeypatch.setattr(directory, "ADMIN_GROUPS", {"infrastructure-root": ["rootonly"], "tooling": []})
        await admins.refresh()

    assert roles_of(_session("eve")) == frozenset()
    assert roles_of(_session("rootonly")) == {Role.ADMIN}


async def test_a_reading_that_fails_keeps_what_was_read_last(app, unread, monkeypatch, caplog) -> None:
    async with app.app_context():
        await admins.refresh()
        monkeypatch.setattr(config.get().directory, "url", _nowhere())
        with caplog.at_level("WARNING", logger="app.admins"):
            await admins.refresh()

    assert admins.stale(), "read again soon"
    assert roles_of(_session("eve")) == {Role.ADMIN}
    assert admins.said() == "eve, rootonly (the directory's last reading failed)"
    assert f"the last reading stands and the next reading is in {admins.STALE_SECONDS} s" in caplog.text


async def test_a_first_reading_that_fails_says_that_there_is_no_reading_yet(app, unread, monkeypatch, caplog) -> None:
    async with app.app_context():
        monkeypatch.setattr(config.get().directory, "url", _nowhere())
        with caplog.at_level("WARNING", logger="app.admins"):
            await admins.refresh()

    assert admins.unread()
    assert admins.said() == "not read from the directory yet"
    assert "there is no reading yet and the next reading is in 60 s" in caplog.text


async def test_without_a_directory_nobody_is_an_admin_and_nothing_is_read(app, unread, monkeypatch) -> None:
    monkeypatch.setattr(config.get(), "directory", None)

    async with app.app_context():
        await admins.refresh()

    assert not admins.stale()
    assert roles_of(_session("eve")) == frozenset()
    assert admins.said() == "nobody: no directory is configured"


async def test_an_answer_with_no_admin_in_either_group_is_not_a_reading(app, unread, monkeypatch, caplog) -> None:
    """A directory that could not read LDAP, or a stub: an instance with nobody to maintain it is not a state to take."""
    monkeypatch.setattr(directory, "ADMIN_GROUPS", {"infrastructure-root": [], "tooling": []})
    async with app.app_context():
        await admins.refresh()
        with caplog.at_level("WARNING", logger="app.admins"):
            monkeypatch.setattr(admins, "_READ", admins._Read(admins=frozenset({"eve"})))
            await admins.refresh()

    assert admins.stale()
    assert admins.is_admin("eve"), "what was read last stands"
    assert "both groups are empty" in caplog.text


@pytest.mark.parametrize("answer", ["eve", {"members": ["eve"]}, ["eve", 3], [["eve"]]])
def test_an_answer_that_is_no_list_of_uids_is_refused(answer: Any) -> None:
    with pytest.raises(ValueError, match="not a list of uids"):
        admins.members_in(answer)


@pytest.fixture
def recording_directory() -> Iterator[tuple[str, list[str]]]:
    """A directory that notes the `Authorization` header of each request, and answers the suite's groups."""
    seen: list[str] = []

    class Noting(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append(self.headers.get("Authorization", ""))
            body = json.dumps(["eve"]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args: Any) -> None:
            return None

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Noting)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", seen
    finally:
        server.shutdown()
        server.server_close()


async def test_the_directory_is_asked_by_the_jwt_this_service_signs(
    app, unread, monkeypatch, recording_directory: tuple[str, list[str]]
) -> None:
    """The directory lets Secretary records in by what the token says, and refuses a request with none: each request
    of a reading carries one, signed with a key this service publishes."""
    url, seen = recording_directory
    async with app.app_context():
        monkeypatch.setattr(config.get().directory, "url", url)
        await admins.refresh()
        published = jwt.PyJWKSet.from_dict(tokens.jwks(service_callers.ring(SECRETARY_RECORDS)))

    assert len(seen) == len(admins.GROUPS)
    for header in seen:
        scheme, _, token = header.partition(" ")
        assert scheme == "Bearer"
        key = published[jwt.get_unverified_header(token)["kid"]].key
        claims = jwt.decode(token, key, algorithms=["EdDSA"], audience=DIRECTORY, leeway=60)
        assert (claims["iss"], claims["sub"]) == (SECRETARY_RECORDS, SECRETARY_RECORDS)


async def test_the_app_reads_the_admins_as_it_starts_serving(unread, authenticated_client) -> None:
    """Startup waits for the first reading, so `eve` is an admin on the first request."""
    client = await authenticated_client("eve")

    assert (await client.get("/admin/server-status")).status_code == 200


async def test_before_the_admins_are_read_an_admin_route_answers_503(authenticated_client, monkeypatch) -> None:
    """Not a 403: the directory could not be asked, which does not say that `eve` may not."""
    client = await authenticated_client("eve")
    monkeypatch.setattr(admins, "_READ", admins._Read())

    response = await client.get("/admin/server-status")

    assert response.status_code == 503
    assert access.ADMINS_UNREAD in await response.get_data(as_text=True)


async def test_before_the_admins_are_read_a_route_that_names_the_admin_role_answers_503(
    authenticated_client, monkeypatch
) -> None:
    """`require_role` and the admin pages refuse alike: the documentation page names the admin role among others."""
    client = await authenticated_client("zed")
    monkeypatch.setattr(admins, "_READ", admins._Read())

    response = await client.get("/documentation")

    assert response.status_code == 503
    assert access.ADMINS_UNREAD.replace("'", "&#39;") in await response.get_data(as_text=True)


def test_the_roles_not_read_yet_are_the_admins_and_the_offices_and_no_other(app, monkeypatch) -> None:
    """Only a check that asks for one of these is a 503, where somebody holds none it asks for (`asfauthz`)."""
    monkeypatch.setattr(admins, "_READ", admins._Read())
    monkeypatch.setattr(offices, "_READ", offices._Read())

    assert access.holding_of("zed").unread == {
        Role.ADMIN: access.ADMINS_UNREAD,
        Role.SECRETARY: access.OFFICES_UNREAD,
    }


def test_nothing_is_not_read_once_both_are_read(app, monkeypatch) -> None:
    monkeypatch.setattr(admins, "_READ", admins._Read(admins=frozenset()))
    monkeypatch.setattr(offices, "_READ", offices._Read(holders={}))

    assert access.holding_of("zed").unread == {}


async def test_before_the_admins_are_read_a_route_that_needs_no_admin_is_not_a_503(
    authenticated_client, monkeypatch
) -> None:
    client = await authenticated_client("ada")
    monkeypatch.setattr(admins, "_READ", admins._Read())

    assert (await client.get("/api/submissions")).status_code == 200


async def test_after_a_reading_that_fails_somebody_who_is_no_admin_is_refused_with_a_403(
    authenticated_client, monkeypatch
) -> None:
    """Only the first reading leaves the admins unknown: once one has succeeded, a failed one keeps its answer."""
    client = await authenticated_client("zed")
    monkeypatch.setattr(config.get().directory, "url", _nowhere())
    await admins.refresh()
    assert admins.stale()

    assert (await client.get("/admin/server-status")).status_code == 403


async def test_the_server_status_page_says_who_the_admins_are(authenticated_client) -> None:
    client = await authenticated_client("eve")

    page = await (await client.get("/admin/server-status")).get_data(as_text=True)

    assert "eve, rootonly" in page


async def test_the_admins_are_read_again_while_serving(app, unread, monkeypatch) -> None:
    monkeypatch.setattr(admins, "STALE_SECONDS", 0.01)
    monkeypatch.setattr(admins, "FRESH_SECONDS", 0.01)
    reads = 0
    refresh = admins.refresh

    async def counted() -> None:
        nonlocal reads
        reads += 1
        await refresh()

    monkeypatch.setattr(admins, "refresh", counted)
    async with app.app_context():
        looping = asyncio.ensure_future(admins.read_again_while_serving())
        try:
            for _ in range(200):
                if reads > 1:
                    break
                await asyncio.sleep(0.01)
        finally:
            looping.cancel()

    assert reads > 1


def test_a_missing_directory_is_said_as_the_app_starts(app, monkeypatch, caplog) -> None:
    monkeypatch.setattr(config.get(), "directory", None)

    with caplog.at_level("WARNING", logger="app.admins"):
        admins._before()

    assert "nobody is an admin" in caplog.text


def test_a_first_reading_not_done_in_time_is_a_failed_one(unread, caplog) -> None:
    with caplog.at_level("WARNING", logger="app.admins"):
        admins._timed_out()

    assert admins.stale()
    assert "not read within" in caplog.text

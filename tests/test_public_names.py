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

"""Every account's public name, `GET /api/public-names`, which the directory alone may ask (`app.records.iclas`), and
the reading of iclas.txt behind it. Every line here is synthetic: no name or address of a real person (N-8)."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from asfauthz import service_identity
from asfauthz.service_identity import DIRECTORY, ROSTER, SECRETARY_RECORDS, tokens

from app import config
from app.records import iclas

if TYPE_CHECKING:
    import pathlib
    from collections.abc import AsyncIterator

ICLAS = (
    "# the contributor agreements on file\n"
    "kurt:Kurt Legal Name:Kurt Old:kurt@example.org:Signed CLA\n"
    "notinavail:No Account Legal:No Account:none@example.org:Signed CLA\n"
    "lindsay:Lindsay Legal:Lindsay Old:lindsay@example.org:Signed CLA\n"
    "lindsay:Lindsay Legal::lindsay@example.org:Signed CLA\n"
    "kurt:Kurt Legal Name:Kurt New:kurt@example.org:Signed CLA\n"
    "jorn_k:Jorn Legal K:Jorn K:jorn@example.org:Signed CLA\n"
    "short:Only Three:Fields\n"
    "four:Four Legal:Four:four@example.org\n"
    "  kurt:Kurt Legal Name:Kurt Indented:kurt@example.org:Signed CLA\n"
    "  # note:a:b:c:d\n"
    "dot.uid:Dot Legal:Dot:dot@example.org:Signed CLA\n"
    "spacey:Spacey Legal: Spacey Name :spacey@example.org:Signed CLA\n"
    "ben:Benjamin Q\u2028Hiddenpart:Ben T:ben@example.org:Signed CLA;a:b\r\n"
)
"""kurt signed twice and changed his public name; lindsay gave one and then none; one signer has no account; jorn_k's
uid has an underscore; a short line, a line of four fields, an indented line for kurt, an indented comment, and a uid
Whimsy does not read; spacey's public name has spaces round it; and ben's legal name holds a line separator that is not
a newline, on a line with six fields and a carriage return."""

NAMES = {"kurt": "Kurt New", "lindsay": "", "jorn_k": "Jorn K", "spacey": " Spacey Name ", "ben": "Ben T"}
"""As Whimsy reads them: the last line naming each account, its public name as written - empty, or with its spaces."""


def test_each_account_has_the_public_name_of_the_last_line_naming_it() -> None:
    assert iclas.public_names_in(ICLAS) == NAMES


def test_a_file_of_comments_names_nobody() -> None:
    assert iclas.public_names_in("# the contributor agreements on file\n") == {}


@contextlib.asynccontextmanager
async def _directory(keys: pathlib.Path) -> AsyncIterator[tuple[str, service_identity.KeyRing]]:
    """The directory on loopback, publishing the keys it signs with."""
    ring = service_identity.KeyRing(keys, DIRECTORY)

    async def published(_request: web.Request) -> web.Response:
        return web.json_response(tokens.jwks(ring))

    app = web.Application()
    app.router.add_get(tokens.JWKS_PATH, published)
    server = TestServer(app, host="127.0.0.1")
    await server.start_server()
    try:
        yield f"http://127.0.0.1:{server.port}", ring
    finally:
        await server.close()


@pytest.fixture
async def directory(tmp_path: pathlib.Path, running_app) -> AsyncIterator[service_identity.KeyRing]:
    """The directory, where this app reads its keys, and iclas.txt holding `ICLAS`."""
    async with _directory(tmp_path / "directory-keys") as (url, ring):
        held = tmp_path / "iclas.txt"
        held.write_text(ICLAS, encoding="utf-8")
        settings = config.get()
        settings.directory = config.ServiceConfig(url=url)
        settings.records.iclas_txt = str(held)
        yield ring


def _signed(ring: service_identity.KeyRing) -> dict[str, str]:
    return {"Authorization": f"Bearer {service_identity.sign(ring, SECRETARY_RECORDS)}"}


async def test_the_directory_reads_every_account_s_public_name(running_app, directory) -> None:
    answer = await running_app.test_client().get("/api/public-names", headers=_signed(directory))

    # each uid as it is written: the app camel-cases the keys it serialises, and jorn_k is not jornK
    assert (answer.status_code, await answer.get_json()) == (200, {"public_names": NAMES})


async def test_another_service_is_refused(running_app, directory, tmp_path) -> None:
    roster = service_identity.KeyRing(tmp_path / "roster-keys", ROSTER)

    answer = await running_app.test_client().get("/api/public-names", headers=_signed(roster))

    # the roster's keys are published nowhere this app reads: its JWT proves nothing
    assert answer.status_code == 401


async def test_a_service_the_route_does_not_name_is_refused_though_its_jwt_proves_who_it_is(
    running_app, directory
) -> None:
    from asfauthz.quart import service_callers

    async with running_app.app_context():
        # this process's own keys, which it publishes, so its JWT is proven: it is not the directory
        headers = _signed(service_callers.ring(SECRETARY_RECORDS))

    answer = await running_app.test_client().get("/api/public-names", headers=headers)

    assert answer.status_code == 403


async def test_a_jwt_for_another_service_is_refused(running_app, directory) -> None:
    headers = {"Authorization": f"Bearer {service_identity.sign(directory, ROSTER)}"}

    answer = await running_app.test_client().get("/api/public-names", headers=headers)

    assert answer.status_code == 401


async def test_nobody_signed_in_reads_it_not_even_the_secretary(authenticated_client, directory) -> None:
    client = await authenticated_client("dle", roles="secretary")

    assert (await client.get("/api/public-names")).status_code == 403


async def test_without_a_session_or_a_jwt_it_is_refused(running_app, directory) -> None:
    assert (await running_app.test_client().get("/api/public-names")).status_code == 403


async def test_an_iclas_txt_that_cannot_be_read_is_not_read_as_nobody_having_a_name(running_app, directory) -> None:
    config.get().records.iclas_txt = "/nonexistent/iclas.txt"

    answer = await running_app.test_client().get("/api/public-names", headers=_signed(directory))

    # the kind of error alone: not the path, nor anything the file holds
    assert (answer.status_code, await answer.get_json()) == (
        503,
        {"error": "iclas.txt cannot be read: FileNotFoundError"},
    )


async def test_without_an_iclas_txt_configured_nobody_is_given_a_name(running_app, directory) -> None:
    config.get().records.iclas_txt = None

    answer = await running_app.test_client().get("/api/public-names", headers=_signed(directory))

    assert answer.status_code == 503


async def test_a_file_of_comments_answers_no_names_rather_than_an_error(running_app, directory, tmp_path) -> None:
    held = tmp_path / "comments.txt"
    held.write_text("# the contributor agreements on file\n", encoding="utf-8")
    config.get().records.iclas_txt = str(held)

    answer = await running_app.test_client().get("/api/public-names", headers=_signed(directory))

    # a dev instance's svn, seeded with the test data, holds such a file: the directory publishes LDAP's names then
    assert (answer.status_code, await answer.get_json()) == (200, {"public_names": {}})


async def test_without_the_directory_configured_no_jwt_is_taken(running_app, directory) -> None:
    config.get().directory = None

    answer = await running_app.test_client().get("/api/public-names", headers=_signed(directory))

    assert answer.status_code == 401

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

"""An admin acting as a secretarial role on an instance in dev mode, to test what that role sees. The choice is
a session's own and an admin's alone, it never makes an admin of anybody, and it goes with dev mode."""

from __future__ import annotations

import re
from typing import Any

import pytest

from app import config

SAME_SITE = {"Sec-Fetch-Site": "same-origin"}


@pytest.fixture
def dev_mode(running_app) -> None:
    config.get().base.dev_mode = True


def _text(page: str) -> str:
    """What a reader sees of a page: its tags gone and its white space collapsed, so that how the template is
    laid out is not what is asserted."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page)).strip()


async def _assume(client: Any, role: str, **form: str) -> Any:
    return await client.post("/dev/assume", form={"role": role, **form}, headers=SAME_SITE)


async def _roles(client: Any) -> list[str]:
    return (await (await client.get("/api/me")).get_json())["roles"]


async def test_an_admin_acts_as_the_role_chosen_and_stays_an_admin(dev_mode, authenticated_client) -> None:
    client = await authenticated_client("eve", "admin")
    assert (await client.get("/api/submissions")).status_code == 403

    response = await _assume(client, "secretary")

    assert response.status_code == 302
    assert await _roles(client) == ["secretary", "admin"]
    assert (await client.get("/api/submissions")).status_code == 200
    page = await (await client.get("/")).get_data(as_text=True)
    assert 'data-testid="acting-as"' in page
    assert "Your own role is Admin. You are acting as Secretary" in _text(page)


async def _tooling_admin(app: Any, authenticated_client: Any) -> Any:
    """An admin the way OAuth makes one: on the Tooling PMC by the session and in the group the directory names, holding
    no role the test login grants (`eve`, tests/fakes/directory.py)."""
    client = await authenticated_client("eve", "")
    async with client.session_transaction() as session:
        stored = dict(session[app.app_id])
        stored.update(pmcs=["tooling"], isMember=True, isRoot=False, projects=["tooling"])
        session[app.app_id] = stored
    return client


async def test_an_admin_by_the_committee_keeps_everything_else_of_the_session_when_they_choose(
    dev_mode, running_app, authenticated_client
) -> None:
    client = await _tooling_admin(running_app, authenticated_client)
    assert await _roles(client) == ["admin"]
    async with client.session_transaction() as session:
        before = dict(session[running_app.app_id])

    await _assume(client, "secretary")

    assert await _roles(client) == ["secretary", "admin"], "still an admin by the committee, and acting as the other"
    async with client.session_transaction() as session:
        after = dict(session[running_app.app_id])
    assert {key: after[key] for key in after if key not in ("metadata", "uts")} == {
        key: before[key] for key in before if key not in ("metadata", "uts")
    }, "only the metadata changed, and the creation time is the one it had"
    assert after["pmcs"] == ["tooling"]


async def test_choosing_none_goes_back_to_being_an_admin_only(dev_mode, authenticated_client) -> None:
    client = await authenticated_client("eve", "admin")
    await _assume(client, "secretarial_team")
    assert await _roles(client) == ["secretarial_team", "admin"]

    await _assume(client, "")

    assert await _roles(client) == ["admin"]
    assert (await client.get("/api/submissions")).status_code == 403
    assert 'data-testid="acting-as"' not in await (await client.get("/")).get_data(as_text=True)


async def test_the_choice_is_one_role_at_a_time(dev_mode, authenticated_client) -> None:
    client = await authenticated_client("eve", "admin")
    await _assume(client, "secretary")

    await _assume(client, "secretarial_team")

    assert await _roles(client) == ["secretarial_team", "admin"]


@pytest.mark.parametrize(
    "choice", ["admin", "director", "SECRETARY", "secretary,secretarial_team", " secretary", "assistant_secretary"]
)
async def test_only_a_secretarial_role_can_be_chosen_and_admin_is_not_one(
    dev_mode, authenticated_client, choice
) -> None:
    client = await authenticated_client("eve", "admin")
    await _assume(client, "secretary")

    response = await _assume(client, choice)

    assert response.status_code == 400
    assert await _roles(client) == ["secretary", "admin"], "a refused choice changes nothing"


@pytest.mark.parametrize("roles", ["", "secretary", "secretarial_team"])
async def test_only_an_admin_may_choose(dev_mode, authenticated_client, roles) -> None:
    client = await authenticated_client("mallory", roles)
    before = await _roles(client)

    response = await _assume(client, "secretary")

    assert response.status_code == 403
    assert await _roles(client) == before


async def test_a_secretary_cannot_act_as_the_team_or_the_other_way_round(dev_mode, authenticated_client) -> None:
    client = await authenticated_client("ada", "secretary")

    await _assume(client, "secretarial_team")

    assert await _roles(client) == ["secretary"]
    assert (await _assume(client, "admin")).status_code == 403


async def test_nowhere_but_dev_mode_is_there_such_a_route(running_app, authenticated_client) -> None:
    client = await authenticated_client("eve", "admin")

    assert (await _assume(client, "secretary")).status_code == 404
    assert await _roles(client) == ["admin"]


async def test_a_choice_made_in_dev_mode_does_not_outlive_it(dev_mode, authenticated_client) -> None:
    client = await authenticated_client("eve", "admin")
    await _assume(client, "secretary")
    assert (await client.get("/api/submissions")).status_code == 200

    config.get().base.dev_mode = False

    assert await _roles(client) == ["admin"]
    assert (await client.get("/api/submissions")).status_code == 403


async def test_the_choice_is_a_session_s_own(dev_mode, authenticated_client) -> None:
    acting = await authenticated_client("eve", "admin")
    other_admin = await authenticated_client("eve", "admin")
    await _assume(acting, "secretary")

    assert await _roles(acting) == ["secretary", "admin"]
    assert await _roles(other_admin) == ["admin"], "another session of the same admin"
    assert (await other_admin.get("/api/submissions")).status_code == 403


@pytest.mark.parametrize(
    "headers",
    [{"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}, {"Origin": "https://elsewhere.example"}],
)
async def test_a_page_of_another_site_cannot_make_an_admin_act_as_anybody(
    dev_mode, authenticated_client, headers
) -> None:
    client = await authenticated_client("eve", "admin")

    response = await client.post("/dev/assume", form={"role": "secretary"}, headers=headers)

    assert response.status_code == 403
    assert await _roles(client) == ["admin"]


@pytest.mark.parametrize(
    ("next_", "goes_to"),
    [
        ("/documentation", "/documentation"),
        ("/icla?invitation=x", "/icla?invitation=x"),
        ("//elsewhere.example/", "/"),
        ("https://elsewhere.example/", "/"),
        ("/\\elsewhere.example", "/"),
        ("", "/"),
    ],
)
async def test_the_page_the_admin_was_on_is_returned_to_and_no_other_site(
    dev_mode, authenticated_client, next_, goes_to
) -> None:
    client = await authenticated_client("eve", "admin")

    response = await _assume(client, "secretary", next=next_)

    assert (response.status_code, response.headers["Location"]) == (302, goes_to)


async def test_the_switcher_is_offered_to_an_admin_in_dev_mode_and_to_nobody_else(
    running_app, authenticated_client
) -> None:
    admin = await authenticated_client("eve", "admin")
    secretary = await authenticated_client("ada", "secretary")
    signed_out = running_app.test_client()
    off = await (await admin.get("/")).get_data(as_text=True)
    config.get().base.dev_mode = True

    on = await (await admin.get("/")).get_data(as_text=True)
    acting = await _assume(admin, "secretarial_team") and await (await admin.get("/")).get_data(as_text=True)

    assert 'data-testid="assume-role"' not in off
    assert 'data-testid="assume-role"' in on
    for who in (secretary, signed_out):
        assert 'data-testid="assume-role"' not in await (await who.get("/")).get_data(as_text=True)
    for label in ("Admin only", "Secretary", "Secretarial team"):
        assert re.search(rf">\s*{label}\s*</option>", on), label
    assert re.search(r'value="secretarial_team"\s+selected', acting)
    assert not re.search(r'value="secretary"\s+selected', acting)


async def test_the_banner_tells_a_visitor_not_to_enter_real_personal_data(dev_mode, running_app) -> None:
    page = await (await running_app.test_client().get("/icla")).get_data(as_text=True)

    assert "Do not enter real personal data here" in page
    assert 'data-testid="acting-as"' not in page

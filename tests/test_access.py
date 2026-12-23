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

import asfquart.session
import pytest
import quart

from app import access, admins
from app.models.role import Role
from tests.role_helpers import assumed_roles_of, roles_of


def _session(uid: str, *, committees: list[str] | None = None, is_root: bool = False, e2e_roles=None, assumed=None):
    raw = {"uid": uid, "pmcs": committees or [], "isRoot": is_root}
    metadata = {}
    if e2e_roles is not None:
        metadata[access.E2E_ROLES_KEY] = e2e_roles
    if assumed is not None:
        metadata[access.ASSUMED_ROLES_KEY] = assumed
    if metadata:
        raw["metadata"] = metadata
    return asfquart.session.ClientSession(raw)


def test_a_uid_on_the_configured_team_holds_its_role_and_no_other(app):
    """The team is the one configured list; the Secretary's offices come from the roster (tests/test_offices.py)."""
    assert roles_of(_session("cy")) == {Role.SECRETARIAL_TEAM}


def test_a_uid_on_no_list_holds_nothing(app):
    assert roles_of(_session("zed")) == frozenset()


async def _read_admins(app) -> None:
    """The admins read from the directory's stand-in: `eve` is in `cn=tooling` and `rootonly` in
    `cn=infrastructure-root` (tests/fakes/directory.py)."""
    async with app.app_context():
        await admins.refresh()


async def test_the_members_of_the_groups_are_admins_and_nothing_more(app):
    await _read_admins(app)

    assert roles_of(_session("eve")) == {Role.ADMIN}
    assert roles_of(_session("rootonly")) == {Role.ADMIN}
    assert roles_of(_session("zed", committees=["tooling"])) == frozenset(), "the session does not say"
    assert roles_of(_session("zed", is_root=True)) == frozenset(), "the session does not say"


def test_the_test_login_grants_nothing_unless_e2e_is_on(app, monkeypatch):
    monkeypatch.delenv("SR_E2E", raising=False)
    assert roles_of(_session("zed", e2e_roles=["secretary"])) == frozenset()

    monkeypatch.setenv("SR_E2E", "1")
    assert roles_of(_session("zed", e2e_roles=["secretary"])) == {Role.SECRETARY}


def test_a_name_that_is_not_a_role_is_ignored(app, monkeypatch):
    monkeypatch.setenv("SR_E2E", "1")
    assert roles_of(_session("zed", e2e_roles=["director", "admin"])) == {Role.ADMIN}, "a role of the library's"
    assert roles_of(_session("zed", e2e_roles=["nonsense", "admin"])) == {Role.ADMIN}, "no role at all"


def test_without_a_request_nothing_of_a_session_is_known(app):
    assert access._metadata_of("zed") == {}


def _dev_mode(on: bool) -> None:
    from app import config

    config.get().base.dev_mode = on


async def test_an_admin_in_dev_mode_holds_the_role_they_chose_beside_admin(app):
    await _read_admins(app)
    _dev_mode(True)
    session = _session("eve", assumed=["secretary"])

    assert roles_of(session) == {Role.ADMIN, Role.SECRETARY}
    assert assumed_roles_of(session) == {Role.SECRETARY}


async def test_a_choice_is_nothing_where_dev_mode_is_off(app):
    await _read_admins(app)
    _dev_mode(False)
    session = _session("eve", assumed=["secretary"])

    assert roles_of(session) == {Role.ADMIN}
    assert assumed_roles_of(session) == frozenset()


@pytest.mark.parametrize("uid", ["ada", "zed"])
def test_a_choice_is_nothing_to_somebody_who_is_not_an_admin(app, uid):
    """A session that carries a choice from when its person was an admin: the admin is worked out each time."""
    _dev_mode(True)
    session = _session(uid, assumed=["secretarial_team"])

    assert assumed_roles_of(session) == frozenset()
    assert Role.SECRETARIAL_TEAM not in roles_of(session)


@pytest.mark.parametrize("junk", ["secretary", None, 7, {"secretary": True}, ["director"], ["admin"], [None, 3], []])
async def test_a_choice_that_is_not_a_secretarial_role_is_ignored(app, junk):
    await _read_admins(app)
    _dev_mode(True)

    assert roles_of(_session("eve", assumed=junk)) == {Role.ADMIN}


async def test_a_session_gives_its_grants_to_its_own_uid_and_to_no_other(app, monkeypatch):
    """The test login's roles and the choice to act as a role are the session's: asked about somebody else they are
    not there, or one person's grant would be everybody's."""
    monkeypatch.setenv("SR_E2E", "1")
    async with app.test_request_context("/"):
        quart.session[app.app_id] = {"uid": "zed", "metadata": {access.E2E_ROLES_KEY: ["secretary"]}}

        assert access.roles().holds("zed", Role.SECRETARY)
        assert not access.roles().holds("other", Role.SECRETARY)
        assert access.holding_of("zed", access._metadata_of("zed")).roles == {Role.SECRETARY}
        assert access._metadata_of("other") == {}


async def test_a_role_the_session_dropped_is_not_listed_as_held(running_app, authenticated_client):
    client = await authenticated_client("zed", "secretary")
    async with client.session_transaction() as session:
        stored = dict(session[running_app.app_id])
        stored["metadata"] = {**stored["metadata"], "dropped_roles": ["secretary"]}
        session[running_app.app_id] = stored

    me = await (await client.get("/api/me")).get_json()

    assert me["roles"] == []
    assert (await client.get("/api/submissions")).status_code == 403, "as the gate has it"

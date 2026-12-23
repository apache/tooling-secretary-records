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
"""The directory's stand-in (`tests/fakes/directory.py`) answers the admin groups as the directory does, with the
suite's admins: what the admins are read from once they come from the directory
(apache/tooling-secretary-records#46)."""

from __future__ import annotations

import aiohttp
import pytest

from tests.fakes import directory


@pytest.mark.parametrize(("group", "members"), [("infrastructure-root", ["rootonly"]), ("tooling", ["eve"])])
async def test_the_stand_in_answers_the_members_of_an_admin_group(directory_url: str, group: str, members) -> None:
    async with (
        aiohttp.ClientSession() as session,
        session.get(f"{directory_url}/api/directory/groups/{group}/members") as answer,
    ):
        assert answer.content_type == "application/json"
        assert await answer.json() == members


async def test_the_stand_in_answers_no_other_group(directory_url: str) -> None:
    async with (
        aiohttp.ClientSession() as session,
        session.get(f"{directory_url}/api/directory/groups/board/members") as answer,
    ):
        assert answer.status == 404


def test_the_admins_are_the_members_of_both_groups() -> None:
    assert directory.admins() == {"rootonly", "eve"}

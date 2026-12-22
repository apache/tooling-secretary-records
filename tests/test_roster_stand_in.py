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
"""The roster's stand-in (`tests/fakes/roster.py`) answers its org chart as the roster does, with the suite's office
holders: what the roles are read from once they come from the roster (apache/tooling-secretary-records#43)."""

from __future__ import annotations

import aiohttp

from tests.fakes import roster


async def test_the_stand_in_answers_the_org_chart_with_the_suite_s_office_holders(roster_url: str) -> None:
    async with aiohttp.ClientSession() as session, session.get(f"{roster_url}/api/roster/orgchart") as answer:
        assert answer.content_type == "application/json"
        chart = await answer.json()

    assert roster.holders(chart) == {"President": "dan", "Secretary": "ada", "Assistant Secretary": "bea"}
    assert chart[0]["kind"] == "board", "the board first, as the roster answers it"


async def test_the_stand_in_answers_no_other_route(roster_url: str) -> None:
    async with aiohttp.ClientSession() as session, session.get(f"{roster_url}/api/roster/record") as answer:
        assert answer.status == 404

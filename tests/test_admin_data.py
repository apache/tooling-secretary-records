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

"""The admin data browser shows only what it is told to: the paperwork is the secretarial team's."""

from __future__ import annotations

import re

import pytest

from app.admin import routes
from app.admin.routes import BROWSABLE, NOT_BROWSABLE
from app.db.models import DBBase


def test_every_table_is_either_browsable_or_kept_out_and_never_both() -> None:
    """A new model fails this until somebody decides whether an admin may see its rows, and which
    columns: read from the metadata, the browser would have shown a submission's address."""
    tables = {table.name: table for table in DBBase.metadata.sorted_tables}

    assert set(tables) - set(BROWSABLE) - NOT_BROWSABLE == set(), "decide these in app/admin/routes.py"
    assert set(BROWSABLE) & NOT_BROWSABLE == set()
    for name, columns in BROWSABLE.items():
        assert name in tables, f"{name} is no table"
        assert set(columns) <= {column.name for column in tables[name].columns}, f"{name} lists no such column"


async def test_a_table_not_listed_is_not_there(authenticated_client) -> None:
    admin = await authenticated_client("zed", roles="admin")

    assert (await admin.get("/admin/data/anything")).status_code == 404


# the columns of the submissions that hold what a person wrote or signed, or where from: never browsable
PERSONAL = {
    "full_name", "family_first", "public_name", "postal_address", "country", "email", "apache_ids", "invitation",
    "typed_signature", "remote_address", "files", "folder",
    # free text: the form takes it as typed where it matches no project it offers, so a person can write theirs
    "notify_project",
}  # fmt: skip


def test_no_personal_column_of_a_submission_is_browsable() -> None:
    columns = {column.name for column in DBBase.metadata.tables["iclasubmission"].columns}

    assert set(BROWSABLE["iclasubmission"]) & PERSONAL == set()
    assert PERSONAL <= columns, "a column of the model this test does not know of: decide whether it is personal"
    assert columns - PERSONAL == set(BROWSABLE["iclasubmission"]), "a column neither personal nor shown: decide it"


async def test_the_browser_shows_a_table_and_only_its_listed_columns(authenticated_client) -> None:
    admin = await authenticated_client("zed", roles="admin")

    page = await (await admin.get("/admin/data")).get_data(as_text=True)

    assert "iclasubmission" in page
    assert re.findall(r'<th scope="col">(\w+)</th>', page) == list(BROWSABLE["iclasubmission"])


@pytest.mark.parametrize(
    ("query", "status"), [("", 200), ("?page_size=2&offset=1", 200), ("?page_size=0", 400), ("?page_size=-1", 400)]
)
async def test_a_table_has_no_way_to_ask_for_another_column(authenticated_client, query, status) -> None:
    admin = await authenticated_client("zed", roles="admin")
    asking = f"/admin/data/iclasubmission{query}{'&' if query else '?'}columns=email,full_name"

    response = await admin.get(asking)

    page = await response.get_data(as_text=True)
    assert response.status_code == status
    if status == 200:
        assert re.findall(r'<th scope="col">(\w+)</th>', page) == list(BROWSABLE["iclasubmission"])
    assert not re.search(r"<t[dh][^>]*>\s*(email|full_name)\b", page)


async def _keep(count: int) -> None:
    from app import db

    async with db.session() as session:
        session.add_all(
            db.IclaSubmission(full_name=f"Person {number}", postal_address="x", country="x", email="x", signing="typed")
            for number in range(count)
        )
        await session.commit()


def _ids(page: str) -> list[int]:
    return [int(cell) for cell in re.findall(r"<tr>\s*<td>(\d+)</td>", page)]


async def test_rows_are_newest_first_and_the_pages_follow_on_from_one_another(
    running_app, authenticated_client
) -> None:
    await _keep(5)
    admin = await authenticated_client("zed", roles="admin")

    async def ids(query: str) -> list[int]:
        return _ids(await (await admin.get(f"/admin/data/iclasubmission?{query}")).get_data(as_text=True))

    assert await ids("page_size=2&offset=0") == [5, 4]
    assert await ids("page_size=2&offset=2") == [3, 2]
    assert await ids("page_size=2&offset=4") == [1]


async def test_with_nothing_to_browse_the_page_says_why_and_not_that_there_are_no_tables(
    authenticated_client, monkeypatch
) -> None:
    monkeypatch.setattr(routes, "BROWSABLE", {})
    admin = await authenticated_client("zed", roles="admin")

    page = await (await admin.get("/admin/data")).get_data(as_text=True)

    assert 'data-testid="no-tables"' in page
    assert "no tables yet" not in page
    assert "hold personal data, which only the secretarial team reads" in " ".join(page.split())

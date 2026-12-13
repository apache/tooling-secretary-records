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

"""The work queue of ICLA submissions and the page of one (REQUIREMENTS.md, F-40, F-51, F-53): who may read
them, what a list row carries and a page adds, and which file a request can reach."""

from __future__ import annotations

import asyncio
import datetime
import html
import sqlite3
from typing import TYPE_CHECKING, Any

import alembic.command
import pytest
import sqlmodel

from app import config, db, mail
from app.api.routes import submissions as api_submissions
from app.icla import submission
from app.icla.fields import IclaFields, Signing
from app.icla.submission import MAIL_GRACE, MailState, mail_state
from tests.test_icla import FIELDS, PDF, SIGNATURE

if TYPE_CHECKING:
    import pathlib

ROW_KEYS = {"id", "receivedAt", "fullName", "email", "notifyProject", "signing", "mail"}
SECRETARIAL = ("secretary", "assistant_secretary", "secretarial_team")
ADDRESS = "12 St James"


async def _receive(
    monkeypatch, *, sent: bool = True, signing: Signing = Signing.TYPED, at: datetime.datetime | None = None, **changed
) -> db.IclaSubmission:
    """A submission as the form keeps it, mailed or not, received at `at`."""

    async def send(_email: Any) -> bool:
        return sent

    monkeypatch.setattr(mail, "send", send)
    signed = {
        Signing.TYPED: submission.Signed(
            Signing.TYPED,
            typed_name=changed.get("full_name", FIELDS["full_name"]),
            agreed=True,
            remote_address="203.0.113.7",
        ),
        Signing.SIGNED_PDF: submission.Signed(Signing.SIGNED_PDF, pdf=PDF),
        Signing.PGP: submission.Signed(Signing.PGP, pdf=PDF, signature=SIGNATURE),
    }[signing]
    row = await submission.receive(IclaFields.model_validate({**FIELDS, **changed}), signed)
    if at is not None:
        async with db.session() as session:
            kept = await session.get(db.IclaSubmission, row.id)
            kept.received_at = at
            session.add(kept)
            await session.commit()
            await session.refresh(kept)
            return kept
    return row


# --- who may read ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("url", ["/api/submissions", "/submissions/1", "/submissions/1/files/0"])
async def test_only_the_secretarial_roles_read_a_submission_and_an_admin_does_not(
    running_app, authenticated_client, monkeypatch, url
) -> None:
    await _receive(monkeypatch)

    for roles in SECRETARIAL:
        assert (await (await authenticated_client("reader", roles)).get(url)).status_code == 200, roles
    for roles in ("", "admin"):
        refused = await (await authenticated_client("outsider", roles)).get(url)
        assert refused.status_code == 403, roles or "no role"
        # a page says it in the HTML of its 403 page, escaped
        assert "Only users with role 'secretary', 'assistant_secretary' or 'secretarial_team' can read" in (
            html.unescape(await refused.get_data(as_text=True))
        )
    # nobody signed in is sent to sign in: the API answers 401, and a page redirects to the login
    assert (await running_app.test_client().get(url)).status_code == (401 if url.startswith("/api/") else 302)


# --- the list ----------------------------------------------------------------------------------------------


async def test_the_list_is_newest_first_and_a_row_carries_what_finds_it_and_nothing_more(
    authenticated_client, monkeypatch
) -> None:
    now = datetime.datetime(2026, 12, 14, 9, 30, tzinfo=datetime.UTC)
    await _receive(monkeypatch, at=now - datetime.timedelta(days=2), full_name="Oldest One", email="o@example.org")
    await _receive(monkeypatch, at=now, full_name="Newest One", email="n@example.org", sent=False)
    await _receive(monkeypatch, at=now - datetime.timedelta(days=1), full_name="Middle One", signing=Signing.PGP)

    response = await (await authenticated_client("ada", "secretary")).get("/api/submissions")

    body = await response.get_json()
    assert [row["fullName"] for row in body["submissions"]] == ["Newest One", "Middle One", "Oldest One"]
    assert body["total"] == 3
    assert all(set(row) == ROW_KEYS for row in body["submissions"])
    newest, middle, _ = body["submissions"]
    assert (newest["mail"], newest["email"], newest["receivedAt"]) == ("not-sent", "n@example.org", now.isoformat())
    assert {row["mail"] for row in body["submissions"] if row is not newest} == {"sent"}
    assert (middle["signing"], middle["notifyProject"]) == ("pgp", "arbustum")
    text = await response.get_data(as_text=True)
    assert ADDRESS not in text and "203.0.113.7" not in text, "the postal address and the signature are the page's"


@pytest.mark.parametrize(("asked", "shown"), [("1", 1), ("0", 1), ("-5", 1), ("2", 2), ("many", 3), ("", 3)])
async def test_the_list_is_cut_to_the_number_asked_within_bounds_and_says_how_many_there_are(
    authenticated_client, monkeypatch, asked, shown
) -> None:
    for number in range(3):
        await _receive(monkeypatch, full_name=f"Person {number}")

    body = await (
        await (await authenticated_client("ada", "secretary")).get(f"/api/submissions?limit={asked}")
    ).get_json()

    assert (len(body["submissions"]), body["total"]) == (shown, 3)


async def test_the_list_never_runs_past_its_cap_whatever_is_asked(authenticated_client, monkeypatch) -> None:
    for number in range(3):
        await _receive(monkeypatch, full_name=f"Person {number}")
    monkeypatch.setattr(api_submissions, "MAX_LIMIT", 2)
    client = await authenticated_client("ada", "secretary")

    for asked in ("9999", "99999999999999999999999"):
        body = await (await client.get(f"/api/submissions?limit={asked}")).get_json()
        assert (len(body["submissions"]), body["total"]) == (2, 3), asked


async def test_rows_that_arrived_together_are_newest_first_by_the_order_they_were_kept(
    authenticated_client, monkeypatch
) -> None:
    at = datetime.datetime(2026, 12, 14, 9, 30, tzinfo=datetime.UTC)
    for name in ("First Kept", "Second Kept", "Third Kept"):
        await _receive(monkeypatch, at=at, full_name=name)

    body = await (await (await authenticated_client("ada", "secretary")).get("/api/submissions")).get_json()

    assert [row["fullName"] for row in body["submissions"]] == ["Third Kept", "Second Kept", "First Kept"]


async def test_an_empty_queue_is_an_empty_list(authenticated_client) -> None:
    body = await (await (await authenticated_client("ada", "secretary")).get("/api/submissions")).get_json()

    assert body == {"total": 0, "submissions": []}


# --- the page of one ---------------------------------------------------------------------------------------


async def test_the_page_has_what_the_list_leaves_out(authenticated_client, monkeypatch) -> None:
    row = await _receive(monkeypatch, invitation="invited-by-arbustum")

    response = await (await authenticated_client("ada", "secretary")).get(f"/submissions/{row.id}")

    page = await response.get_data(as_text=True)
    for shown in (
        "ICLA from Ada Lovelace",
        ADDRESS,
        "London SW1Y 4JH",
        "United Kingdom",
        "ada, lovelace",
        "arbustum",
        "invited-by-arbustum",
        "Name typed",
        "203.0.113.7",
        f"/submissions/{row.id}/files/0",
    ):
        assert shown in page, shown
    assert 'data-testid="not-mailed"' not in page


async def test_a_submission_that_was_not_mailed_says_so_with_the_chip_of_the_book(
    authenticated_client, monkeypatch
) -> None:
    row = await _receive(monkeypatch, sent=False)

    page = await (await (await authenticated_client("ada", "secretary")).get(f"/submissions/{row.id}")).get_data(
        as_text=True
    )

    assert 'data-testid="not-mailed"' in page
    assert "bat-chip-awaiting" in page and "needs manual follow-up" in page
    assert "is not recorded as sent, and none is on its way" in page
    assert 'data-testid="mail-sending"' not in page


async def test_what_the_submitter_wrote_is_escaped(authenticated_client, monkeypatch) -> None:
    row = await _receive(monkeypatch, full_name="<script>alert(1)</script> Ada", postal_address="<img src=x onerror=y>")

    page = await (await (await authenticated_client("ada", "secretary")).get(f"/submissions/{row.id}")).get_data(
        as_text=True
    )

    assert "<script>alert(1)" not in page and "<img src=x" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt; Ada" in page


async def test_a_submission_that_is_not_there_is_a_404(authenticated_client, monkeypatch) -> None:
    await _receive(monkeypatch)
    client = await authenticated_client("ada", "secretary")

    assert (await client.get("/submissions/999")).status_code == 404
    assert (await client.get("/submissions/999/files/0")).status_code == 404


@pytest.mark.parametrize("suffix", ["", "/files/0"])
async def test_an_id_no_database_could_hold_names_no_submission(authenticated_client, monkeypatch, suffix) -> None:
    await _receive(monkeypatch)
    client = await authenticated_client("ada", "secretary")

    for number in ("9223372036854775808", "99999999999999999999999"):
        assert (await client.get(f"/submissions/{number}{suffix}")).status_code == 404, number


async def test_a_file_that_is_gone_from_the_disk_is_listed_as_missing_and_not_linked(
    authenticated_client, monkeypatch
) -> None:
    client = await authenticated_client("ada", "secretary")
    row = await _receive(monkeypatch, signing=Signing.PGP)
    (config.get().base.state_dir_path / "icla" / row.folder / "icla-signed.pdf.asc").unlink()

    page = await (await client.get(f"/submissions/{row.id}")).get_data(as_text=True)

    assert f"/submissions/{row.id}/files/0" in page, "the file that is there is a link"
    assert f"/submissions/{row.id}/files/1" not in page, "the one that is gone is not"
    assert "missing: the file is not where it was kept" in page
    assert (await client.get(f"/submissions/{row.id}/files/1")).status_code == 404


async def test_what_is_read_is_not_kept_by_a_cache(authenticated_client, monkeypatch) -> None:
    row = await _receive(monkeypatch)
    client = await authenticated_client("ada", "secretary")

    for url in ("/api/submissions", f"/submissions/{row.id}", f"/submissions/{row.id}/files/0"):
        assert (await client.get(url)).headers["Cache-Control"] == "private, no-store", url


# --- the files ---------------------------------------------------------------------------------------------


async def test_a_kept_file_opens_in_the_browser_as_the_type_it_is(authenticated_client, monkeypatch) -> None:
    client = await authenticated_client("ada", "secretary")
    typed = await _receive(monkeypatch)
    pgp = await _receive(monkeypatch, signing=Signing.PGP)

    filled = await client.get(f"/submissions/{typed.id}/files/0")
    signed = await client.get(f"/submissions/{pgp.id}/files/0")
    signature = await client.get(f"/submissions/{pgp.id}/files/1")

    assert (filled.status_code, filled.mimetype) == (200, "application/pdf")
    assert (await filled.get_data()).startswith(b"%PDF-")
    assert await signed.get_data() == PDF
    assert (signature.mimetype, await signature.get_data()) == ("text/plain", SIGNATURE)
    assert "attachment" not in filled.headers.get("Content-Disposition", "")
    assert filled.headers["X-Content-Type-Options"] == "nosniff"


async def test_only_the_files_the_row_kept_are_reached_whatever_else_is_in_the_folder(
    authenticated_client, monkeypatch
) -> None:
    client = await authenticated_client("ada", "secretary")
    row = await _receive(monkeypatch)
    folder = config.get().base.state_dir_path / "icla" / row.folder
    # files the form never kept for it, one with a name the page knows and one it does not
    (folder / "icla-signed.pdf").write_bytes(PDF)
    (folder / "notes.txt").write_text("nothing to do with the submission")

    assert (await client.get(f"/submissions/{row.id}/files/0")).status_code == 200
    for index in (1, 2, 99):
        assert (await client.get(f"/submissions/{row.id}/files/{index}")).status_code == 404, index
    # a position is a number: a name, or a way out of the folder, is not a route
    for name in ("icla.pdf", "..", "%2e%2e%2ficla", "-1"):
        assert (await client.get(f"/submissions/{row.id}/files/{name}")).status_code == 404, name


async def test_a_kept_name_the_page_does_not_know_is_not_listed_or_served_even_where_the_row_names_it(
    authenticated_client, monkeypatch
) -> None:
    client = await authenticated_client("ada", "secretary")
    row = await _receive(monkeypatch)
    (config.get().base.state_dir_path / "icla" / row.folder / "notes.txt").write_text("kept by something else")
    async with db.session() as session:
        kept = await session.get(db.IclaSubmission, row.id)
        kept.files = "icla.pdf,notes.txt"
        session.add(kept)
        await session.commit()

    page = await (await client.get(f"/submissions/{row.id}")).get_data(as_text=True)

    assert (await client.get(f"/submissions/{row.id}/files/1")).status_code == 404
    assert "notes.txt" not in page and f"/submissions/{row.id}/files/1" not in page
    assert f"/submissions/{row.id}/files/0" in page


async def test_a_row_does_not_reach_the_files_of_another(authenticated_client, monkeypatch) -> None:
    client = await authenticated_client("ada", "secretary")
    typed = await _receive(monkeypatch)
    pgp = await _receive(monkeypatch, signing=Signing.PGP)

    # the typed one kept one file, the PGP one two: a position past a row's own is not the next row's
    assert (await client.get(f"/submissions/{typed.id}/files/1")).status_code == 404
    assert (await client.get(f"/submissions/{pgp.id}/files/2")).status_code == 404


def test_a_file_is_found_only_by_a_name_the_row_holds() -> None:
    row = db.IclaSubmission(
        full_name="x", postal_address="x", country="x", email="x", signing="typed", files="icla.pdf", folder="abc"
    )
    assert submission.kept_file(row, "icla.pdf") is not None
    assert submission.kept_file(row, "../abc/icla.pdf") is None
    assert submission.kept_file(row, "icla.pdf,icla-signed.pdf") is None
    row.folder = ""
    assert submission.kept_file(row, "icla.pdf") is None


async def test_the_rows_are_the_ones_the_form_kept(running_app, monkeypatch) -> None:
    await _receive(monkeypatch)
    async with db.session() as session:
        kept = (await session.execute(sqlmodel.select(db.IclaSubmission))).scalars().all()

    assert len(kept) == 1


# --- the mail on its way ------------------------------------------------------------------------------------


def _row(**changed: Any) -> db.IclaSubmission:
    fields: dict[str, Any] = {
        "full_name": "x",
        "postal_address": "x",
        "country": "x",
        "email": "x",
        "signing": "typed",
        "received_at": datetime.datetime(2026, 12, 14, 9, 0, tzinfo=datetime.UTC),
    }
    return db.IclaSubmission(**{**fields, **changed})


@pytest.mark.parametrize(
    ("changed", "minutes", "state"),
    [
        ({"mailed": True}, 0, MailState.SENT),
        ({"mailed": True, "sending": True}, 0, MailState.SENT),
        ({"sending": True}, 0, MailState.SENDING),
        ({"sending": True}, MAIL_GRACE.total_seconds() / 60 - 1, MailState.SENDING),
        ({"sending": True}, MAIL_GRACE.total_seconds() / 60, MailState.NOT_SENT),
        ({"sending": True}, -3 * 24 * 60, MailState.NOT_SENT),
        ({"sending": True}, 24 * 60, MailState.NOT_SENT),
        ({}, 0, MailState.NOT_SENT),
    ],
)
def test_a_row_says_what_is_known_of_its_mail(changed: dict[str, Any], minutes: float, state: MailState) -> None:
    row = _row(**changed)

    assert mail_state(row, row.received_at + datetime.timedelta(minutes=minutes)) == state


async def test_a_submission_whose_mail_is_on_its_way_says_so_and_is_not_asked_after(
    authenticated_client, monkeypatch
) -> None:
    """The row is kept before the mail is sent, so for as long as the relay takes it is neither mailed nor
    failed. Held open here, as a slow relay is."""
    relay_answers = asyncio.Event()
    reached = asyncio.Event()

    async def slow_send(_email: Any) -> bool:
        reached.set()
        await relay_answers.wait()
        return True

    monkeypatch.setattr(mail, "send", slow_send)
    client = await authenticated_client("ada", "secretary")
    receiving = asyncio.create_task(
        submission.receive(
            IclaFields.model_validate(FIELDS),
            submission.Signed(Signing.TYPED, typed_name=FIELDS["full_name"], agreed=True),
        )
    )
    await asyncio.wait_for(reached.wait(), 5)

    [during] = (await (await client.get("/api/submissions")).get_json())["submissions"]
    page = await (await client.get(f"/submissions/{during['id']}")).get_data(as_text=True)

    assert during["mail"] == "sending"
    assert 'data-testid="mail-sending"' in page and 'data-testid="not-mailed"' not in page
    relay_answers.set()
    await receiving
    [after] = (await (await client.get("/api/submissions")).get_json())["submissions"]
    assert after["mail"] == "sent"


async def test_a_submitter_who_leaves_while_the_relay_is_slow_does_not_lose_the_mail(running_app, monkeypatch) -> None:
    """The request is cancelled when the visitor closes the tab. The mail is finished all the same, and the row
    says what the relay said, not that it is still sending."""
    reached, relay_answers = asyncio.Event(), asyncio.Event()
    sent: list[Any] = []

    async def slow_send(email: Any) -> bool:
        reached.set()
        await relay_answers.wait()
        sent.append(email)
        return True

    monkeypatch.setattr(mail, "send", slow_send)
    receiving = asyncio.create_task(
        submission.receive(
            IclaFields.model_validate(FIELDS),
            submission.Signed(Signing.TYPED, typed_name=FIELDS["full_name"], agreed=True),
        )
    )
    await asyncio.wait_for(reached.wait(), 5)

    receiving.cancel()
    with pytest.raises(asyncio.CancelledError):
        await receiving
    relay_answers.set()
    await asyncio.wait_for(asyncio.gather(*submission.DELIVERIES), 5)

    async with db.session() as session:
        [row] = (await session.execute(sqlmodel.select(db.IclaSubmission))).scalars().all()
    assert len(sent) == 1
    assert (row.mailed, row.sending) == (True, False)


async def test_a_mail_the_relay_refuses_or_that_raises_leaves_a_row_that_is_not_sending(
    running_app, monkeypatch
) -> None:
    async def refused(_email: Any) -> bool:
        return False

    async def raises(_email: Any) -> bool:
        raise OSError("relay down")

    for send in (refused, raises):
        monkeypatch.setattr(mail, "send", send)
        row = await submission.receive(
            IclaFields.model_validate(FIELDS),
            submission.Signed(Signing.TYPED, typed_name=FIELDS["full_name"], agreed=True),
        )

        assert (row.mailed, row.sending) == (False, False), send.__name__
        assert mail_state(row) == MailState.NOT_SENT


async def test_a_row_left_sending_by_a_process_that_died_is_not_sent_after_the_grace(
    authenticated_client, monkeypatch
) -> None:
    row = await _receive(monkeypatch)
    now = datetime.datetime.now(datetime.UTC)
    async with db.session() as session:
        kept = await session.get(db.IclaSubmission, row.id)
        kept.mailed, kept.sending, kept.received_at = False, True, now - MAIL_GRACE - datetime.timedelta(minutes=1)
        session.add(kept)
        await session.commit()
    client = await authenticated_client("ada", "secretary")

    [listed] = (await (await client.get("/api/submissions")).get_json())["submissions"]
    page = await (await client.get(f"/submissions/{row.id}")).get_data(as_text=True)

    assert listed["mail"] == "not-sent"
    assert 'data-testid="not-mailed"' in page


def test_the_migration_adds_sending_to_the_rows_that_were_kept_and_removes_it_again(tmp_path: pathlib.Path) -> None:
    config_ = db.alembic_config(tmp_path / "old.db")
    alembic.command.upgrade(config_, "0002")
    with sqlite3.connect(tmp_path / "old.db") as old:
        old.execute(
            "INSERT INTO iclasubmission (received_at, full_name, family_first, public_name, postal_address, country,"
            " email, apache_ids, notify_project, invitation, signing, files, folder, mailed)"
            " VALUES ('2026-12-01 09:00:00', 'Old Row', 0, '', 'x', 'x', 'x', '', '', '', 'typed', '', 'old', 0)"
        )

    alembic.command.upgrade(config_, "head")
    with sqlite3.connect(tmp_path / "old.db") as upgraded:
        assert upgraded.execute("SELECT full_name, mailed, sending FROM iclasubmission").fetchall() == [
            ("Old Row", 0, 0)
        ]

    alembic.command.downgrade(config_, "0002")
    with sqlite3.connect(tmp_path / "old.db") as downgraded:
        columns = [row[1] for row in downgraded.execute("PRAGMA table_info(iclasubmission)")]
        assert "sending" not in columns and "mailed" in columns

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

"""The ICLA submission form (REQUIREMENTS.md, F-101): what it takes, the agreement it fills, and what
becomes of a submission - kept, its files written, and mailed to the Secretary."""

from __future__ import annotations

import datetime
import io
import json
from typing import TYPE_CHECKING, Any

import pydantic
import pypdf
import pytest
import sqlmodel

from app import config, db, mail
from app.client import icla as icla_routes
from app.icla import document, projects
from app.icla.fields import IclaFields, errors_of

if TYPE_CHECKING:
    from email.message import EmailMessage

FIELDS: dict[str, Any] = {
    "full_name": "Ada Lovelace",
    "family_first": False,
    "public_name": "Ada",
    "postal_address": "12 St James's Square\nLondon SW1Y 4JH",
    "country": "United Kingdom",
    "email": "ada@example.org",
    "apache_ids": ["ada", "lovelace"],
    "notify_project": "arbustum",
    "invitation": "",
}
_ICLA_OPEN = config.AppConfig.icla_open


@pytest.fixture(autouse=True)
def form_open(monkeypatch) -> None:
    """The form taking submissions, as an instance with a relay has it: the suite's configuration has none, and with
    none the form is closed (`AppConfig.icla_open`), which the tests of a closed form below ask for themselves."""
    monkeypatch.setattr(config.AppConfig, "icla_open", lambda _self: True)


PDF = b"%PDF-1.4\nsigned\n%%EOF\n"
SIGNATURE = b"-----BEGIN PGP SIGNATURE-----\n\niQ==\n-----END PGP SIGNATURE-----\n"


@pytest.fixture
def mailed(monkeypatch) -> list[EmailMessage]:
    """What would have been mailed; `send` answers as a relay that took it."""
    sent: list[EmailMessage] = []

    async def send(email: EmailMessage) -> bool:
        sent.append(email)
        return True

    monkeypatch.setattr(mail, "send", send)
    icla_routes.forget()
    return sent


def _form(signing: str, fields: dict[str, Any] | None = None, **extra: str) -> dict[str, str]:
    return {"fields": json.dumps(fields or FIELDS), "signing": signing, **extra}


async def _submit(client: Any, form: dict[str, str], files: dict[str, tuple[bytes, str]] | None = None) -> Any:
    from quart.datastructures import FileStorage

    uploads = {
        name: FileStorage(io.BytesIO(content), filename=filename) for name, (content, filename) in (files or {}).items()
    }
    return await client.post("/icla/submit", form=form, files=uploads)


async def _kept() -> list[db.IclaSubmission]:
    async with db.session() as session:
        return list((await session.execute(sqlmodel.select(db.IclaSubmission))).scalars().all())


# --- the fields ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "field", "says"),
    [
        ({"full_name": "  "}, "full_name", "Full name is required"),
        ({"email": "ada@example.org, bob@example.org"}, "email", "Email is one address"),
        ({"apache_ids": ["Ada"]}, "apache_ids", "an Apache id is 3 to 20 lowercase letters"),
        ({"apache_ids": ["a1"]}, "apache_ids", "an Apache id is 3 to 20 lowercase letters"),
        ({"apache_ids": ["one", "two", "three", "four"]}, "apache_ids", "at most 3"),
        ({"country": "UK\u0007"}, "country", "cannot be printed"),
        ({"postal_address": "\n".join(["line"] * 7)}, "postal_address", "at most 6 lines"),
    ],
)
def test_each_field_is_held_to_its_rule_and_says_which(change: dict[str, Any], field: str, says: str) -> None:
    with pytest.raises(pydantic.ValidationError) as raised:
        IclaFields.model_validate({**FIELDS, **change})

    errors = errors_of(raised.value)
    assert list(errors) == [field] and says in errors[field]


def test_a_field_the_form_does_not_have_is_refused() -> None:
    with pytest.raises(pydantic.ValidationError):
        IclaFields.model_validate({**FIELDS, "admin": True})


# --- the agreement --------------------------------------------------------------------------------------


def test_the_icla_is_the_foundations_own_form_filled_in() -> None:
    fields = IclaFields.model_validate({**FIELDS, "family_first": True})

    filled = pypdf.PdfReader(io.BytesIO(document.filled(fields, datetime.date(2026, 11, 9))))

    values = {name: field.get("/V") for name, field in (filled.get_fields() or {}).items()}
    assert values["Full Name"] == "Ada Lovelace"
    assert values["Postal Address"] == "12 St James's Square"
    assert values["Postal Address 2"] == "London SW1Y 4JH"
    assert values["Preferred Apache id(s)"] == "ada, lovelace"
    assert values["Date"] == "2026-11-09"
    assert values["Family First"] == "/Yes"
    assert "Individual Contributor License Agreement" in " ".join(filled.pages[0].extract_text().split())


async def test_the_filled_icla_is_downloaded_without_signing_in_and_kept_nowhere(running_app) -> None:
    client = running_app.test_client()

    response = await client.post("/icla/document", json=FIELDS)

    assert (response.status_code, response.content_type) == (200, "application/pdf")
    assert (await response.get_data()).startswith(b"%PDF-")
    assert await _kept() == []


async def test_a_download_with_fields_wrong_says_which(running_app) -> None:
    response = await running_app.test_client().post("/icla/document", json={**FIELDS, "email": "nobody"})

    assert response.status_code == 400
    assert list((await response.get_json())["errors"]) == ["email"]


# --- a submission ---------------------------------------------------------------------------------------


async def test_a_typed_signature_is_kept_with_when_and_where_and_mailed_with_the_filled_icla(
    running_app, mailed
) -> None:
    client = running_app.test_client()

    response = await _submit(client, _form("typed", typed_signature="ada  lovelace", agreed="true"))

    assert (response.status_code, await response.get_json()) == (201, {"received": True, "mailed": True})
    [row] = await _kept()
    assert (row.signing, row.typed_signature, row.mailed, row.sending) == ("typed", "ada  lovelace", True, False)
    assert row.remote_address is not None
    folder = config.get().base.state_dir_path / "icla" / row.folder
    assert (folder / "icla.pdf").read_bytes().startswith(b"%PDF-")
    [email] = mailed
    assert (email["To"], email["Reply-To"], email["Subject"]) == (
        "secretary@apache.org",
        "ada@example.org",
        "ICLA: Ada Lovelace",
    )
    assert [part.get_filename() for part in email.iter_attachments()] == ["icla.pdf"]
    assert "Signed electronically: 'ada  lovelace' typed" in email.get_body().get_content()


@pytest.mark.parametrize(
    ("form", "field"),
    [
        (_form("typed", typed_signature="Ada Byron", agreed="true"), "typedSignature"),
        (_form("typed", typed_signature="Ada Lovelace"), "agreed"),
        (_form("written-in-blood"), "signing"),
    ],
)
async def test_a_typed_signature_is_the_full_name_and_an_agreement_or_nothing_is_kept(
    running_app, mailed, form: dict[str, str], field: str
) -> None:
    response = await _submit(running_app.test_client(), form)

    assert response.status_code == 400
    assert field in (await response.get_json())["errors"]
    assert (await _kept(), mailed) == ([], [])


async def test_a_signed_pdf_is_kept_and_mailed_as_uploaded(running_app, mailed) -> None:
    response = await _submit(running_app.test_client(), _form("signed-pdf"), {"pdf": (PDF, "mine.pdf")})

    assert response.status_code == 201
    [row] = await _kept()
    assert (config.get().base.state_dir_path / "icla" / row.folder / "icla-signed.pdf").read_bytes() == PDF
    assert [part.get_filename() for part in mailed[0].iter_attachments()] == ["icla-signed.pdf"]


async def test_a_pgp_signature_comes_with_the_pdf_it_signs(running_app, mailed) -> None:
    client = running_app.test_client()

    without = await _submit(client, _form("pgp"), {"pdf": (PDF, "icla.pdf")})
    not_a_pdf = await _submit(
        client, _form("pgp"), {"pdf": (b"hello", "icla.pdf"), "signature": (SIGNATURE, "icla.pdf.asc")}
    )
    both = await _submit(client, _form("pgp"), {"pdf": (PDF, "icla.pdf"), "signature": (SIGNATURE, "icla.pdf.asc")})

    assert (without.status_code, not_a_pdf.status_code, both.status_code) == (400, 400, 201)
    assert "signature" in (await without.get_json())["errors"]
    assert "pdf" in (await not_a_pdf.get_json())["errors"]
    assert [part.get_filename() for part in mailed[0].iter_attachments()] == ["icla-signed.pdf", "icla-signed.pdf.asc"]


async def test_a_submission_is_kept_where_no_mail_can_be_sent(running_app) -> None:
    """The form tells the submitter it arrived; the Secretary finds it kept, and the log says why no mail."""
    icla_routes.forget()

    response = await _submit(running_app.test_client(), _form("typed", typed_signature="Ada Lovelace", agreed="true"))

    assert (response.status_code, await response.get_json()) == (201, {"received": True, "mailed": False})
    [row] = await _kept()
    assert row.mailed is False


async def test_one_address_sends_so_many_an_hour_and_no_more(running_app, mailed, monkeypatch) -> None:
    monkeypatch.setattr(config.get().icla, "submissions_per_hour", 2)
    client = running_app.test_client()
    form = _form("typed", typed_signature="Ada Lovelace", agreed="true")

    codes = [(await _submit(client, form)).status_code for _ in range(3)]

    assert codes == [201, 201, 429]
    assert len(mailed) == 2


async def test_a_refused_submission_does_not_count_against_the_hour(running_app, mailed, monkeypatch) -> None:
    monkeypatch.setattr(config.get().icla, "submissions_per_hour", 1)
    client = running_app.test_client()

    refused = await _submit(client, _form("typed", typed_signature="Somebody Else", agreed="true"))
    taken = await _submit(client, _form("typed", typed_signature="Ada Lovelace", agreed="true"))

    assert (refused.status_code, taken.status_code) == (400, 201)


# --- the page and the projects ----------------------------------------------------------------------------


async def test_the_form_is_open_to_anybody_and_carries_the_invitation_followed(running_app) -> None:
    page = await (await running_app.test_client().get("/icla?invitation=inv-42")).get_data(as_text=True)

    assert 'id="icla-form"' in page
    assert 'data-invitation="inv-42"' in page


async def test_with_no_projects_url_the_form_offers_none(running_app) -> None:
    projects.forget()

    assert await (await running_app.test_client().get("/icla/projects")).get_json() == []


async def test_the_projects_are_bats_and_a_failed_read_keeps_the_last(running_app, monkeypatch) -> None:
    projects.forget()
    monkeypatch.setattr(config.get().icla, "projects_url", "https://agenda.apache.org/api/roster/projects")
    answers: list[Any] = [[{"id": "arbustum", "name": "Arbustum", "kind": "pmc"}], OSError("the Roster is down")]

    def read(_url: str) -> list[projects.Project]:
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return [projects.Project(**each) for each in answer]

    monkeypatch.setattr(projects, "_read", read)

    first = await projects.offered()
    projects._CACHE.read_at = None
    second = await projects.offered()

    assert first == second == [projects.Project("arbustum", "Arbustum", "pmc")]


async def test_a_submission_in_the_admin_data_browser_shows_no_personal_field(
    running_app, mailed, authenticated_client
) -> None:
    """The admin reads how the form is doing, not who wrote to it: every field the submitter wrote or signed is
    kept out, and the rows that are shown say when, how, and whether the mail went."""
    fields = {
        **FIELDS,
        "full_name": "Zelda Quuxington",
        "public_name": "Zeldaq",
        "postal_address": "9 Quux Lane\nQuuxville",
        "country": "Quuxland",
        "email": "zelda@quux.example",
        "apache_ids": ["zq1", "zq2"],
        # free text: the form takes the project as written where it matches none it offers
        "notify_project": "Zelda Quuxington, zelda@quux.example, 9 Quux Lane",
        "invitation": "invitation-quux",
    }
    sent = await _submit(
        running_app.test_client(), _form("typed", fields, typed_signature="Zelda Quuxington", agreed="true")
    )
    assert sent.status_code == 201
    admin = await authenticated_client("tooler", roles="admin")

    page = await (await admin.get("/admin/data/iclasubmission")).get_data(as_text=True)

    for personal in ("Zelda", "Quux", "zelda@", "zq1", "zq2", "invitation-quux", "Zeldaq", "127.0.0.1"):
        assert personal not in page, personal
    for shown in ("typed", '<th scope="col">signing</th>'):
        assert shown in page, shown
    assert "notify_project" not in page, "what the submitter typed as a project is free text, and personal"


# --- the review pass ---------------------------------------------------------------------------------------

SIGNED = {"typed_signature": "Ada Lovelace", "agreed": "true"}


async def test_behind_the_proxy_each_address_it_forwards_has_an_hour_of_its_own(
    running_app, mailed, monkeypatch
) -> None:
    """Behind the Infra proxy every connection is the proxy's: counted by it, one submitter would use up
    the hour for everybody, and every typed signature would say it came from the proxy."""
    # the test client's peer, standing in for the proxy
    monkeypatch.setattr(icla_routes, "_PROXIES", frozenset({"<local>"}))
    monkeypatch.setattr(config.get().icla, "submissions_per_hour", 1)
    client = running_app.test_client()

    async def from_(address: str) -> int:
        response = await client.post(
            "/icla/submit", form=_form("typed", **SIGNED), headers={"X-Forwarded-For": address}
        )
        return response.status_code

    codes = [await from_("192.0.2.1"), await from_("192.0.2.2"), await from_("192.0.2.1")]

    assert codes == [201, 201, 429]
    assert sorted(row.remote_address or "" for row in await _kept()) == ["192.0.2.1", "192.0.2.2"]


async def test_another_sites_page_cannot_submit_or_download_for_its_visitors(running_app, mailed) -> None:
    client = running_app.test_client()
    cross = {"Sec-Fetch-Site": "cross-site"}

    submitted = await client.post("/icla/submit", form=_form("typed", **SIGNED), headers=cross)
    downloaded = await client.post("/icla/document", json=FIELDS, headers={"Origin": "https://evil.example"})

    assert (submitted.status_code, downloaded.status_code) == (403, 403)
    assert (await _kept(), mailed) == ([], [])


async def test_a_submissions_files_go_in_a_folder_of_their_own_whatever_its_id(running_app, mailed) -> None:
    """SQLite gives an id again after the newest row is deleted, and a rebuilt database starts again at 1."""
    left = config.get().base.state_dir_path / "icla" / "1"
    left.mkdir(parents=True)
    (left / "icla.pdf").write_bytes(b"somebody else's")

    response = await _submit(running_app.test_client(), _form("typed", **SIGNED))

    assert response.status_code == 201
    [row] = await _kept()
    assert row.folder not in ("", "1")
    assert (left / "icla.pdf").read_bytes() == b"somebody else's"
    assert (config.get().base.state_dir_path / "icla" / row.folder / "icla.pdf").read_bytes().startswith(b"%PDF-")


async def test_submissions_arriving_together_take_no_more_than_the_hour_allows(
    running_app, mailed, monkeypatch
) -> None:
    import asyncio

    monkeypatch.setattr(config.get().icla, "submissions_per_hour", 1)
    upload = icla_routes._upload

    async def slowly(name: str) -> bytes | None:
        # an upload takes a while: long enough for the others to arrive while it is read
        await asyncio.sleep(0.05)
        return await upload(name)

    monkeypatch.setattr(icla_routes, "_upload", slowly)
    client = running_app.test_client()

    responses = await asyncio.gather(*(_submit(client, _form("typed", **SIGNED)) for _ in range(4)))

    assert sorted(r.status_code for r in responses) == [201, 429, 429, 429]
    assert len(mailed) == 1


async def test_what_is_logged_names_nobody(running_app, caplog) -> None:
    """The log is the host's, and Admin reads it - at the level it is kept at. (At DEBUG, aiosqlite logs each
    statement's parameters: debug logging is no setting for a host with this table.)"""
    icla_routes.forget()
    with caplog.at_level("INFO"):
        await _submit(running_app.test_client(), _form("typed", **SIGNED))

    assert "Lovelace" not in caplog.text


@pytest.mark.parametrize(
    ("form", "field"),
    [
        (_form("typed", typed_signature="Ada\r\n\x1cLovelace", agreed="true"), "typedSignature"),
        (_form("typed", {**FIELDS, "email": "a\x00b@example.org"}, **SIGNED), "email"),
        (_form("typed", {**FIELDS, "email": 'a"b@example.org'}, **SIGNED), "email"),
        (_form("typed", {**FIELDS, "invitation": "inv\t42"}, **SIGNED), "invitation"),
    ],
)
async def test_a_control_character_or_a_stray_one_is_refused_where_it_was_written(
    running_app, mailed, form: dict[str, str], field: str
) -> None:
    response = await _submit(running_app.test_client(), form)

    assert response.status_code == 400
    errors = (await response.get_json())["errors"]
    assert list(errors) == [field]
    assert "Project" not in errors[field], "the invitation's error names the invitation"


async def test_fields_nested_past_reading_are_refused_and_not_a_500(running_app, mailed) -> None:
    deep = "[" * 100_000 + "]" * 100_000

    response = await running_app.test_client().post("/icla/submit", form={"fields": deep, "signing": "typed"})

    assert response.status_code == 400


# --- the form closed, where no relay mails a submission to the Secretary ---------------------------------------


@pytest.mark.parametrize(
    ("relay", "dev_mode", "is_open"),
    [(False, False, False), (True, False, True), (False, True, True)],
    ids=["neither", "a relay", "dev mode"],
)
def test_the_form_is_open_with_a_relay_or_in_dev_mode(relay: bool, dev_mode: bool, is_open: bool) -> None:
    settings = config.AppConfig(
        base=config.BaseConfig(dev_mode=dev_mode), smtp=config.SMTPConfig(host="relay.example") if relay else None
    )

    assert _ICLA_OPEN(settings) is is_open


def test_a_relay_with_no_host_is_refused_rather_than_opening_the_form() -> None:
    with pytest.raises(pydantic.ValidationError):
        config.AppConfig.model_validate({"smtp": {"host": ""}})


@pytest.fixture
def form_closed(running_app, monkeypatch) -> None:
    """The suite's configuration as it is: no relay, and not in dev mode."""
    monkeypatch.setattr(config.AppConfig, "icla_open", _ICLA_OPEN)
    assert (config.get().smtp, config.get().base.dev_mode) == (None, False)


async def test_a_closed_form_says_how_to_send_an_icla_by_email_instead(running_app, form_closed) -> None:
    page = await (await running_app.test_client().get("/icla?invitation=x")).get_data(as_text=True)

    assert 'data-testid="icla-closed"' in page
    assert "contributor-agreements.html#submitting" in page
    assert 'id="icla-form"' not in page, "no form to fill in"
    # the island's script is the page's only module, by whatever name a build gave it
    assert 'type="module"' not in page, "and no island to draw one"


async def test_a_closed_form_takes_nothing_and_builds_nothing(running_app, form_closed, mailed) -> None:
    client = running_app.test_client()

    answers = [
        await client.get("/icla/projects"),
        await client.post("/icla/document", json=FIELDS),
        await client.post("/icla/submit", form=_form("typed", **SIGNED)),
    ]

    assert [answer.status_code for answer in answers] == [503, 503, 503]
    for answer in answers:
        assert (await answer.get_json())["errors"]["form"] == icla_routes.ICLA_CLOSED
    assert (await _kept(), mailed) == ([], [])

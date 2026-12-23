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

"""The write scenarios: a fixed sequence of real writes through the API, each made as the reader who
would make it, and everything each one changed.

After each step `Recorder.changes` writes what changed: every database table, row by row, and the GET
answers among `WATCHED` that changed. Each step's file also has the answers to the requests the step
itself made. Each step happens at a moment of its own, and draws from `random` as if it were the first,
so the record is the same however the run is split between workers.

The writes so far are the ICLA submission form's. The form is open to anybody, so each step is made by the
reader who is nobody, and what it must refuse is a post that is incomplete and one from another site. A
route that writes adds its steps to `STEPS`, with a step for each reader it must refuse, and a
`Behaviour-Harness:` trailer as for any change to the harness.

What the app would send is caught and recorded as part of the step (`Mailbox`), not let out: the guard in
`leaving.py` refuses a connection to a relay, and a relay is not what the step is about.

The rest are an admin acting as a secretarial role, which an instance in dev mode offers (`/dev/assume`). The
record is taken with dev mode off, as production runs, so a step that is about dev mode says so (`Step.dev_mode`)
and has it for the length of the step alone. The answers the step is compared with are asked again with it on, so
that the banner every page then carries is not a change the step made.

The record is taken with no mail configured, as production runs until it has a relay. A step that is about what
would be mailed says so (`Step.mail`) and has a relay configured for its length alone, in the same way: what it
would send is still caught by `Mailbox`.
"""

from __future__ import annotations

import contextlib
import dataclasses
import datetime
import difflib
import io
import itertools
import json
import secrets
import unittest.mock
from typing import TYPE_CHECKING, Any

import time_machine

from tests.behaviour import executed, normalise, routes, world

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Iterator

WATCHED: tuple[str, ...] = ("/", "/api/me", "/api/submissions", "/submissions/3")
"""The GET answers asked again after every step, as every reader is answered: the pages the scenario's
writes reach. The whole walk after each step would cost a walk a step."""


async def _rows(app: Any) -> str:
    """Every table of the app's database, every row, in a fixed order: what a write leaves behind."""
    import sqlalchemy

    from app import db
    from app.db.models import DBBase

    parts = []
    async with app.app_context(), db.session() as session:
        for table in DBBase.metadata.sorted_tables:
            rows = await session.execute(sqlalchemy.select(table).order_by(*table.primary_key.columns))
            parts.append(f"--- {table.name}\n")
            parts += [json.dumps(dict(row._mapping), sort_keys=True, default=str) + "\n" for row in rows]
    return "".join(parts)


def _diff(name: str, before: str, after: str) -> list[str]:
    lines = difflib.unified_diff(
        before.splitlines(keepends=True), after.splitlines(keepends=True), f"{name} before", f"{name} after", n=2
    )
    written = "".join(line if line.endswith("\n") else line + "\n" for line in lines)
    return [written] if written else []


@dataclasses.dataclass
class Mailbox:
    """What the app would have sent, caught where it sends it: the relay is answered as having taken it, so
    that the row a submission leaves says it was mailed. A step's mail is its own record of what a reader
    of it would have been told, the attachments by name, type and size."""

    sent: list[Any] = dataclasses.field(default_factory=list)

    async def send(self, email: Any) -> bool:
        self.sent.append(email)
        return True

    def taken(self) -> list[str]:
        """What was sent since this was last asked, one block each, and start again."""
        blocks = []
        for email in self.sent:
            attachments = [
                f"  attachment: {part.get_filename()} {part.get_content_type()} {len(part.get_content())} bytes"
                for part in email.iter_attachments()
            ]
            blocks.append(
                "\n".join(
                    [
                        f"  to: {email['To']}",
                        f"  reply-to: {email['Reply-To']}",
                        f"  subject: {email['Subject']}",
                        *attachments,
                        "  body:",
                        *(f"    {line}" for line in email.get_body().get_content().splitlines()),
                    ]
                )
                + "\n"
            )
        self.sent.clear()
        return blocks or ["  none\n"]


@dataclasses.dataclass
class Recorder:
    clients: world.Clients
    mailbox: Mailbox = dataclasses.field(default_factory=Mailbox)
    _tables: str = ""
    _answers: dict[str, str] = dataclasses.field(default_factory=dict)

    async def start(self) -> None:
        self._tables = await _rows(self.clients.app)
        self._answers = {url: await routes.ask_everyone(self.clients, url) for url in WATCHED}

    async def rebaseline_answers(self) -> None:
        """Take the watched answers as they are now as the ones the next step is compared with: asked again
        when dev mode is switched, which changes every page by its banner and is not what a step does."""
        self._answers = {url: await routes.ask_everyone(self.clients, url) for url in WATCHED}

    async def changes(self) -> list[str]:
        tables = await _rows(self.clients.app)
        sections = ["=== database", *_diff("database", self._tables, tables)]
        self._tables = tables
        sections += ["=== mail sent", *self.mailbox.taken()]
        sections.append("=== GET answers that changed")
        for url in WATCHED:
            answer = await routes.ask_everyone(self.clients, url)
            sections += _diff(url, self._answers[url], answer)
            self._answers[url] = answer
        return sections


@dataclasses.dataclass(frozen=True)
class Step:
    name: str
    at: datetime.datetime
    """The moment it happens: the wall clock reads it."""
    act: Callable[[Scenario], Awaitable[list[str]]]
    dev_mode: bool = False
    """Whether the instance is in dev mode for the length of the step, which the record otherwise never is."""
    mail: bool = False
    """Whether the instance has a relay configured for the length of the step, which the record otherwise never has."""

    @property
    def configured(self) -> bool:
        """Whether the step runs with a setting the rest of the record does not have."""
        return self.dev_mode or self.mail


async def asked(client: Any, method: str, url: str, body: Any = None) -> str:
    """One request a step makes, and its answer, as recorded."""
    if body is None:
        response = await client.open(url, method=method)
    else:
        # the bytes a browser sends: the test client camelizes the keys of `json=`, and a uid is not a key
        # it may rewrite
        response = await client.open(
            url, method=method, data=json.dumps(body), headers={"Content-Type": "application/json"}
        )
    data = await response.get_data()
    return f"{method} {url}\n" + normalise.normalised(
        f"status: {response.status_code}\n\n" + routes.body(response.content_type or "", data)
    )


async def posted(
    client: Any, url: str, form: dict[str, str], files: dict[str, bytes] | None = None, **headers: str
) -> str:
    """One form post a step makes, as a browser makes it, and its answer, as recorded."""
    from quart.datastructures import FileStorage

    uploads = {
        name: FileStorage(io.BytesIO(content), filename=f"{name}.bin") for name, content in (files or {}).items()
    }
    response = await client.post(url, form=form, files=uploads, headers=headers)
    data = await response.get_data()
    where = response.headers.get("Location")
    return f"POST {url}\n" + normalise.normalised(
        f"status: {response.status_code}\n"
        + (f"location: {where}\n" if where else "")
        + "\n"
        + routes.body(response.content_type or "", data)
    )


ICLA_FIELDS: dict[str, Any] = {
    "full_name": "Gus Example",
    "family_first": False,
    "public_name": "",
    "postal_address": "3 Example Lane\nTestville",
    "country": "Exampleland",
    "email": "gus@example.org",
    "apache_ids": ["gus"],
    "notify_project": "arbustum",
    "invitation": "",
}
SIGNED_PDF = b"%PDF-1.4\nsynthetic ICLA, signed in the PDF\n%%EOF\n"


def _form(signing: str, fields: dict[str, Any] | None = None, **extra: str) -> dict[str, str]:
    return {"fields": json.dumps(ICLA_FIELDS if fields is None else fields), "signing": signing, **extra}


async def _icla_typed(scenario: Scenario) -> list[str]:
    form = _form("typed", typedSignature="Gus Example", agreed="true")
    return [await posted(scenario.clients.by_reader["anonymous"], "/icla/submit", form)]


async def _icla_signed_pdf(scenario: Scenario) -> list[str]:
    form = _form("signed-pdf")
    return [await posted(scenario.clients.by_reader["anonymous"], "/icla/submit", form, {"pdf": SIGNED_PDF})]


async def _icla_incomplete(scenario: Scenario) -> list[str]:
    """Nothing filled in: refused, field by field, and nothing is kept or mailed."""
    return [await posted(scenario.clients.by_reader["anonymous"], "/icla/submit", _form("typed", {}))]


async def _icla_from_another_site(scenario: Scenario) -> list[str]:
    """A complete submission from a page of another site: refused as such, and nothing is kept or mailed."""
    form = _form("typed", typedSignature="Gus Example", agreed="true")
    return [
        await posted(scenario.clients.by_reader["anonymous"], "/icla/submit", form, Origin="https://elsewhere.example")
    ]


def _assume(name: str, minute: int, reader: str, role: str, *, dev_mode: bool = True, **headers: str) -> Step:
    """A post to /dev/assume by `reader`, choosing `role` (none, where it is empty)."""

    async def act(scenario: Scenario) -> list[str]:
        return [await posted(scenario.clients.by_reader[reader], "/dev/assume", {"role": role}, **headers)]

    return Step(name, datetime.datetime(2025, 4, 3, 9, minute, tzinfo=datetime.UTC), act, dev_mode=dev_mode)


async def _dev_pages(scenario: Scenario) -> list[str]:
    """What an instance in dev mode shows each reader: the banner on every page, and the control to act as a role
    for an admin and for nobody else."""
    return [await routes.ask_everyone(scenario.clients, url) for url in ("/", "/icla", "/documentation")]


STEPS: tuple[Step, ...] = (
    # the ICLA form as production will have it, with a relay to mail the Secretary
    Step("icla-typed-signature", datetime.datetime(2025, 4, 2, 9, 0, tzinfo=datetime.UTC), _icla_typed, mail=True),
    Step("icla-signed-pdf", datetime.datetime(2025, 4, 2, 10, 0, tzinfo=datetime.UTC), _icla_signed_pdf, mail=True),
    Step(
        "icla-refused-incomplete",
        datetime.datetime(2025, 4, 2, 10, 30, tzinfo=datetime.UTC),
        _icla_incomplete,
        mail=True,
    ),
    Step(
        "icla-refused-from-another-site",
        datetime.datetime(2025, 4, 2, 11, 0, tzinfo=datetime.UTC),
        _icla_from_another_site,
        mail=True,
    ),
    Step("dev-mode-pages", datetime.datetime(2025, 4, 3, 9, 0, tzinfo=datetime.UTC), _dev_pages, dev_mode=True),
    # the readers who may: an admin by the group cn=tooling, and one by the group cn=infrastructure-root
    _assume("dev-assume-secretary", 1, "admin", "secretary"),
    # the Assistant Secretary is no role of its own, as it holds the Secretary role: the choice is refused
    _assume("dev-assume-assistant-secretary-refused", 2, "root", "assistant_secretary"),
    _assume("dev-assume-none", 3, "admin", ""),
    # what it refuses: Admin itself, a page of another site, an instance that is not in dev mode, and everybody
    # who is not an admin
    _assume("dev-assume-admin-refused", 4, "admin", "admin"),
    _assume("dev-assume-from-another-site", 5, "admin", "secretary", Origin="https://elsewhere.example"),
    _assume("dev-assume-without-dev-mode", 6, "admin", "secretary", dev_mode=False),
    *(
        _assume(f"dev-assume-refused-for-{reader}", 7 + number, reader, "secretary")
        for number, reader in enumerate(
            ("anonymous", "signed-in", "secretary", "assistant-secretary", "secretarial-team")
        )
    ),
    # an admin acting as the secretarial team
    _assume("dev-assume-secretarial-team-as-root", 12, "root", "secretarial_team"),
)
"""The writes, in the order they are made, each standing on the ones before it. The submissions they keep are
3 and 4, after the two the fixture holds (`world.keep_the_submissions`)."""


@dataclasses.dataclass
class Scenario:
    clients: world.Clients
    recorder: Recorder


@contextlib.contextmanager
def _pinned_for_the_steps(mailbox: Mailbox) -> Iterator[None]:
    """What a step reaches that the clock and `random` do not pin. The mail the form sends goes to `mailbox`
    and not to a relay. The folder a submission's files are kept in is drawn from `secrets`, which no seed
    reaches, and is the only thing the form draws: it counts up instead, across the steps, since each step
    leaves its folder behind in the one state directory."""
    submission = world.the_module_holding("receive")
    mail = world.the_module_holding("TOOL_SENDER")
    forget = world.the_module_holding("icla_submit")
    counter = itertools.count(1)
    drawn = world.Instead(secrets, token_hex=lambda nbytes: f"{next(counter):0{2 * nbytes}x}")
    forget.forget()
    with (
        unittest.mock.patch.object(submission, "secrets", drawn),
        unittest.mock.patch.object(mail, "send", mailbox.send),
    ):
        yield


async def run(scenario: Scenario) -> dict[str, bytes]:
    produced: dict[str, bytes] = {}
    if not STEPS:
        return produced
    with _pinned_for_the_steps(scenario.recorder.mailbox):
        await _run_steps(scenario, produced)
    await world.sign_in_again(scenario.clients)
    return produced


@contextlib.contextmanager
def _mail(on: bool) -> Iterator[None]:
    """A relay configured, or none as before, for the length of the block: `Mailbox` still catches what is sent, so
    the relay is never reached, and the guard in `leaving.py` would refuse it if it were."""
    if not on:
        yield
        return
    from app import config

    settings = config.get()
    was, settings.smtp = settings.smtp, config.SMTPConfig(host="relay.invalid")
    try:
        yield
    finally:
        settings.smtp = was


@contextlib.contextmanager
def _dev_mode(on: bool) -> Iterator[None]:
    """The instance in dev mode, or as it was, for the length of the block: the setting is read on each request."""
    if not on:
        yield
        return
    from app import config

    base = config.get().base
    was, base.dev_mode = base.dev_mode, True
    try:
        yield
    finally:
        base.dev_mode = was


async def _run_steps(scenario: Scenario, produced: dict[str, bytes]) -> None:
    await scenario.recorder.start()
    for step in STEPS:
        with time_machine.travel(step.at, tick=False):
            await world.sign_in_again(scenario.clients)
            # every step draws from `random` as if it were the first: what ran before it in the worker, or
            # in the scenario, does not move what it draws
            world.seed_the_shuffle()
            with _dev_mode(step.dev_mode), _mail(step.mail):
                with executed.part(f"scenario {step.name}"):
                    if step.configured:
                        await scenario.recorder.rebaseline_answers()
                    requests = await step.act(scenario)
                    sections = ["=== what the step asked", *requests, *await scenario.recorder.changes()]
            if step.configured:
                # the setting is off again: what the next step is compared with is what production answers
                await scenario.recorder.rebaseline_answers()
            await world.assert_everyone_is_who_they_signed_in_as(scenario.clients)
        produced[f"scenarios/{step.name}.txt"] = normalise.normalised("\n".join(sections) + "\n").encode()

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

"""What Secretary records logs of a mail it sends (`app.mail.send`): its Message-Id, and no address. A recipient
can be a submitter, and the log is read on /admin/server-log."""

from __future__ import annotations

import logging
from email.message import EmailMessage

import aiosmtplib

from app import config, mail


def _reply() -> EmailMessage:
    email = EmailMessage()
    email["Subject"] = "Your ICLA"
    email["To"] = "fay@example.org"
    email["From"] = "secretary@example.org"
    email["Message-Id"] = "<reply-1@apache.org>"
    email.set_content("body")
    return email


async def test_a_mail_sent_or_refused_is_logged_by_its_message_id(app, monkeypatch, caplog) -> None:
    caplog.set_level(logging.INFO, logger="app.mail")
    answers = iter([({}, "250 OK"), ({"fay@example.org": (550, "no")}, "")])

    async def send(*_args: object, **_kwargs: object) -> tuple[dict[str, object], str]:
        return next(answers)

    monkeypatch.setattr(aiosmtplib, "send", send)
    async with app.app_context():
        monkeypatch.setattr(config.get(), "smtp", None)
        await mail.send(_reply())
        monkeypatch.setattr(config.get(), "smtp", config.SMTPConfig(host="smtp.example.org"))
        await mail.send(_reply())
        await mail.send(_reply())

    assert caplog.messages == [
        "no SMTP is configured: not sending <reply-1@apache.org>",
        "sent <reply-1@apache.org>: 250 OK",
        "<reply-1@apache.org> was refused by 1 recipient(s)",
    ]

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

"""The configuration: defaults here, overrides in config.yaml (written by Puppet in production)."""

from __future__ import annotations

import logging
import pathlib
from typing import TYPE_CHECKING, Any, Final, cast

import pydantic

if TYPE_CHECKING:
    from asfquart.base import QuartApp

_LOGGER: Final = logging.getLogger(__name__)


class BaseConfig(pydantic.BaseModel):
    state_dir: str = "./state"
    """The state directory to store persistent data, including the sqlite database."""

    public_url: str = ""
    """The externally reachable base URL of this instance, used to build absolute links in
    outgoing email. Empty yields site-relative links."""

    dev_mode: bool = False
    """Whether the instance runs in dev mode: a banner on every page says it is not connected to
    production data, and an admin can act as the Secretary or the secretarial team,
    which means reading what the ICLA form was sent. Never set it where real submissions arrive."""

    csp_report_only: bool = False
    """Send the Content Security Policy as `Content-Security-Policy-Report-Only`, so the browser
    blocks nothing and logs what it would have blocked to its own console (see
    app/security_headers.py). A way back for an operator whose instance the policy breaks, not a
    setting to leave on."""

    @property
    def state_dir_path(self) -> pathlib.Path:
        return pathlib.Path(self.state_dir)


class DBConfig(pydantic.BaseModel):
    sqlite_db_file: str = "secretary-records.db"
    """The filename of the sqlite database file, in the state directory."""


class ServerConfig(pydantic.BaseModel):
    # The default a containerised app needs: bound to the loopback of its own namespace it
    # would be reachable from nothing, including the port publishing it. What it is exposed
    # to is decided by what publishes the port, not here. Operators override it in config.yaml.
    host: str = "0.0.0.0"  # noqa: S104
    port: int = 8080
    certfile: str | None = None
    keyfile: str | None = None
    access_log: str = "-"
    error_log: str = "-"

    @property
    def bind(self) -> str:
        return f"{self.host}:{self.port}"

    @property
    def bind_url(self) -> str:
        protocol = "http" if self.keyfile is None else "https"
        return f"{protocol}://{self.host}:{self.port}"


class LoggingConfig(pydantic.BaseModel):
    debug: bool | list[str] = False
    file: str | None = "secretary-records.log"

    @property
    def file_path(self) -> pathlib.Path | None:
        return pathlib.Path(self.file) if self.file is not None else None


class SMTPConfig(pydantic.BaseModel):
    """Where outgoing mail goes.

    No default host: an instance that says nothing about mail sends none, rather than reaching
    for the Foundation's relay because nobody said not to. See `AppConfig.smtp`.
    """

    host: str = pydantic.Field(min_length=1)
    """The relay. An empty one is refused here: it would open the ICLA form (`AppConfig.icla_open`) and mail nothing."""
    port: int = 587


class RolesConfig(pydantic.BaseModel):
    """The secretarial team (REQUIREMENTS.md, section 2 and R-3). The Secretary and the Assistant Secretary are not
    configured: they are the holders of the offices in the roster's record (`app.offices`, #43)."""

    secretarial_team: list[str] = []
    """uids of the members appointed to help the Secretary."""

    @pydantic.model_validator(mode="before")
    @classmethod
    def _no_configured_offices(cls, data: Any) -> Any:
        # a config written before #43 still names the officers here, and would otherwise lose them without a word
        if isinstance(data, dict) and {"secretary", "assistant_secretary"} & data.keys():
            _LOGGER.warning(
                "roles.secretary and roles.assistant_secretary are not read: the holders of the offices are read "
                "from the roster (roster.url)"
            )
        return data


class IclaConfig(pydantic.BaseModel):
    """The ICLA submission form (REQUIREMENTS.md, F-101)."""

    deliver_to: str = "secretary@apache.org"
    """Where a submission is mailed, as an emailed ICLA arrives today, beside the record kept of it."""

    projects_url: str | None = None
    """The Roster's `/api/roster/projects`, the projects a submitter may name (F-102); None offers a text
    field alone."""

    submissions_per_hour: int = 5
    """From one address: the form is open to anybody, and each submission is mail to the Secretary."""


class ServiceConfig(pydantic.BaseModel):
    """A service that asks this one, or that this one asks, by where it answers."""

    url: str
    """Where the service answers over HTTP, `https://host[:port]` with no path. A request a calling service makes
    presents a JWT it signed, and its keys are read at this url to check it (`asfauthz.quart.service_callers`).
    Plain `http` only to a loopback address (`127.0.0.1`, `[::1]`), for development and tests: elsewhere only TLS
    proves who answers (`asfauthz.quart.service_settings.origin`)."""

    @pydantic.field_validator("url")
    @classmethod
    def _an_origin(cls, url: str) -> str:
        from asfauthz.quart.service_settings import origin

        return origin(url)


class RecordsConfig(pydantic.BaseModel):
    """The files of record this tool reads, in svn working copies the host keeps current."""

    iclas_txt: str | None = None
    """`foundation/officers/iclas.txt` in a working copy: the public names the directory publishes come from it
    (`app.records.iclas`). None for an instance without one, which answers no names."""

    @property
    def iclas_txt_path(self) -> pathlib.Path | None:
        return None if self.iclas_txt is None else pathlib.Path(self.iclas_txt)


class AppConfig(pydantic.BaseModel):
    # an error names the field and why, without pydantic's copy of the value: a url may hold a password, and the error
    # reaches the log. A validator's own message may still quote it (`asfauthz.quart.service_settings.origin` does).
    model_config = pydantic.ConfigDict(hide_input_in_errors=True)

    base: BaseConfig = BaseConfig()
    db: DBConfig = DBConfig()
    server: ServerConfig = ServerConfig()
    smtp: SMTPConfig | None = None
    """where outgoing mail goes, or None to send none

    Absent rather than defaulted: in BAT the default was once the Foundation's own relay, so
    every instance that had not been told otherwise - a fresh checkout, the end-to-end harness,
    a preview - addressed real mail to real people. Here the mail goes to people who sent the
    Foundation their personal data, which is a worse place to make that mistake."""
    icla: IclaConfig = IclaConfig()
    roles: RolesConfig = RolesConfig()
    logging: LoggingConfig = LoggingConfig()
    records: RecordsConfig = RecordsConfig()
    directory: ServiceConfig | None = None
    """Where the directory answers: the admins are read from its groups there (`app.admins`), by the JWT this service
    signs, and its keys are read there to check the JWTs it signs. None, and nobody is an admin, and no service may
    call this one."""
    roster: ServiceConfig | None = None
    """Where the roster answers: the holders of the Secretary's offices are read from its public org chart there
    (`app.offices`), and it is not called with a token. None, and nobody holds the Secretary's or the Assistant
    Secretary's role."""

    def is_smtp_configured(self) -> bool:
        return self.smtp is not None

    def icla_open(self) -> bool:
        """Whether the ICLA form takes submissions (REQUIREMENTS.md, F-101): once a relay mails each one to the
        Secretary, or on an instance in dev mode, which is there to try the form. Closed otherwise, so that nobody
        submits an ICLA that only a reader of the queue would ever find."""
        return self.is_smtp_configured() or self.base.dev_mode

    # What the shared modules read of a service's configuration (`asfauthz.quart.service_settings.Settings`). This
    # process is Secretary records, and runs nothing else.

    def runs_here(self, module: str) -> bool:
        del module  # every module of this process is Secretary records'
        return True

    def identity_of(self, module: str) -> str:
        del module  # every module of this process is Secretary records'
        return self.identity

    @property
    def identity(self) -> str:
        from asfauthz.service_identity import names

        return names.SECRETARY_RECORDS

    def hosted(self) -> list[str]:
        return [self.identity]

    def service_url(self, section: str) -> str | None:
        """Where the directory answers; None for any other service, which does not call this one."""
        return self.directory.url if section == "directory" and self.directory is not None else None

    @property
    def state_dir_path(self) -> pathlib.Path:
        return self.base.state_dir_path

    @property
    def public_url(self) -> str:
        return self.base.public_url


def load_app_config(cfg_path: pathlib.Path) -> AppConfig:
    import yaml

    if not cfg_path.exists():
        raise RuntimeError(f"Config file {cfg_path} does not exist")

    return AppConfig.model_validate(yaml.safe_load(cfg_path.read_text()) or {})


def setup_app_config(quart_app: QuartApp, app_config: AppConfig) -> None:
    # the key the shared modules read it under (`asfauthz.quart.service_settings.EXTENSION`)
    quart_app.extensions["app_config"] = app_config


def get() -> AppConfig:
    import asfquart

    return cast("AppConfig", asfquart.APP.extensions["app_config"])  # pyright: ignore [reportAttributeAccessIssue]


if __name__ == "__main__":
    import argparse
    import sys

    parser = argparse.ArgumentParser()
    parser.add_argument("--bind", action="store_true")
    parser.add_argument("--access-log", action="store_true")
    parser.add_argument("--error-log", action="store_true")
    parser.add_argument("--pid-file", action="store_true")
    args = parser.parse_args(sys.argv[1:])

    config = load_app_config(pathlib.Path("config.yaml"))
    if args.bind:
        print(config.server.bind)
    if args.access_log:
        print(config.server.access_log)
    if args.error_log:
        print(config.server.error_log)
    if args.pid_file:
        print(config.base.state_dir_path / "secretary-records.pid")

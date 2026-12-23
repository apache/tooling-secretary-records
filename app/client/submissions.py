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

"""The page of one ICLA submission and the files kept for it (REQUIREMENTS.md, F-51, F-53). Personal data:
every route here is the secretarial roles' alone, and none is cached."""

from __future__ import annotations

from typing import Any, Final

import quart
from asfauthz.quart.access import require_role

from app import db
from app.icla import submission as icla_submission
from app.models.role import SECRETARIAL_ROLES

from . import CLIENT

SIGNINGS: Final = {
    "typed": "A typed name, and the terms agreed to",
    "signed-pdf": "The ICLA signed in the PDF, as the submitter uploaded it",
    "pgp": "The ICLA with a detached PGP signature. Neither is verified yet",
}
"""How each way of signing is said to the reader (`app.icla.fields.Signing`)."""

FILES: Final = {
    "icla.pdf": ("The ICLA, filled in", "application/pdf"),
    "icla-signed.pdf": ("The signed ICLA", "application/pdf"),
    "icla-signed.pdf.asc": ("The PGP signature of the ICLA", "text/plain"),
}
"""The files the form keeps (`app.icla.submission._files`): what each is called to the reader, and its type.
A kept name that is not here is not offered or served."""

_PRIVATE = "private, no-store"


async def _row(submission_id: int) -> db.IclaSubmission:
    # the route takes any run of digits, and SQLite holds a signed 64-bit integer: a larger one names nothing
    if submission_id >= 2**63:
        quart.abort(404, description="No such submission")
    async with db.session() as session:
        row = await session.get(db.IclaSubmission, submission_id)
    if row is None:
        quart.abort(404, description="No such submission")
    return row


def _is_there(row: db.IclaSubmission, name: str) -> bool:
    path = icla_submission.kept_file(row, name)
    return path is not None and path.is_file()


def _kept(row: db.IclaSubmission) -> list[str]:
    """The files kept for `row` that the page knows how to name and open, in the order they were kept."""
    return [name for name in row.files.split(",") if name in FILES]


@CLIENT.route("/submissions/<int:submission_id>")
@require_role(*SECRETARIAL_ROLES, to="read a submission")
async def submission(submission_id: int) -> Any:
    row = await _row(submission_id)
    # a file the row names may be gone from the disk: it is listed as missing rather than as a link to a 404
    kept = [(name, _is_there(row, name)) for name in _kept(row)]
    response = await quart.make_response(
        await quart.render_template(
            "submission.html",
            row=row,
            mail=icla_submission.mail_state(row),
            signing=SIGNINGS.get(row.signing, row.signing),
            kept=kept,
            files=FILES,
        )
    )
    response.headers["Cache-Control"] = _PRIVATE
    return response


@CLIENT.route("/submissions/<int:submission_id>/files/<int:index>")
@require_role(*SECRETARIAL_ROLES, to="read a submission")
async def submission_file(submission_id: int, index: int) -> Any:
    """The `index`th file kept for a submission, as the page lists them, opened in the browser: the types the
    form keeps are PDF and text, which are the safe ones (F-51). A file is named by its place in what the row
    says it kept, so no name in the request is joined to a path."""
    row = await _row(submission_id)
    names = _kept(row)
    path = icla_submission.kept_file(row, names[index]) if index < len(names) else None
    if path is None or not path.is_file():
        quart.abort(404, description="No such file")
    response = await quart.send_file(path, mimetype=FILES[names[index]][1], as_attachment=False)
    response.headers["Cache-Control"] = _PRIVATE
    return response

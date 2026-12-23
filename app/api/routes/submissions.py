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

"""The ICLA submissions the form received, for the secretarial roles' work queue (REQUIREMENTS.md, F-40)."""

import quart
import sqlmodel
from asfauthz.quart.access import require_role

from app import db
from app.api import API
from app.icla import submission
from app.models.role import SECRETARIAL_ROLES

DEFAULT_LIMIT = 100
MAX_LIMIT = 500


@API.route("/submissions")
@require_role(*SECRETARIAL_ROLES, to="read the submissions")
async def submissions() -> quart.Response:
    """The newest submissions first, and how many there are in all. A row carries what a list needs to find
    one - never the postal address, the signature or the files, which are the submission's own page."""
    limit = min(max(quart.request.args.get("limit", DEFAULT_LIMIT, type=int), 1), MAX_LIMIT)
    async with db.session() as session:
        total = (
            await session.execute(sqlmodel.select(sqlmodel.func.count()).select_from(db.IclaSubmission))
        ).scalar_one()
        newest_first = (
            sqlmodel.select(db.IclaSubmission)
            .order_by(sqlmodel.col(db.IclaSubmission.received_at).desc(), sqlmodel.col(db.IclaSubmission.id).desc())
            .limit(limit)
        )
        rows = (await session.execute(newest_first)).scalars()
        listed = {
            "total": total,
            "submissions": [
                {
                    "id": row.id,
                    "receivedAt": row.received_at.isoformat(),
                    "fullName": row.full_name,
                    "email": row.email,
                    "notifyProject": row.notify_project,
                    "signing": row.signing,
                    "mail": submission.mail_state(row),
                }
                for row in rows
            ],
        }
    response = quart.jsonify(listed)
    response.headers["Cache-Control"] = "private, no-store"
    return response

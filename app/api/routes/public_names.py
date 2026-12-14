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

"""What another service asks of the files of record: every account's public name, for the directory."""

import json

import quart
from asfauthz.quart.api import callable_only_by
from asfauthz.service_identity import DIRECTORY

from app import config
from app.api import API
from app.records import iclas


def _json(answer: object, status: int = 200) -> quart.Response:
    """`answer` with its keys as written: the app camel-cases the keys it serialises, and a uid is not a key to
    change."""
    return quart.Response(json.dumps(answer), status, content_type="application/json")


@API.route("/public-names")
@callable_only_by(DIRECTORY)
async def public_names() -> quart.Response:
    """`{public_names: {uid: name}}`: the public name iclas.txt gives each account (`app.records.iclas`), for the
    directory's `public_ldap_people.json`, with its JWT, and for nobody signed in. 503 where no iclas.txt is
    configured, or the one configured cannot be read, rather than an answer that gives nobody a name."""
    path = config.get().records.iclas_txt_path
    if path is None:
        return _json({"error": "no iclas.txt is configured"}, 503)
    try:
        names = await iclas.public_names(path)
    except OSError as ex:
        return _json({"error": f"iclas.txt cannot be read: {type(ex).__name__}"}, 503)
    return _json({"public_names": names})

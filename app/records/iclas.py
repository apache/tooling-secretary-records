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

"""The public names iclas.txt gives: the name each account's owner chose to be known by, which the directory publishes
for the account in `public_ldap_people.json`, as Whimsy's `Person#public_name` takes it.

A line is `uid:legal name:public name:email:form`, with `notinavail` for somebody with no account. Only the uid and the
public name are taken; the legal name and the address stay in the file, and nothing here logs or answers what a line
holds but those two. Read as Whimsy reads it (`ASF::ICLA.each`): a line ends at a newline alone - `splitlines` would
also end one at U+2028 and the like, which in a legal name would shift its end into the uid - and the last line naming
an account is the one that counts.

The reading is BAT's `app.secretary_records.iclas.accounts_in` (apache/tooling-agenda), cut down to the public names;
BAT keeps its own for what it matches until those calls move here too.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pathlib

_NOT_AN_ACCOUNT = "notinavail"
"""What the file puts in the account column for somebody who has none."""

_FIELDS = 5
"""uid, legal name, public name, email, form on file."""


def public_names_in(text: str) -> dict[str, str]:
    """The public name of each account `text` names, by uid: from the last line naming it, and none where that line
    gives none - the directory then publishes LDAP's name. A comment, a short line and a line with no account are
    walked past."""
    named: dict[str, str] = {}
    for line in text.split("\n"):
        line = line.removesuffix("\r")
        if line.startswith("#") or line.count(":") < _FIELDS - 1:
            continue
        uid, _legal, public = (field.strip() for field in line.split(":")[:3])
        if uid and uid != _NOT_AN_ACCOUNT:
            named[uid] = public
    return {uid: name for uid, name in named.items() if name}


async def public_names(path: pathlib.Path) -> dict[str, str]:
    """`public_names_in` the file at `path`, read afresh. `OSError` where it cannot be read: never an answer that names
    nobody for a file that is not there."""
    text = await asyncio.to_thread(path.read_text, encoding="utf-8", errors="replace")
    return public_names_in(text)

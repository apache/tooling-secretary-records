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
"""The directory, as Secretary records asks it for who its admins are: the members of the groups
`cn=infrastructure-root` and `cn=tooling` (`GET /api/directory/groups/<cn>/members`, apache/tooling-directory), on
loopback, answering the suite's admins. `eve` is on the Tooling PMC and `rootonly` is infrastructure root, as the
suite's sessions have them (`tests/behaviour/world.py`). It checks no JWT: the directory's own tests do."""

from __future__ import annotations

import http.server
import json
import threading
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from collections.abc import Iterator

ADMIN_GROUPS: Final[dict[str, list[str]]] = {
    "infrastructure-root": ["rootonly"],
    "tooling": ["eve"],
}
"""The two groups an admin is a member of, and the suite's members of each."""

_PREFIX: Final = "/api/directory/groups/"
_SUFFIX: Final = "/members"


def admins() -> set[str]:
    """Everybody the groups name."""
    return {uid for members in ADMIN_GROUPS.values() for uid in members}


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        path = self.path.split("?")[0]
        group = path.removeprefix(_PREFIX).removesuffix(_SUFFIX)
        if not (path.startswith(_PREFIX) and path.endswith(_SUFFIX)) or group not in ADMIN_GROUPS:
            self.send_error(404)
            return
        body = json.dumps(ADMIN_GROUPS[group]).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: Any) -> None:
        return None


def serving() -> Iterator[str]:
    """The admin groups on loopback, in a thread of its own, until the iterator is closed: its url."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()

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
"""The roster, as Secretary records asks it for who holds the Secretary's offices: its public org chart
(`GET /api/roster/orgchart`, apache/tooling-roster), on loopback, answering the suite's office holders. `ada` is the
Secretary and `bea` the Assistant Secretary, as the suite's configured roles have them (`tests/conftest.py`)."""

from __future__ import annotations

import http.server
import json
import threading
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from collections.abc import Iterator


def _office(office_id: str, name: str, holder: str | None) -> dict[str, Any]:
    return {
        "id": office_id,
        "name": name,
        "kind": "executive-office",
        "holder": holder,
        "reports_to": "board",
        "basis": "kind",
    }


ORGCHART: Final[list[dict[str, Any]]] = [
    {"id": "board", "name": "Board of Directors", "kind": "board", "holder": None, "reports_to": None, "basis": "root"},
    _office("president", "President", "dan"),
    _office("secretary", "Secretary", "ada"),
    _office("assistant-secretary", "Assistant Secretary", "bea"),
]
"""The chart as the roster answers it, with the two offices whose holders are Secretary records' and an office that
is not, held by somebody who holds no role here."""


def holders(chart: list[dict[str, Any]] = ORGCHART) -> dict[str, str]:
    """Who holds each office on the chart, by its name."""
    return {entry["name"]: entry["holder"] for entry in chart if entry["holder"]}


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path.split("?")[0] != "/api/roster/orgchart":
            self.send_error(404)
            return
        body = json.dumps(ORGCHART).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: Any) -> None:
        return None


def serving() -> Iterator[str]:
    """The roster's org chart on loopback, in a thread of its own, until the iterator is closed: its url."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()

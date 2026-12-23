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
"""What the tests ask of `app.access` for a session: the roles somebody holds on a request that carries it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app import access

if TYPE_CHECKING:
    import asfquart.session

    from app.models.role import Role


def roles_of(client_session: asfquart.session.ClientSession) -> frozenset[Role]:
    """What `access.holding_of` says somebody holds on a request with this session, the roles they act as among them."""
    held = access.holding_of(str(client_session.uid), client_session.metadata or {})
    return held.roles | held.assumed


def assumed_roles_of(client_session: asfquart.session.ClientSession) -> frozenset[Role]:
    """The roles an admin in dev mode acts as on a request with this session."""
    return access.holding_of(str(client_session.uid), client_session.metadata or {}).assumed

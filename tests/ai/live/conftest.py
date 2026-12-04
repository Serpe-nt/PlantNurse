"""Live tests spend real money. They are skipped unless --run-live is given; the credentials come from
the SDK's own resolution (environment or profile), never from this repository."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator

import pytest
from anthropic import AsyncAnthropic
from pytest_socket import enable_socket

from plantnurse.ai.gateway import Gateway
from plantnurse.ai.ledger import Ledger
from plantnurse.clock import ManualClock
from plantnurse.container import Database


@pytest.fixture(autouse=True)
def _no_network() -> Iterator[None]:
    # Overrides the root conftest's block (by name) so live tests reach the API; see docs/requests/ai-006.md.
    enable_socket()
    yield


@pytest.fixture
async def live_client() -> AsyncIterator[AsyncAnthropic]:
    client = AsyncAnthropic()
    yield client
    await client.close()


@pytest.fixture
def live_gateway(live_client: AsyncAnthropic, ledger: Ledger, manual_clock: ManualClock) -> Gateway:
    return Gateway(live_client, ledger, manual_clock)


@pytest.fixture
def live_db(db: Database) -> Database:
    return db

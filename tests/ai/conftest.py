"""Fixtures of the ai tests: a migrated temporary database, the ledger, the shared fake client, a gateway."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from plantnurse.ai.gateway import Gateway
from plantnurse.ai.ledger import Ledger
from plantnurse.ai.ledger_queries import SqlLedgerQueries
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Database
from plantnurse.db.models.ai import AiCallRow
from plantnurse.db.models.services import PlantRow, UserRow
from plantnurse.domain.enums import Role
from plantnurse.domain.ids import PlantId
from plantnurse.state import StateHandle
from tests.fakes.claude_client import FakeClaudeClient

ZONE = "Europe/Berlin"


@pytest.fixture
async def db(migrated_db: Settings) -> AsyncIterator[Database]:
    database = Database(migrated_db)
    yield database
    await database.close()


@pytest.fixture
def state(db: Database, manual_clock: ManualClock) -> StateHandle:
    return StateHandle("ai", db, manual_clock)


@pytest.fixture
def ledger(db: Database, state: StateHandle, manual_clock: ManualClock) -> Ledger:
    async def zone() -> str:
        return ZONE

    return Ledger(db, state, manual_clock, zone)


@pytest.fixture
def queries(db: Database, state: StateHandle, manual_clock: ManualClock) -> SqlLedgerQueries:
    return SqlLedgerQueries(db, state, manual_clock)


@pytest.fixture
def fake() -> FakeClaudeClient:
    return FakeClaudeClient()


@pytest.fixture
def gateway(fake: FakeClaudeClient, ledger: Ledger, manual_clock: ManualClock) -> Gateway:
    return Gateway(fake, ledger, manual_clock)


async def seed_plants(
    db: Database, nicknames: Sequence[str], *, telegram_user_id: int = 7001
) -> list[PlantId]:
    """Plant rows for the ledger's foreign key (the plants table belongs to services; no real Inventory
    exists in this track yet, so the tests seed minimal rows)."""
    at = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)
    async with db.transaction() as session:
        user = UserRow(
            telegram_user_id=telegram_user_id, display_name="Seed", role=Role.admin, joined_at=at
        )
        session.add(user)
        await session.flush()
        plants = [PlantRow(nickname=n, added_by=user.id, added_at=at) for n in nicknames]
        session.add_all(plants)
        await session.flush()
        return [PlantId(p.id) for p in plants]


async def call_rows(db: Database) -> list[AiCallRow]:
    async with db.session() as session:
        rows = list((await session.execute(select(AiCallRow).order_by(AiCallRow.id))).scalars())
        session.expunge_all()  # the session rolls back on exit, which would expire attached rows
        return rows

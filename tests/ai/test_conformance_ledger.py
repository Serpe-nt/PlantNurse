"""Acceptance 14: the ledger-query conformance suite (tests/contracts/ai_routes.py) against the real
implementation, on a migrated SQLite file. The arrange hooks include `actor` (with helper2) and `ledger()`."""

from __future__ import annotations

from datetime import datetime

import pytest

from plantnurse.ai.ledger import Ledger
from plantnurse.ai.ledger_queries import SqlLedgerQueries
from plantnurse.clock import ManualClock
from plantnurse.container import Database
from plantnurse.domain.actor import STRANGER, SYSTEM, Actor
from plantnurse.domain.ai import AiCallRecord, LedgerQueries
from plantnurse.domain.enums import RouterStage
from plantnurse.domain.ids import PlantId
from tests.ai.conftest import seed_plants
from tests.contracts.ai_routes import LedgerQueriesConformance
from tests.contracts.subject import Subject
from tests.fakes.ai_routes import ADMIN, HELPER, HELPER2


class LedgerArrange:
    """The ledger-side arrange hooks; plants are seeded rows (the plants table is services')."""

    def __init__(self, db: Database, ledger: Ledger, queries: SqlLedgerQueries) -> None:
        self._db = db
        self._ledger = ledger
        self._queries = queries
        self._seeded = 0

    def actor(self, name: str) -> Actor:
        return {
            "admin": ADMIN,
            "helper": HELPER,
            "helper2": HELPER2,
            "stranger": STRANGER,
            "system": SYSTEM,
        }[name]

    async def plant(
        self, nickname: str, species_key: str | None = None, room: str | None = None
    ) -> PlantId:
        (plant_id,) = await seed_plants(self._db, [nickname], telegram_user_id=7100 + self._seeded)
        self._seeded += 1
        return plant_id

    async def record_call(self, record: AiCallRecord) -> None:
        await self._ledger.record_call(record)

    async def record_router_stage(self, stage: RouterStage, at: datetime) -> None:
        await self._ledger.record_router_stage(stage, at)

    def ledger(self) -> LedgerQueries:
        return self._queries


class TestLedgerQueriesConformance(LedgerQueriesConformance):
    @pytest.fixture
    def subject(
        self,
        db: Database,
        ledger: Ledger,
        queries: SqlLedgerQueries,
        manual_clock: ManualClock,
    ) -> Subject[LedgerQueries]:
        return Subject(impl=queries, clock=manual_clock, arrange=LedgerArrange(db, ledger, queries))

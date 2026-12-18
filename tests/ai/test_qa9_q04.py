"""QA round 9, batch Q04 (ai): a city change across zones makes the soft spend watch read the household zone
again (B083.longhaul.1, B083.calendar.1)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast

import pytest

from plantnurse.ai.ledger import Ledger
from plantnurse.ai.spend import SpendWatch
from plantnurse.app import build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Container
from plantnurse.domain import events as ev
from plantnurse.domain.enums import Route
from plantnurse.domain.nudges import AdminNotices
from plantnurse.domain.services import Household
from plantnurse.events import emit
from tests.ai.hardening.conftest import record
from tests.fakes.claude_client import FakeClaudeClient
from tests.fakes.plugin_core import FakeWorld

# 23:30 UTC on 30 June: Kiritimati (UTC+14) is already in July, New York (UTC-4) is still in June.
NOW = datetime(2026, 6, 30, 23, 30, tzinfo=UTC)
OLD_ZONE = "Pacific/Kiritimati"
NEW_ZONE = "America/New_York"


class _MovableHousehold:
    """Only what the spend watch reads: the threshold and the zone, and the zone can change."""

    def __init__(self, zone: str) -> None:
        self.zone = zone

    async def settings(self) -> SimpleNamespace:
        return SimpleNamespace(spend_soft_threshold_usd=Decimal("0.05"))

    async def time_zone(self) -> str:
        return self.zone


@pytest.fixture
async def container(
    migrated_db: Settings, manual_clock: ManualClock, fake_services: FakeWorld
) -> AsyncIterator[Container]:
    app = build_app(migrated_db, manual_clock, None, FakeClaudeClient(), packages=["plantnurse.ai"])
    app.container.provide(AdminNotices, fake_services.notices)
    yield app.container
    await app.container.db.close()


async def test_a_city_change_across_zones_notices_the_month_of_the_new_zone(
    container: Container, manual_clock: ManualClock
) -> None:
    home = _MovableHousehold(OLD_ZONE)
    container.provide(Household, cast(Any, home))
    manual_clock.set(NOW)
    # $0.06 at 23:30 UTC: the write observer sees July in Kiritimati and emits the 2026-07 notice
    await container.get(Ledger).record_call(
        record(Route.router, at=manual_clock.now(), output_tokens=6000)
    )
    spend = container.get(SpendWatch)
    assert spend._notified == "2026-07"

    # the household moves to New York, where it is still June, so the same spend is June's
    home.zone = NEW_ZONE
    async with container.db.transaction() as session:
        await emit(
            session, ev.LocationChangedEvent(occurred_at=manual_clock.now(), location_id=None)
        )
    await container.events.drain()

    assert await spend.check() is True
    assert spend._notified == "2026-06"

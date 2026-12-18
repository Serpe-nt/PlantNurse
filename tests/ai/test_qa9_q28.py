"""QA round 9, Q28: `scripts/ai_report.py` without --zone reports in the household's zone."""

from __future__ import annotations

import asyncio

import pytest
from scripts import ai_report

from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Database
from plantnurse.domain.actor import Actor
from plantnurse.domain.enums import ActorKind
from plantnurse.domain.ids import MemberId
from plantnurse.domain.light_weather import GeocodeCandidate
from plantnurse.services.common.uow import UnitOfWork
from plantnurse.services.household.service import HouseholdService

ARGV = ["--from", "2026-12-01", "--to", "2026-12-31"]


def _set_city(settings: Settings, clock: ManualClock, zone: str) -> None:
    async def arrange() -> None:
        db = Database(settings)
        try:
            service = HouseholdService(UnitOfWork(db, clock), settings.default_time_zone)
            await service.ensure_row()
            await service.set_location(
                Actor(ActorKind.admin, MemberId(1)),
                GeocodeCandidate(
                    city="Berlin", region=None, country="Germany", country_code="DE",
                    latitude=52.52, longitude=13.4, elevation_m=34.0, time_zone=zone,
                ),
            )  # fmt: skip
        finally:
            await db.close()

    asyncio.run(arrange())


def test_default_zone_is_the_household_city_zone(
    migrated_db: Settings, manual_clock: ManualClock, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = migrated_db.model_copy(update={"default_time_zone": "UTC"})
    _set_city(settings, manual_clock, "Europe/Berlin")
    assert ai_report.main(ARGV, settings=settings, clock=manual_clock) == 0
    assert "(Europe/Berlin)" in capsys.readouterr().out.splitlines()[0]


def test_without_a_city_the_settings_default_is_used(
    migrated_db: Settings, manual_clock: ManualClock, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = migrated_db.model_copy(update={"default_time_zone": "Europe/Kyiv"})
    assert ai_report.main(ARGV, settings=settings, clock=manual_clock) == 0
    assert "(Europe/Kyiv)" in capsys.readouterr().out.splitlines()[0]


def test_an_explicit_zone_beats_the_household_zone(
    migrated_db: Settings, manual_clock: ManualClock, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = migrated_db.model_copy(update={"default_time_zone": "UTC"})
    _set_city(settings, manual_clock, "Europe/Berlin")
    argv = [*ARGV, "--zone", "Asia/Tokyo"]
    assert ai_report.main(argv, settings=settings, clock=manual_clock) == 0
    assert "(Asia/Tokyo)" in capsys.readouterr().out.splitlines()[0]

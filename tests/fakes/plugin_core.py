"""Fixtures of the core fakes, loaded as a pytest plugin by tests/conftest.py (T03).

manual_clock    a ManualClock at 2026-12-01 06:00 Europe/Berlin, held in UTC
migrated_db     Settings of a temporary data directory whose SQLite file is upgraded to head
fake_services   a FakeWorld: every core fake on one shared store (FakeServices plus engine, nudges,
                care advisor and job runner), the clock and the arrange hooks
canonical_household   the canonical household loaded into fake_services; yields its HouseholdIds
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest

from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.db.migrate import upgrade_to_head
from plantnurse.domain.actor import Actor, member_actor
from tests.fakes.care_advisor import FakeCareAdvisor, FakeCareAdvisorArrange
from tests.fakes.engine import (
    FakeDecisionStoreArrange,
    FakeEngine,
    FakeEngineArrange,
    FakeJobRunner,
    FakeJobRunnerArrange,
    ProfileBook,
)
from tests.fakes.household import HouseholdIds, load_household
from tests.fakes.nudges import FakeAdminNotices, FakeNudgeSink, FakeNudgeStore, FakeUrgentAlerts
from tests.fakes.services import FakeServices

START = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)  # 2026-12-01 06:00 in Berlin (UTC+1)
ZONE = "Europe/Berlin"
BOT_TOKEN = "123456:dummy"


@dataclass
class FakeWorld:
    """Every core fake on one shared store, and the arrange hooks that go with them."""

    clock: ManualClock
    services: FakeServices
    profiles: ProfileBook
    engine: FakeEngine
    nudges: FakeNudgeStore
    urgent: FakeUrgentAlerts
    notices: FakeAdminNotices
    sink: FakeNudgeSink
    jobs: FakeJobRunner
    advisor: FakeCareAdvisor
    engine_arrange: FakeEngineArrange
    jobs_arrange: FakeJobRunnerArrange
    decisions_arrange: FakeDecisionStoreArrange
    advisor_arrange: FakeCareAdvisorArrange

    async def admin(self) -> Actor:
        member = await self.services.users.ensure_admin(self.services.store.admin_telegram_id)
        return member_actor(member.id, member.role)


def build_world(clock: ManualClock) -> FakeWorld:
    services = FakeServices(clock, default_time_zone=ZONE)
    profiles = ProfileBook()
    engine = FakeEngine(services.store, profiles=profiles)
    nudges = FakeNudgeStore(services.store)
    advisor = FakeCareAdvisor(services, engine, profiles)
    engine.nudges = nudges
    engine.advisor = advisor
    jobs = FakeJobRunner(services.store)
    return FakeWorld(
        clock=clock,
        services=services,
        profiles=profiles,
        engine=engine,
        nudges=nudges,
        urgent=FakeUrgentAlerts(services.store, nudges),
        notices=FakeAdminNotices(services.store, nudges),
        sink=FakeNudgeSink(services.store),
        jobs=jobs,
        advisor=advisor,
        engine_arrange=FakeEngineArrange(services, engine),
        jobs_arrange=FakeJobRunnerArrange(jobs),
        decisions_arrange=FakeDecisionStoreArrange(services, engine),
        advisor_arrange=FakeCareAdvisorArrange(services, engine, profiles, advisor, clock),
    )


@pytest.fixture
def manual_clock() -> ManualClock:
    return ManualClock(START)


@pytest.fixture
def migrated_db(tmp_path: Path, manual_clock: ManualClock) -> Settings:
    settings = Settings(
        _env_file=None,
        env="test",
        telegram_bot_token=BOT_TOKEN,
        telegram_bot_username="test_plant_bot",
        admin_user_id=100001,
        anthropic_api_key="test-anthropic-key",
        data_dir=tmp_path / "data",
    )
    upgrade_to_head(settings, manual_clock)
    return settings


@pytest.fixture
def fake_services(manual_clock: ManualClock) -> FakeWorld:
    return build_world(manual_clock)


@pytest.fixture
async def canonical_household(fake_services: FakeWorld) -> HouseholdIds:
    return await load_household(
        fake_services.services.bundle, await fake_services.admin(), species=fake_services.profiles
    )

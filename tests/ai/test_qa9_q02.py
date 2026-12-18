"""QA round 9, batch Q02 (ai): review window across a clock change, long guard-checked answers, roster lines,
unmapped batch results, identify calibration, and the zone of the cache and spend watches."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast

import pytest

from plantnurse.ai.cache_watch import CacheWatch
from plantnurse.ai.evaluation.cases import IdentifyCase, Source
from plantnurse.ai.evaluation.grading import ObservedIdentify, grade_identify
from plantnurse.ai.evaluation.scoring import score
from plantnurse.ai.gateway import BatchItem, CallContext, Gateway
from plantnurse.ai.guard_check import GuardChecker
from plantnurse.ai.ledger import Ledger
from plantnurse.ai.review import WeeklyReviewer
from plantnurse.ai.router import SqlRouter
from plantnurse.ai.spend import SpendWatch
from plantnurse.app import build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Container, Database
from plantnurse.domain import events as ev
from plantnurse.domain.ai import GuardCheckOutput
from plantnurse.domain.engine import Hold
from plantnurse.domain.enums import Language, Route
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.nudges import AdminNotices
from plantnurse.domain.services import Household
from plantnurse.events import emit
from tests.ai import stubs
from tests.ai.conftest import call_rows
from tests.ai.hardening.conftest import record
from tests.fakes import claude_client as cc
from tests.fakes.claude_client import FakeClaudeClient, Usage
from tests.fakes.plugin_core import FakeWorld


# -- M011.time.1: the review window is 7 household-local days ----------------------------------------
class _Health:
    def __init__(self, changes: list[SimpleNamespace]) -> None:
        self._changes = changes

    async def status_history(self, plant_id: object, since: datetime) -> list[SimpleNamespace]:
        return [h for h in self._changes if h.happened_at >= since]

    async def open_symptoms(self, plant_id: object) -> list[object]:
        return []

    async def photo_comparisons(self, plant_id: object) -> list[object]:
        return []


class _Care:
    async def readings(self, plant_id: object, since: datetime) -> list[object]:
        return []

    async def entries(self, plant_id: object, since: datetime) -> list[object]:
        return []


class _Household:
    async def time_zone(self) -> str:
        return "Europe/Kyiv"


async def _no_plan(plant_id: object) -> list[str]:
    return []


async def _week_text(change_at: datetime, now: datetime) -> str:
    change = SimpleNamespace(
        happened_at=change_at,
        old_status=SimpleNamespace(value="healthy"),
        new_status=SimpleNamespace(value="stressed"),
        reason=None,
    )
    stub = SimpleNamespace(
        _ports=SimpleNamespace(household=_Household(), health=_Health([change]), care=_Care()),
        _plan_lines=_no_plan,
    )
    plant = SimpleNamespace(id=1, status=SimpleNamespace(value="stressed"))
    return await WeeklyReviewer._week_text(stub, plant, now)  # type: ignore[arg-type]


async def test_review_window_reaches_back_seven_local_days_across_the_autumn_change() -> None:
    now = datetime(2026, 10, 26, 3, 0, tzinfo=UTC)  # Monday 05:00 Kyiv, after the 2026-10-25 change
    text = await _week_text(
        datetime(2026, 10, 19, 2, 30, tzinfo=UTC), now
    )  # 05:30 EEST on the 19th
    assert "- 2026-10-19 healthy to stressed" in text


async def test_review_window_still_excludes_a_change_before_the_seven_local_days() -> None:
    now = datetime(2026, 10, 26, 3, 0, tzinfo=UTC)
    text = await _week_text(
        datetime(2026, 10, 19, 1, 30, tzinfo=UTC), now
    )  # 04:30 EEST: before 05:00
    assert "healthy to stressed" not in text


# -- M005.limits.1: the guard check sees the whole answer ---------------------------------------------
class _RecordingGateway:
    def __init__(self) -> None:
        self.sent: list[str] = []

    async def run(self, route: Any, parts: Any, **kwargs: Any) -> Any:
        self.sent.append(parts.input_text)

        class _Result:
            ok = True
            output = GuardCheckOutput(contradicts_water_hold=False, contradicts_feed_hold=False)

        return _Result()


async def test_guard_check_sees_watering_advice_after_the_first_4000_characters() -> None:
    answer = "Keep the plant in bright indirect light and check the leaves weekly. " * 80
    answer += "Water it today, the soil is dry all the way down."
    assert len(answer) > 4_000
    gateway = _RecordingGateway()
    hold = Hold(kind="water", reason="Soil still wet.", evidence=())
    await GuardChecker(cast(Any, gateway)).correction((hold,), answer, CallContext(), Language.en)
    assert "Water it today, the soil is dry all the way down." in gateway.sent[0]


# -- M011.limits.1: one roster line per plant ----------------------------------------------------------
async def _async(value: Any) -> Any:
    return value


def _plant(pid: int, nickname: str) -> Any:
    return SimpleNamespace(
        id=PlantId(pid),
        nickname=nickname,
        species_name="Ficus",
        species_key=None,
        placement=SimpleNamespace(room_id=RoomId(1), spot_distance=None, spot_side=None),
    )


async def test_roster_line_with_a_newline_in_the_nickname_stays_one_line() -> None:
    rooms = [SimpleNamespace(id=RoomId(1), name="Kitchen\nsill")]
    plants = [_plant(1, "Basil\n2. Fern"), _plant(2, "Cactus")]
    inventory = SimpleNamespace(rooms=lambda: _async(rooms), plants=lambda: _async(plants))
    router = SqlRouter(
        gateway=cast(Any, None),
        ports=cast(Any, SimpleNamespace(inventory=inventory, species=None)),
        ledger=cast(Any, lambda: None),
        users=lambda: None,
        clock=cast(Any, SimpleNamespace(now=lambda: datetime(2026, 1, 1, 9, 0, tzinfo=UTC))),
    )
    entries = await router._roster()
    assert len(entries) == 2
    assert all("\n" not in e.line for e in entries)
    assert entries[0].line.startswith("Basil 2. Fern | ")
    assert "Kitchen sill" in entries[0].line


# -- M008.spend.1: a batch result the caller no longer maps still lands in the ledger -------------------
USAGE = Usage(
    input_tokens=1000,
    cache_write_5m_tokens=2000,
    cache_write_1h_tokens=3000,
    cache_read_tokens=4000,
    output_tokens=500,
)


async def test_batch_result_missing_from_the_caller_map_writes_its_ledger_row(
    gateway: Gateway, fake: FakeClaudeClient, db: Database
) -> None:
    route = Route.weekly_review
    items = {
        cid: BatchItem(cid, stubs.parts(route), stubs.binding(route))
        for cid in ("wr-1-2026W49", "wr-2-2026W49")
    }
    batch_id = await gateway.submit_batch(route, list(items.values()))
    fake.script_batch("wr-1-2026W49", cc.ok(stubs.stub_out(answer="one"), USAGE))
    fake.script_batch("wr-2-2026W49", cc.ok(stubs.stub_out(answer="two"), USAGE))
    fake.finish_batch(batch_id)

    out = await gateway.read_batch(route, batch_id, {"wr-1-2026W49": items["wr-1-2026W49"]})
    assert list(out) == ["wr-1-2026W49"]  # nothing is returned for the unmapped one
    await gateway.read_batch(route, batch_id, {"wr-1-2026W49": items["wr-1-2026W49"]})  # a re-read

    rows = await call_rows(db)
    assert sorted(r.batch_custom_id or "" for r in rows) == ["wr-1-2026W49", "wr-2-2026W49"]
    unmapped = next(r for r in rows if r.batch_custom_id == "wr-2-2026W49")
    assert unmapped.plant_id is None
    assert unmapped.input_tokens > 0 and unmapped.cost_micros > 0


# -- M013.numeric.1: identify calibration is judged on the top candidate ------------------------------------
def _case(genus: str) -> IdentifyCase:
    return IdentifyCase(
        id=f"identify-{genus}-1",
        title="t",
        source=Source(name="Wikimedia Commons", ref="r", url="https://example.org/x"),
        image_files=(f"{genus}/x.jpg",),
        genus=genus,
        licence="CC0",
    )


def test_identify_calibration_counts_a_wrong_top_candidate_as_wrong() -> None:
    seen = ObservedIdentify(unknown=False, genera=("aloe", "dracaena", "monstera"), confidence=0.9)
    grade = grade_identify(_case("monstera"), seen)
    assert grade.checks[0].after is True  # still a top-3 hit
    assert grade.calibration is not None and grade.calibration.correct is False
    _, after, _ = score([grade])
    high = [c for c in after if c.check == "calibration:0.80-1.00" and c.route is Route.identify]
    assert (high[0].passed, high[0].total) == (0, 1)


def test_identify_calibration_counts_a_right_top_candidate_as_right() -> None:
    seen = ObservedIdentify(unknown=False, genera=("monstera", "aloe"), confidence=0.9)
    grade = grade_identify(_case("monstera"), seen)
    assert grade.calibration is not None and grade.calibration.correct is True


# -- M005.time.1: a city change makes the watches read the household zone again -----------------------------
@pytest.fixture
async def container(
    migrated_db: Settings, manual_clock: ManualClock, fake_services: FakeWorld
) -> AsyncIterator[Container]:
    app = build_app(migrated_db, manual_clock, None, FakeClaudeClient(), packages=["plantnurse.ai"])
    app.container.provide(Household, fake_services.services.household)
    app.container.provide(AdminNotices, fake_services.notices)
    yield app.container
    await app.container.db.close()


async def test_a_city_change_drops_the_cached_zone_of_both_watches(
    container: Container, manual_clock: ManualClock
) -> None:
    manual_clock.set(
        datetime(2026, 12, 31, 14, 0, tzinfo=UTC)
    )  # Berlin: December, Kiritimati: January
    await container.get(Ledger).record_call(
        record(at=manual_clock.now(), write_1h=2000, input_tokens=60, session_id="s1")
    )
    watch, spend = container.get(CacheWatch), container.get(SpendWatch)
    spend._zone_seen = "Europe/Berlin"  # what a check leaves behind
    assert watch._zone_seen is not None

    # the household service publishes this event when the admin sets a city (the fake only lists it)
    async with container.db.transaction() as session:
        await emit(
            session, ev.LocationChangedEvent(occurred_at=manual_clock.now(), location_id=None)
        )
    await container.events.drain()

    assert watch._zone_seen is None
    assert spend._zone_seen is None

"""guarded_advice: the fast path gives exactly what the full read gives, at every step, and nothing
it answers can be older than the last committed change (it keeps no answer between two calls)."""

from __future__ import annotations

import random
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any, cast

import pytest

import plantnurse.engine.evaluation.engine as engine_module
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.ai import SpeciesKnowledge
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import GuardedAdvice
from plantnurse.domain.enums import (
    CheckKind,
    DecisionAction,
    EnvironmentKind,
    GrowingMedium,
    Language,
    PlantStatus,
    ReadingLevel,
    StatusSource,
    WateringSensitivity,
)
from plantnurse.domain.errors import NotFound, ValidationFailed
from plantnurse.domain.ids import PlantId
from plantnurse.domain.light_weather import HeatingSeason, Weather
from plantnurse.domain.services import UndoTarget
from plantnurse.engine.evaluation.engine import SnapshotDeps
from plantnurse.engine.guards.rules import check_kind_for
from tests.engine.conftest import EngineWorld, proposal
from tests.engine.support import AVG, DAY, HOUR, MIN, diagnosis, past_calibration, read_ago

FD = CheckKind.finger_depth


async def full(w: EngineWorld, pid: PlantId) -> GuardedAdvice:
    """The reference: the whole snapshot, state included, as before the fast path."""
    return (await w.engine._snapshot(pid, need_core=True)).advice


async def same(w: EngineWorld, pid: PlantId) -> GuardedAdvice:
    fast = await w.engine.guarded_advice(pid)
    assert fast == await full(w, pid)
    assert (await w.engine.evaluation_state(pid)).guards == fast
    return fast


# -- one test per source of change: the next call sees it ----------------------------------------


async def _wet(w: EngineWorld, pid: PlantId) -> None:
    await read_ago(w, pid, FD, ReadingLevel.wet, MIN)


async def _watered(w: EngineWorld, pid: PlantId) -> None:
    now = w.clock.now()
    await w.watering(pid, happened_at=now - MIN, recorded_at=now)


async def _status(w: EngineWorld, pid: PlantId) -> None:
    await w.health.set_status(
        w.admin, pid, PlantStatus.critical, reason="arranged", source=StatusSource.admin
    )


async def _next_day(w: EngineWorld, pid: PlantId) -> None:
    w.clock.set(w.clock.now() + DAY)


async def _hours_later(w: EngineWorld, pid: PlantId) -> None:
    w.clock.set(w.clock.now() + 5 * HOUR)


async def _profile(w: EngineWorld, pid: PlantId) -> None:
    key = (await w.inventory.plant(pid)).species_key
    assert key is not None
    profile = await w.book.get(key)
    assert profile is not None
    w.book.put(
        profile.model_copy(update={"watering_sensitivity": WateringSensitivity.drought_tolerant})
    )


async def _decision(w: EngineWorld, pid: PlantId) -> None:
    await w.engine.evaluate_plant(pid)


SOURCES: list[Callable[[EngineWorld, PlantId], Awaitable[None]]] = [
    _wet,
    _watered,
    _status,
    _next_day,
    _hours_later,
    _decision,
]


@pytest.mark.parametrize("change", SOURCES, ids=[f.__name__.strip("_") for f in SOURCES])
async def test_the_next_call_sees_each_change(
    bare_world: EngineWorld, change: Callable[[EngineWorld, PlantId], Awaitable[None]]
) -> None:
    w = bare_world
    pid = await past_calibration(w)
    await read_ago(w, pid, FD, ReadingLevel.dry, 3 * HOUR)  # ready: water is advised
    before = await same(w, pid)
    assert before.action is DecisionAction.water
    await change(w, pid)
    after = await same(w, pid)
    assert after != before


async def test_a_changed_profile_is_seen_by_the_next_call(bare_world: EngineWorld) -> None:
    # No ready reading here: beside one the advice carries no estimate, which is all a profile
    # change reaches, so the arrangement is the estimate alone.
    w = bare_world
    pid = await past_calibration(w)
    before = await same(w, pid)
    assert before.estimates
    await _profile(w, pid)
    after = await same(w, pid)
    assert after != before


async def test_a_diagnosis_is_seen_by_the_next_call(bare_world: EngineWorld) -> None:
    w = bare_world
    pid = await past_calibration(w, status=PlantStatus.stressed)
    before = await same(w, pid)
    assert before.feed.value == "held"
    await w.health.record_diagnosis(SYSTEM, pid, diagnosis(nutrient=True), analysis_id=None)
    after = await same(w, pid)
    assert after.feed.value == "half"


async def test_an_undone_reading_is_gone_from_the_next_call(bare_world: EngineWorld) -> None:
    w = bare_world
    pid = await past_calibration(w)
    ready = await same(w, pid)
    wet = await read_ago(w, pid, FD, ReadingLevel.wet, MIN)
    assert (await same(w, pid)).action is not DecisionAction.water
    await w.care.undo(w.admin, UndoTarget(kind="reading", id=int(wet)))
    again = await same(w, pid)
    assert again.action == ready.action
    assert again.evidence == ready.evidence


async def test_rain_on_an_exposed_plant_is_seen_by_the_next_call(bare_world: EngineWorld) -> None:
    w = bare_world
    pid = await past_calibration(w, outdoor=True, rain_exposed=True)
    before = await same(w, pid)
    now = w.clock.now()
    await w.care.record_environment_event(
        SYSTEM,
        pid,
        EnvironmentKind.rain,
        amount_mm=4.0,
        period_start=now - 3 * HOUR,
        period_end=now - 2 * HOUR,
        dedupe_key="rain-1",
    )
    after = await same(w, pid)
    assert after != before
    assert any(h.kind == "water" for h in after.holds)


async def test_an_archived_plant_is_not_found_by_the_next_call(bare_world: EngineWorld) -> None:
    w = bare_world
    pid = await past_calibration(w)
    await same(w, pid)
    await w.inventory.archive(w.admin, pid)
    with pytest.raises(NotFound):
        await w.engine.guarded_advice(pid)


# -- a long random run: fast equals the full read after every step ------------------------------


async def test_a_long_random_run_never_differs_from_the_full_read(bare_world: EngineWorld) -> None:
    w = bare_world
    rng = random.Random(20261215)
    plants = [
        await past_calibration(w),
        await past_calibration(w, sensitivity=WateringSensitivity.moisture_loving),
        await past_calibration(w, outdoor=True, rain_exposed=True),
        await past_calibration(w, medium=GrowingMedium.clay_pebbles_reservoir),
        await past_calibration(w, medium=GrowingMedium.water_culture),
        await w.new_plant(sensitivity=None),
    ]
    reading_ids: dict[PlantId, list[int]] = {p: [] for p in plants}
    rain_n = 0

    async def reading(pid: PlantId) -> None:
        plant = await w.inventory.plant(pid)
        kind = check_kind_for(plant.medium, AVG)
        if kind is None:
            return
        ago = rng.choice([MIN, HOUR, 5 * HOUR, 30 * HOUR])
        levels = list(ReadingLevel)
        rng.shuffle(levels)
        for level in levels:  # the first level that this check kind has
            try:
                done = await read_ago(w, pid, kind, level, ago)
            except ValidationFailed:
                continue
            reading_ids[pid].append(int(done))
            return

    async def undo(pid: PlantId) -> None:
        if reading_ids[pid]:
            await w.care.void(w.admin, UndoTarget(kind="reading", id=reading_ids[pid].pop()))

    async def watering(pid: PlantId) -> None:
        if (await w.inventory.plant(pid)).medium is GrowingMedium.water_culture:
            return
        now = w.clock.now()
        back = rng.choice([MIN, HOUR, 14 * HOUR])
        await w.watering(pid, happened_at=now - back, recorded_at=now)

    async def decide(pid: PlantId) -> None:
        w.advisor.reply = lambda s: proposal(
            s, action=rng.choice([DecisionAction.water, DecisionAction.skip]), review_in_days=3
        )
        await w.engine.evaluate_plant(pid)

    async def rain(pid: PlantId) -> None:
        nonlocal rain_n
        rain_n += 1
        now = w.clock.now()
        await w.care.record_environment_event(
            SYSTEM,
            pid,
            EnvironmentKind.rain,
            amount_mm=3.0,
            period_start=now - 3 * HOUR,
            period_end=now - 2 * HOUR,
            dedupe_key=f"rain-{rain_n}",
        )

    async def status(pid: PlantId) -> None:
        current = (await w.inventory.plant(pid)).status
        await w.health.set_status(
            w.admin,
            pid,
            rng.choice([s for s in PlantStatus if s is not current]),
            reason="arranged",
            source=StatusSource.admin,
        )

    async def clock(pid: PlantId) -> None:
        w.clock.set(w.clock.now() + timedelta(hours=rng.choice([1, 7, 20, 26])))

    async def profile(pid: PlantId) -> None:
        key = (await w.inventory.plant(pid)).species_key
        profile = await w.book.get(key) if key is not None else None
        if profile is not None:
            w.book.put(
                profile.model_copy(
                    update={"watering_sensitivity": rng.choice(list(WateringSensitivity))}
                )
            )

    async def sick(pid: PlantId) -> None:
        await w.health.record_diagnosis(
            SYSTEM,
            pid,
            diagnosis(nutrient=rng.random() < 0.5, rot=rng.random() < 0.5),
            analysis_id=None,
        )

    ops = [reading, reading, undo, watering, decide, decide, rain, status, clock, profile, sick]
    seen: set[DecisionAction] = set()
    carried = 0
    for _ in range(60):
        await rng.choice(ops)(rng.choice(plants))
        for pid in plants:
            advice = await same(w, pid)
            seen.add(advice.action)
            carried += advice.decision_id is not None and advice.decision_source is not None
            assert await w.engine.water_allowed(pid) is (advice.action is DecisionAction.water)
    assert len(seen) >= 3  # the run reached several kinds of advice
    assert carried > 0  # and decisions, carried ones included, shaped some of it


# -- what the fast path reads, and what it does not ----------------------------------------------


class CoreSpy:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.calls = 0
        real = vars(engine_module)["core_state"]

        async def spy(*args: Any, **kwargs: Any) -> Any:
            self.calls += 1
            return await real(*args, **kwargs)

        monkeypatch.setattr(engine_module, "core_state", spy)


async def test_the_state_is_not_read_when_todays_decision_answers(
    bare_world: EngineWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = bare_world
    pid = await past_calibration(w)
    await read_ago(w, pid, FD, ReadingLevel.dry, 3 * HOUR)
    await w.engine.evaluate_plant(pid)
    spy = CoreSpy(monkeypatch)
    advice = await w.engine.guarded_advice(pid)
    assert advice.decision_id is not None
    assert spy.calls == 0


async def test_a_carried_decision_is_matched_against_the_input_hash(
    bare_world: EngineWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = bare_world
    pid = await past_calibration(w)
    await read_ago(w, pid, FD, ReadingLevel.dry, 3 * HOUR)
    decision = await w.engine.evaluate_plant(pid)
    w.clock.set(w.clock.now() + DAY)  # review_on is a week away: carried while nothing changed
    spy = CoreSpy(monkeypatch)
    assert (await w.engine.guarded_advice(pid)).decision_id == decision.id
    assert spy.calls == 1
    await read_ago(
        w, pid, FD, ReadingLevel.wet, MIN
    )  # an input changed: the decision is not carried
    assert (await w.engine.guarded_advice(pid)).decision_id is None
    assert spy.calls == 2


# -- the reads a snapshot asks twice are asked once -----------------------------------------------


class CountingWeather:
    def __init__(self) -> None:
        self.heating = 0
        self.dark = 0

    async def heating_season(self) -> HeatingSeason:
        self.heating += 1
        return HeatingSeason(on=True, mean_temperature_c=9.0, until=engine_module_now())

    async def dark_months(self) -> tuple[int, ...]:
        self.dark += 1
        return (12, 1)


def engine_module_now() -> Any:
    from datetime import UTC, datetime

    return datetime(2026, 12, 1, tzinfo=UTC)


async def test_a_snapshot_asks_the_weather_once_and_the_next_snapshot_asks_again(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    weather = CountingWeather()
    w.container.provide(Weather, cast(Any, weather))
    pid = await past_calibration(w)
    weather.heating = weather.dark = 0
    await w.engine.guarded_advice(pid)
    assert (weather.heating, weather.dark) == (1, 1)
    await w.engine.evaluation_state(pid)  # state and estimate both want the heating season
    assert (weather.heating, weather.dark) == (2, 2)


class CountingAdvisor:
    def __init__(self) -> None:
        self.calls = 0

    async def technique_for(self, plant_id: PlantId, *, lang: Language = Language.en) -> str:
        self.calls += 1
        return f"technique {self.calls}"


async def test_the_deps_of_a_snapshot_answer_a_listed_read_once_per_snapshot(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    stub = CountingAdvisor()
    w.container.provide(CareAdvisor, cast(Any, stub))
    deps = SnapshotDeps(w.container)
    advisor = deps.opt(CareAdvisor)
    assert advisor is not None
    got: list[Any] = [
        await advisor.technique_for(PlantId(1)),
        await advisor.technique_for(PlantId(1)),
        await advisor.technique_for(PlantId(2)),
    ]
    assert got == ["technique 1", "technique 1", "technique 2"]
    fresh = SnapshotDeps(w.container).opt(CareAdvisor)
    assert fresh is not None
    again: Any = await fresh.technique_for(PlantId(1))
    assert again == "technique 3"
    assert deps.opt(SpeciesKnowledge) is w.container.get(SpeciesKnowledge)  # others pass through

"""QA round 9, batch P01b: a ready reading that is the newest fact replaces the estimate made before it."""

from __future__ import annotations

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    CheckKind,
    DecisionAction,
    EvidenceKind,
    ReadingLevel,
    TaskKind,
)
from tests.engine.conftest import EngineWorld
from tests.engine.support import HOUR, past_calibration, read_ago

FD = CheckKind.top_2cm


async def _without_open_items(w: EngineWorld, pid: object) -> None:
    await w.drain()
    for occ in await w.tasks.open_for_plant(pid):  # type: ignore[arg-type]
        await w.tasks.cancel(SYSTEM, occ.id, reason="premise")


async def test_a_ready_reading_makes_the_next_day_today_and_drops_the_older_estimate(
    bare_world: EngineWorld,
) -> None:
    w = bare_world
    pid = await past_calibration(w, last_hours_ago=48)
    before = await w.engine.guarded_advice(pid)
    assert before.next_on is not None and before.next_on > w.today  # the estimate is a later day
    assert [e.kind for e in before.estimates] == [EvidenceKind.estimate]

    await read_ago(w, pid, FD, ReadingLevel.dry, 2 * HOUR)
    advice = await w.engine.guarded_advice(pid)
    assert advice.action is DecisionAction.water
    assert advice.next_on == w.today
    assert advice.estimates == ()
    assert advice.evidence and advice.evidence[0].kind is EvidenceKind.reading


async def test_a_not_ready_newest_reading_keeps_the_estimate(bare_world: EngineWorld) -> None:
    w = bare_world
    pid = await past_calibration(w, last_hours_ago=48)
    await read_ago(w, pid, FD, ReadingLevel.still_moist, 2 * HOUR)
    advice = await w.engine.guarded_advice(pid)
    assert advice.action is DecisionAction.skip
    assert advice.next_on is not None and advice.next_on > w.today
    assert [e.kind for e in advice.estimates] == [EvidenceKind.estimate]


async def test_upcoming_agrees_with_the_advice_when_a_ready_reading_decides(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await past_calibration(w, last_hours_ago=48)
    await read_ago(w, pid, FD, ReadingLevel.dry, 2 * HOUR)
    await _without_open_items(w, pid)
    advice = await w.engine.guarded_advice(pid)
    assert advice.next_on == w.today
    upcoming = await w.engine.upcoming(w.today, 14)
    (mine,) = [p for p in upcoming.plants if p.plant_id == pid]
    assert mine.occurrence_id is None and mine.is_estimate
    assert (mine.next_on, mine.next_kind) == (w.today, TaskKind.water)


async def test_upcoming_keeps_the_estimate_when_no_reading_decides(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await past_calibration(w, last_hours_ago=48)
    await _without_open_items(w, pid)
    estimate = (await w.engine.estimate(pid)).ready_on
    assert estimate is not None and estimate > w.today
    upcoming = await w.engine.upcoming(w.today, 14)
    (mine,) = [p for p in upcoming.plants if p.plant_id == pid]
    assert mine.next_on == estimate

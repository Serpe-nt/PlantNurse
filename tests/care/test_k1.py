"""K1 (QA round 3): backdated repot, fake purge holds, room pattern causes, narrowed repot read (care-advisor.md 2.1, 2.3)."""

from __future__ import annotations

from datetime import datetime, time, timedelta

from plantnurse.clock import ManualClock
from plantnurse.domain.enums import CareKind, IssueKey, StandingRiskKind
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import CareInput
from tests.care.conftest import BERLIN, CareWorld
from tests.care.stubs import LightScript
from tests.care.test_health_h1a import kinds, sign, tall, two_in_room
from tests.fakes.plugin_core import START, build_world

K = StandingRiskKind


async def logged_repot(w: CareWorld, pid: PlantId, happened_at: datetime) -> None:
    await w.care.log_care(w.admin, pid, CareInput(kind=CareKind.repot, happened_at=happened_at))
    await w.drain()


# -- C4: a repot counts by the day it happened, not the day it was logged ------------------------


async def test_c4_a_repot_earlier_the_same_local_day_closes_outgrown_pot(world: CareWorld) -> None:
    w = world
    pid = await w.plant()
    await tall(w, pid, 50)
    assert K.outgrown_pot in await kinds(w, pid)
    w.advance(hours=1)
    midnight = datetime.combine(w.today, time.min, BERLIN)
    await logged_repot(w, pid, midnight)
    assert K.outgrown_pot not in await kinds(w, pid)


async def test_c4_a_repot_dated_the_day_before_does_not_close_it_nor_hold_it(
    world: CareWorld,
) -> None:
    w = world
    pid = await w.plant()
    await tall(w, pid, 50)
    w.advance(hours=1)
    await logged_repot(w, pid, datetime.combine(w.today, time.min, BERLIN) - timedelta(minutes=1))
    assert K.outgrown_pot in await kinds(w, pid)
    await logged_repot(w, pid, w.clock.now() - timedelta(days=365))
    assert K.outgrown_pot in await kinds(w, pid)


async def test_c4_a_backdated_repot_does_not_keep_the_closed_risk_held(world: CareWorld) -> None:
    w = world
    pid = await w.plant()
    await tall(w, pid, 50)
    w.advance(hours=1)
    await logged_repot(w, pid, w.clock.now())  # a real repot: closes and holds
    assert K.outgrown_pot not in await kinds(w, pid)
    await tall(w, pid, 52)
    assert K.outgrown_pot not in await kinds(w, pid)  # held while the trigger holds


# -- fake: a purge clears the dismissal holds, like the real on_purged -----------------------------


async def test_the_fake_advisor_clears_holds_when_a_plant_is_purged() -> None:
    world = build_world(ManualClock(START))
    arr, advisor = world.advisor_arrange, world.advisor
    admin = await world.admin()
    gone, kept = await arr.plant(), await arr.plant()
    await arr.diagnose(
        gone,
        issue_key=IssueKey.other,
        risks_noticed=(K.dries_too_fast,),
    )
    await arr.diagnose(
        kept,
        issue_key=IssueKey.other,
        risks_noticed=(K.dries_too_fast,),
    )
    await arr.settle()
    for pid in (gone, kept):
        risk = next(r for r in await advisor.standing_risks(pid) if r.kind is K.dries_too_fast)
        await advisor.dismiss_risk(admin, risk.risk_id, "not true")
    advisor.holds.update({(gone, K.chronically_wet), (kept, K.chronically_wet)})
    assert {p for p, _ in advisor.diagnosis_holds} == {gone, kept}
    await world.services.inventory.purge(admin, gone)
    await arr.settle()
    assert {p for p, _ in advisor.diagnosis_holds} == {kept}
    assert {p for p, _ in advisor.holds} == {kept}


# -- room patterns -------------------------------------------------------------------------------


async def test_cold_draught_is_the_cause_when_it_is_the_most_common_risk(world: CareWorld) -> None:
    w = world
    w.weather.heating = True
    w.weather.forecast_min = -2.0
    airing = await w.room(airing=True)
    a, b, c = [await w.plant(room_id=airing) for _ in range(3)]
    for pid in (a, b, c):
        await w.place(pid, airing, 1.75, 3.2)  # 0.8 m from the window wall
        await sign(w, pid)
    w.light.scripts[c] = LightScript(dli=0.4)
    for pid in (a, b, c):
        await w.advisor.evaluate_risks(pid)
    assert K.cold_draught in await kinds(w, a)
    [pattern] = await w.advisor.room_patterns()
    assert pattern.cause == "cold_draught"  # two cold_draught against one too_dark
    w.light.scripts[a] = LightScript(dli=0.4)
    await w.advisor.evaluate_risks(a)
    [pattern] = await w.advisor.room_patterns()
    assert pattern.cause == "cold_draught"  # 3 against 2 still
    w.weather.forecast_min = 5.0
    for pid in (a, b, c):
        await w.advisor.evaluate_risks(pid)
    [pattern] = await w.advisor.room_patterns()
    assert pattern.cause == "too_dark"


async def test_a_pattern_never_lists_an_archived_plant(world: CareWorld) -> None:
    w = world
    a, b, room = await two_in_room(w)
    c = await w.plant(room_id=room)
    for pid in (a, b, c):
        await sign(w, pid)
    await w.inventory.archive(w.admin, c)
    [pattern] = await w.advisor.room_patterns()
    assert pattern.plant_ids == (a, b)
    await w.inventory.archive(w.admin, b)
    assert await w.advisor.room_patterns() == ()  # one plant left: no pattern, never an empty list
    await w.inventory.archive(w.admin, a)
    assert await w.advisor.room_patterns() == ()


# -- Q26: technique_for narrows its read of the care entries ---------------------------------------


async def test_q26_technique_reads_no_care_entries_without_a_learning_risk(
    world: CareWorld,
) -> None:
    w = world
    pid = await w.plant()
    seen: list[dict[str, object]] = []
    real = w.advisor.d.care.entries

    async def spy(plant_id: PlantId, **kwargs: object):  # type: ignore[no-untyped-def]
        seen.append(kwargs)
        return await real(plant_id, **kwargs)  # type: ignore[arg-type]

    w.advisor.d.care.entries = spy  # type: ignore[method-assign]
    try:
        assert (await w.advisor.technique_for(pid)).amount_factor == 1.0
        assert seen == []
        risk = await w.advisor.store.open_risk(pid, K.chronically_wet, ())
        assert risk is not None
        t = await w.advisor.technique_for(pid)
        assert t.amount_factor == 0.85
        assert [s.get("since") for s in seen] == [risk.opened_at]  # only entries from the risk on
    finally:
        w.advisor.d.care.entries = real  # type: ignore[method-assign]

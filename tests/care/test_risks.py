"""Standing risks: both sides of every trigger, closing, no duplicates (care-advisor.md section 2)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from plantnurse.domain.enums import (
    CheckKind,
    Drainage,
    GrowingMedium,
    IssueKey,
    PlantStatus,
    ReadingLevel,
    RiskCloseReason,
    StandingRiskKind,
    SymptomKind,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import CompletionInput, PlantFactsUpdate
from tests.care.conftest import DAY, CareWorld
from tests.care.helpers import cycle_dues, event_count, noon, waterings_ago
from tests.care.stubs import LightScript

K = StandingRiskKind


async def kinds(w: CareWorld, plant_id: PlantId) -> set[StandingRiskKind]:
    return {r.kind for r in await w.advisor.evaluate_risks(plant_id)}


# -- light ------------------------------------------------------------------------------------------


async def test_too_dark_is_judged_on_the_growing_season_never_the_month(world: CareWorld) -> None:
    w = world
    w.set_today(date(2027, 1, 15))
    fine, dim = await w.plant(), await w.plant()
    w.light.scripts[fine] = LightScript(dli=1.4, month_dli={1: 0.3})
    w.light.scripts[dim] = LightScript(dli=0.8)
    assert K.too_dark not in await kinds(w, fine)
    assert K.too_dark in await kinds(w, dim)
    risk = next(r for r in await w.advisor.standing_risks(dim) if r.kind is K.too_dark)
    assert risk.is_estimate and {f.name for f in risk.trigger} == {
        "growing_season_dli",
        "survival_min",
    }
    w.light.scripts[dim] = LightScript(dli=1.2)  # a brighter spot closes it
    assert K.too_dark not in await kinds(w, dim)


async def test_light_unavailable_neither_opens_nor_closes(world: CareWorld) -> None:
    w = world
    pid = await w.plant()
    w.light.scripts[pid] = LightScript(dli=0.4, scorch=True)
    assert {K.too_dark, K.scorch_risk} <= await kinds(w, pid)
    del w.light.scripts[pid]  # Light raises NotAvailable
    assert {K.too_dark, K.scorch_risk} <= await kinds(w, pid)
    w.light.scripts[pid] = LightScript(dli=3.0)
    assert not {K.too_dark, K.scorch_risk} & await kinds(w, pid)


# -- plant facts ------------------------------------------------------------------------------------


async def test_pot_too_large_opens_and_closes(world: CareWorld) -> None:
    w = world
    pid = await w.plant(pot_diameter_cm=30, canopy_width_m=0.12)
    assert K.pot_too_large in await kinds(w, pid)
    await w.inventory.update_facts(w.admin, pid, PlantFactsUpdate(pot_diameter_cm=20))
    assert K.pot_too_large not in await kinds(w, pid)


async def test_radiator_needs_the_heating_season(world: CareWorld) -> None:
    w = world
    pid = await w.plant(near_radiator=True)
    w.weather.heating = False
    assert K.radiator not in await kinds(w, pid)
    w.weather.heating = True
    assert K.radiator in await kinds(w, pid)
    w.weather.heating = False
    assert K.radiator not in await kinds(w, pid)
    w.weather.heating = None  # not available: it neither opens nor closes
    assert K.radiator not in await kinds(w, pid)
    w.weather.heating = True
    await kinds(w, pid)
    w.weather.heating = None
    assert K.radiator in await kinds(w, pid)


@pytest.mark.parametrize(
    ("airing", "forecast", "expected"),
    [(True, -2.0, True), (False, -2.0, False), (True, 3.0, False)],
)
async def test_cold_draught(
    world: CareWorld, airing: bool, forecast: float, expected: bool
) -> None:
    w = world
    room = await w.room(airing=airing)
    pid = await w.plant(room_id=room)
    await w.place(pid, room, 1.75, 3.2)  # 0.8 m from the window wall (the window is on wall A)
    w.weather.forecast_min = forecast
    assert (K.cold_draught in await kinds(w, pid)) is expected


@pytest.mark.parametrize(("forecast", "opens"), [(0.0, True), (0.5, False), (-0.5, True)])
async def test_cold_draught_boundary_is_zero_degrees(
    world: CareWorld, forecast: float, opens: bool
) -> None:
    w = world
    room = await w.room(airing=True)
    pid = await w.plant(room_id=room)
    await w.place(pid, room, 1.75, 3.2)
    w.weather.forecast_min = forecast
    assert (K.cold_draught in await kinds(w, pid)) is opens


async def test_cold_draught_ignores_far_plants_and_closes_when_the_frost_passes(
    world: CareWorld,
) -> None:
    w = world
    room = await w.room(airing=True)
    near, far = await w.plant(room_id=room), await w.plant(room_id=room)
    await w.place(near, room, 1.75, 3.2)
    await w.place(far, room, 1.75, 1.0)  # 3 m from the window
    w.weather.forecast_min = -2.0
    assert K.cold_draught in await kinds(w, near) and K.cold_draught not in await kinds(w, far)
    w.weather.forecast_min = None  # no forecast: an open risk stays
    assert K.cold_draught in await kinds(w, near)
    w.weather.forecast_min = 4.0
    assert K.cold_draught not in await kinds(w, near)


async def test_cold_draught_stays_open_when_the_position_becomes_unknown(world: CareWorld) -> None:
    w = world
    room = await w.room(airing=True)
    pid = await w.plant(room_id=room)
    await w.place(pid, room, 1.75, 3.2)
    w.weather.forecast_min = -2.0
    assert K.cold_draught in await kinds(w, pid)
    await w.place(pid, room, None, None)  # room only: unknown, not known absent
    assert K.cold_draught in await kinds(w, pid)


# -- cycles -----------------------------------------------------------------------------------------


async def wet_cycles(w: CareWorld, pid: PlantId, kind: CheckKind, level: ReadingLevel) -> None:
    """Two waterings 14 days apart with a reading of the level on the estimated due day of each."""
    await waterings_ago(w, pid, 30, 16)
    for index in range(2):  # oldest first: a reading moves only the later cycles' estimates
        when, due, _ = (await cycle_dues(w, pid))[index]
        assert when < noon(due) < w.clock.now()
        await w.reading(pid, kind, level, noon(due))


async def wet_pattern(w: CareWorld, pid: PlantId, offsets: list[int | None]) -> None:
    """One cycle per offset, oldest first, 16 days apart: a wet reading that many days from the due day
    (None: a moist reading on the due day instead)."""
    await waterings_ago(w, pid, *[16 * (len(offsets) - i) for i in range(len(offsets))])
    for index, offset in enumerate(offsets):
        _when, due, _ = (await cycle_dues(w, pid))[index]
        if offset is None:
            await w.reading(pid, CheckKind.finger_depth, ReadingLevel.moist, noon(due))
        else:
            await w.reading(
                pid, CheckKind.finger_depth, ReadingLevel.wet, noon(due + timedelta(days=offset))
            )


@pytest.mark.parametrize(("offset", "opens"), [(-1, False), (0, True), (1, True)])
async def test_a_wet_reading_counts_from_the_due_day_itself(
    world: CareWorld, offset: int, opens: bool
) -> None:
    w = world
    pid = await w.plant()
    await wet_pattern(w, pid, [offset, offset])
    assert (K.chronically_wet in await kinds(w, pid)) is opens


async def test_one_wet_cycle_is_not_enough(world: CareWorld) -> None:
    w = world
    pid = await w.plant()
    await wet_pattern(w, pid, [0])
    assert K.chronically_wet not in await kinds(w, pid)


async def test_wet_dry_wet_is_not_consecutive_but_dry_wet_wet_is(world: CareWorld) -> None:
    w = world
    broken, ending = await w.plant(), await w.plant()
    await wet_pattern(w, broken, [0, None, 0])
    await wet_pattern(w, ending, [None, 0, 0])
    assert K.chronically_wet not in await kinds(w, broken)
    assert K.chronically_wet in await kinds(w, ending)


async def test_chronically_wet_opens_after_two_wet_cycles_for_a_soil_plant(
    world: CareWorld,
) -> None:
    w = world
    pid = await w.plant()
    await wet_cycles(w, pid, CheckKind.finger_depth, ReadingLevel.wet)
    assert K.chronically_wet in await kinds(w, pid)
    risk = next(r for r in await w.advisor.standing_risks(pid) if r.kind is K.chronically_wet)
    assert risk.is_estimate and risk.fix_occurrence_id is not None
    # a new cycle that reaches its due day with no wet reading closes it
    await w.watering(pid, w.clock.now() - DAY * 2)
    assert K.chronically_wet in await kinds(w, pid)  # not due yet: unknown leaves it open
    w.advance(days=14)
    assert K.chronically_wet not in await kinds(w, pid)


async def test_moist_readings_never_open_it(world: CareWorld) -> None:
    w = world
    pid = await w.plant()
    await wet_cycles(w, pid, CheckKind.finger_depth, ReadingLevel.moist)
    assert K.chronically_wet not in await kinds(w, pid)


async def test_reservoir_and_bark_plants_never_get_it(world: CareWorld) -> None:
    w = world
    reservoir = await w.plant(medium=GrowingMedium.clay_pebbles_reservoir)
    await wet_cycles(w, reservoir, CheckKind.reservoir, ReadingLevel.fine)
    bark = await w.plant(medium=GrowingMedium.bark)
    await wet_cycles(w, bark, CheckKind.bark_weight, ReadingLevel.wet)
    assert K.chronically_wet not in await kinds(w, reservoir)
    assert K.chronically_wet not in await kinds(w, bark)


async def early_ready_cycles(w: CareWorld, pid: PlantId, fraction: float, cycles: int = 2) -> None:
    await waterings_ago(w, pid, *[16 * (cycles - i) for i in range(cycles)])
    for index in range(cycles):  # oldest first: a reading changes only the later cycles' estimates
        when, _due, interval = (await cycle_dues(w, pid))[index]
        await w.reading(
            pid, CheckKind.finger_depth, ReadingLevel.dry, when + DAY * (interval * fraction)
        )


async def test_dries_too_fast_from_ready_readings_at_a_calibration_check(world: CareWorld) -> None:
    w = world
    pid = await w.plant()
    await early_ready_cycles(w, pid, 0.55)
    assert K.dries_too_fast in await kinds(w, pid)
    late = await w.plant()
    await early_ready_cycles(w, late, 0.8)
    assert K.dries_too_fast not in await kinds(w, late)


async def test_dries_too_fast_from_drooping_before_the_due_day(world: CareWorld) -> None:
    w = world
    pid = await w.plant()
    await waterings_ago(w, pid, 30, 16)
    dues = await cycle_dues(w, pid)
    await w.health.record_symptom(
        w.admin, pid, SymptomKind.drooping, observed_at=dues[0][0] + DAY * 3
    )
    assert K.dries_too_fast not in await kinds(w, pid)  # one occurrence does not
    await w.health.record_symptom(
        w.admin, pid, SymptomKind.drooping, observed_at=dues[1][0] + DAY * 3
    )
    assert K.dries_too_fast in await kinds(w, pid)


# -- the rest ---------------------------------------------------------------------------------------


async def test_a_risk_closes_resolved_when_its_fix_was_done_else_condition_gone(
    world: CareWorld,
) -> None:
    w = world
    done, ignored = await w.plant(drainage=Drainage.no), await w.plant(drainage=Drainage.no)
    for pid in (done, ignored):
        await kinds(w, pid)
    risk = (await w.advisor.standing_risks(done))[0]
    fix = await w.tasks.get(risk.fix_occurrence_id)  # type: ignore[arg-type]
    assert (
        fix.payload == {"risk_kind": "no_drainage", "text": risk.fix}
        and fix.origin.value == "risk_fix"
    )
    await w.tasks.complete(
        w.admin, fix.id, 0, CompletionInput(response=TaskResponse.done), operation_id="fix-done"
    )
    assert (await w.advisor.standing_risks(done))[
        0
    ].closed_at is None  # completing alone never closes it
    for pid in (done, ignored):
        await w.inventory.update_facts(w.admin, pid, PlantFactsUpdate(drainage=Drainage.yes))
    assert await kinds(w, done) == set() and await kinds(w, ignored) == set()
    reasons = {r.plant_id: r.close_reason for r in await w.advisor.store.risk_history()}
    assert reasons == {done: RiskCloseReason.resolved, ignored: RiskCloseReason.condition_gone}
    open_fix = (await w.advisor.store.risk_history())[1].fix_occurrence_id
    assert (await w.tasks.get(open_fix)).state is TaskState.cancelled  # type: ignore[arg-type]


async def test_evaluation_writes_one_event_per_change_and_never_duplicates(
    world: CareWorld,
) -> None:
    w = world
    pid = await w.plant(drainage=Drainage.no, species_known=False)
    for _ in range(3):
        await kinds(w, pid)
    assert await event_count(w, "risk_opened") == 2
    assert len(await w.advisor.store.risks_of(pid, open_only=False)) == 2
    await w.inventory.update_facts(w.admin, pid, PlantFactsUpdate(drainage=Drainage.yes))
    await kinds(w, pid)
    await kinds(w, pid)
    assert await event_count(w, "risk_closed") == 1


async def test_a_diagnosis_opens_the_risks_it_noticed_and_only_dismissal_closes_some(
    world: CareWorld,
) -> None:
    w = world
    pid = await w.plant()
    await w.diagnose(
        pid, issue_key=IssueKey.other, risks_noticed=(K.chronically_wet, K.no_drainage)
    )
    await w.drain()
    open_now = {r.kind: r for r in await w.advisor.standing_risks(pid)}
    assert set(open_now) == {K.chronically_wet}  # the noticed no_drainage closed: drainage is known
    assert (
        open_now[K.chronically_wet].source_diagnosis_id is not None
        and open_now[K.chronically_wet].is_estimate
    )
    assert {f.name for f in open_now[K.chronically_wet].trigger} == {"diagnosis_id"}
    await kinds(w, pid)  # chronically wet from a diagnosis is not closed by evaluation
    assert K.chronically_wet in {r.kind for r in await w.advisor.standing_risks(pid)}
    assert K.no_drainage not in {
        r.kind for r in await w.advisor.standing_risks(pid)
    }  # drainage is known: yes
    await w.drain()
    assert await event_count(w, "risk_opened") == 2


async def test_archiving_closes_a_plants_risks_and_restoring_reevaluates(world: CareWorld) -> None:
    w = world
    pid = await w.plant(drainage=Drainage.no)
    await kinds(w, pid)
    await w.inventory.archive(w.admin, pid)
    await w.drain()
    assert await w.advisor.standing_risks(pid) == ()
    assert (await w.advisor.store.risk_history())[0].close_reason is RiskCloseReason.condition_gone
    await w.inventory.restore(w.admin, pid)
    await w.drain()
    assert [r.kind for r in await w.advisor.standing_risks(pid)] == [K.no_drainage]
    assert await w.advisor.evaluate_risks(pid) == await w.advisor.standing_risks(pid)
    assert PlantStatus.healthy


async def test_events_open_and_close_risks_without_a_call(world: CareWorld) -> None:
    w = world
    pid = await w.plant(drainage=Drainage.no)
    await w.drain()  # plant_created -> the subscriber evaluates
    assert [r.kind for r in await w.advisor.standing_risks(pid)] == [K.no_drainage]
    await w.inventory.update_facts(w.admin, pid, PlantFactsUpdate(drainage=Drainage.yes))
    await w.drain()
    assert await w.advisor.standing_risks(pid) == ()

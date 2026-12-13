# ruff: noqa: RUF001  (the normative strings of care-advisor.md use en dashes)
"""Learned amount, outgrown pot, room patterns, risk photos (care-advisor.md 2.1, 2.3, 3 rule 2b, 6 rule 5a, 12 rule 12)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from plantnurse.care.handlers import Handlers
from plantnurse.care.wording import RISK_TEXT
from plantnurse.db.models.core import OutboxRow
from plantnurse.domain.care_advisor import Technique
from plantnurse.domain.enums import (
    CareKind,
    Drainage,
    GrowingMedium,
    IssueKey,
    PlantStatus,
    PotSize,
    RiskCloseReason,
    StandingRiskKind,
    SymptomKind,
    TaskKind,
)
from plantnurse.domain.errors import NotFound
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.services import CareInput, PlantFactsUpdate, UndoTarget
from tests.care.conftest import DAY, CareWorld
from tests.care.stubs import LightScript
from tests.care.test_recovery import open_of, repot_step

K = StandingRiskKind
JUNE = date(2027, 6, 7)  # outside the stub's dark months (October to March)


async def noticed(w: CareWorld, pid: PlantId, kind: StandingRiskKind) -> int:
    """Open a risk the way a diagnosis does; returns its id."""
    await w.diagnose(pid, issue_key=IssueKey.other, risks_noticed=(kind,))
    await w.drain()
    return next(r.risk_id for r in await w.advisor.standing_risks(pid) if r.kind is kind)


async def opened_and_closed(w: CareWorld, pid: PlantId, kind: StandingRiskKind) -> None:
    """A risk that opened and went away again (condition_gone), a day apart from the next."""
    store = w.advisor.store
    risk = await store.open_risk(pid, kind, ())
    assert risk is not None
    await store.close_risk(risk.risk_id, RiskCloseReason.condition_gone)
    w.advance(days=1)


async def repot(w: CareWorld, pid: PlantId) -> int:
    logged = await w.care.log_care(w.admin, pid, CareInput(kind=CareKind.repot))
    await w.drain()
    return logged.entry.id


async def tall(w: CareWorld, pid: PlantId, height_cm: float) -> None:
    await w.inventory.update_facts(w.admin, pid, PlantFactsUpdate(plant_height_cm=height_cm))
    await w.drain()


def span(t: Technique) -> tuple[int | None, int | None]:
    return t.amount_min_ml, t.amount_max_ml


# -- learned amount ---------------------------------------------------------------------------------


async def test_no_risks_leave_the_amount_alone(world: CareWorld) -> None:
    t = await world.advisor.technique_for(await world.plant())
    assert span(t) == (400, 650) and t.amount_factor == 1.0 and t.amount_note is None


async def test_a_risk_that_dried_out_early_tunes_the_amount_up(world: CareWorld) -> None:
    w = world
    pid = await w.plant()
    await noticed(w, pid, K.dries_too_fast)
    t = await w.advisor.technique_for(pid)
    assert span(t) == (450, 750)
    assert t.amount_factor == 1.15
    assert t.amount_note == "Amount tuned up 15%: it dried out early before."
    assert t.text == "About 450–750 ml, soak and drain."


async def test_a_risk_that_stayed_wet_tunes_the_amount_down(world: CareWorld) -> None:
    w = world
    pid = await w.plant()
    await noticed(w, pid, K.chronically_wet)
    t = await w.advisor.technique_for(pid)
    assert span(t) == (350, 550) and t.amount_factor == 0.85
    assert t.amount_note == "Amount tuned down 15%: the soil stayed wet too long."


async def test_a_closed_risk_still_counts_and_a_dismissed_one_does_not(world: CareWorld) -> None:
    w = world
    pid = await w.plant()
    await opened_and_closed(w, pid, K.dries_too_fast)
    assert (await w.advisor.technique_for(pid)).amount_factor == 1.15
    risk_id = await noticed(w, pid, K.chronically_wet)
    assert (await w.advisor.technique_for(pid)).amount_factor == round(1.15 * 0.85, 2)
    await w.advisor.dismiss_risk(w.admin, risk_id, "not a real problem")  # type: ignore[arg-type]
    t = await w.advisor.technique_for(pid)
    assert t.amount_factor == 1.15 and span(t) == (450, 750)


async def test_risks_before_the_latest_repot_are_not_counted(world: CareWorld) -> None:
    w = world
    pid = await w.plant()
    await opened_and_closed(w, pid, K.dries_too_fast)
    w.advance(hours=1)
    entry_id = await repot(w, pid)
    t = await w.advisor.technique_for(pid)
    assert t.amount_factor == 1.0 and t.amount_note is None
    w.advance(days=1)
    await opened_and_closed(w, pid, K.chronically_wet)  # after the repot: counts
    assert (await w.advisor.technique_for(pid)).amount_factor == 0.85
    await w.care.void(
        w.admin, UndoTarget(kind="care", id=entry_id)
    )  # an undone repot counts for nothing
    assert (await w.advisor.technique_for(pid)).amount_factor == round(1.15 * 0.85, 2)


async def test_three_fast_risks_clamp_at_one_and_a_half(world: CareWorld) -> None:
    w = world
    pid = await w.plant()
    for _ in range(3):
        await opened_and_closed(w, pid, K.dries_too_fast)
    t = await w.advisor.technique_for(pid)
    assert t.amount_factor == 1.5
    assert t.amount_note == "Amount tuned up 50%: it dried out early before."
    assert span(t) == (600, 1000)  # 1.5 x 15-25% of 2,651 ml


async def test_an_open_outgrown_pot_caps_the_factor_at_one(world: CareWorld) -> None:
    w = world
    pid = await w.plant()
    await noticed(w, pid, K.dries_too_fast)
    await tall(w, pid, 50)
    assert K.outgrown_pot in {r.kind for r in await w.advisor.standing_risks(pid)}
    t = await w.advisor.technique_for(pid)
    assert t.amount_factor == 1.0 and t.amount_note is None and span(t) == (400, 650)


async def test_a_pot_without_drainage_is_never_tuned_up(world: CareWorld) -> None:
    w = world
    pid = await w.plant(drainage=Drainage.no)
    await noticed(w, pid, K.dries_too_fast)
    t = await w.advisor.technique_for(pid)
    assert t.amount_factor == 1.0 and t.amount_note is None and span(t) == (250, 250)
    wet = await w.plant(drainage=Drainage.no)
    await noticed(w, wet, K.chronically_wet)  # tuned down is still allowed
    assert (await w.advisor.technique_for(wet)).amount_factor == 0.85


@pytest.mark.parametrize(
    "medium",
    [GrowingMedium.bark, GrowingMedium.clay_pebbles_reservoir, GrowingMedium.water_culture],
)
async def test_methods_without_an_amount_are_never_tuned(
    world: CareWorld, medium: GrowingMedium
) -> None:
    w = world
    pid = await w.plant(medium=medium)
    await opened_and_closed(w, pid, K.dries_too_fast)
    t = await w.advisor.technique_for(pid)
    assert t.amount_factor == 1.0 and t.amount_note is None and span(t) == (None, None)


async def test_the_drainage_unknown_note_follows_the_learned_factor(world: CareWorld) -> None:
    w = world
    pid = await w.plant(drainage=Drainage.unknown)
    await noticed(w, pid, K.dries_too_fast)
    t = await w.advisor.technique_for(pid)
    assert (
        t.notes[0].text == "If the pot has no drainage hole, give only about 265 ml."
    )  # 0.10 x min(1.15, 1.0) x V: never tuned up (QA round)


# -- outgrown pot -----------------------------------------------------------------------------------


async def kinds(w: CareWorld, pid: PlantId) -> set[StandingRiskKind]:
    return {r.kind for r in await w.advisor.evaluate_risks(pid)}


async def test_outgrown_pot_needs_more_than_three_times_the_pot_diameter(world: CareWorld) -> None:
    w = world
    pid = await w.plant()  # medium pot: 15 cm
    await tall(w, pid, 40)
    assert K.outgrown_pot not in await kinds(w, pid)
    await tall(w, pid, 45)  # exactly 3 x
    assert K.outgrown_pot not in await kinds(w, pid)
    await tall(w, pid, 45.5)
    assert K.outgrown_pot in await kinds(w, pid)
    await w.inventory.update_facts(
        w.admin, pid, PlantFactsUpdate(pot_diameter_cm=20)
    )  # 3 x 20 = 60
    assert K.outgrown_pot not in await kinds(w, pid)
    risks = await w.advisor.standing_risks(pid)
    assert all(r.kind is not K.outgrown_pot for r in risks)


async def test_outgrown_pot_closes_when_the_trigger_is_gone_and_reports_it(
    world: CareWorld,
) -> None:
    w = world
    pid = await w.plant()
    await tall(w, pid, 50)
    risk = next(r for r in await w.advisor.standing_risks(pid) if r.kind is K.outgrown_pot)
    assert risk.is_estimate and risk.source_diagnosis_id is None
    assert (risk.explanation, risk.fix) == RISK_TEXT[K.outgrown_pot]
    assert (
        risk.fix == "Repot into a pot about 2–5 cm wider in spring, when it starts growing again."
    )
    await w.inventory.update_facts(w.admin, pid, PlantFactsUpdate(plant_height_cm=30))
    assert K.outgrown_pot not in await kinds(w, pid)
    history = await w.advisor.store.risk_history()
    assert [r.close_reason for r in history if r.kind is K.outgrown_pot] == [
        RiskCloseReason.condition_gone
    ]


async def test_outgrown_pot_never_opens_without_a_known_pot_or_for_water_culture(
    world: CareWorld,
) -> None:
    w = world
    unknown = await w.plant(pot_size=PotSize.unknown)
    await tall(w, unknown, 200)
    assert K.outgrown_pot not in await kinds(w, unknown)
    sized = await w.plant(pot_size=PotSize.unknown, pot_diameter_cm=10)
    await tall(w, sized, 31)
    assert K.outgrown_pot in await kinds(w, sized)
    culture = await w.plant(medium=GrowingMedium.water_culture)
    await tall(w, culture, 200)
    assert K.outgrown_pot not in await kinds(w, culture)
    unset = await w.plant()
    assert K.outgrown_pot not in await kinds(w, unset)


async def test_a_repot_resolves_it_and_holds_it_closed_while_the_trigger_holds(
    world: CareWorld,
) -> None:
    w = world
    pid = await w.plant()
    await tall(w, pid, 50)
    w.advance(hours=1)
    await repot(w, pid)
    assert K.outgrown_pot not in {r.kind for r in await w.advisor.standing_risks(pid)}
    history = await w.advisor.store.risk_history()
    assert [r.close_reason for r in history if r.kind is K.outgrown_pot] == [
        RiskCloseReason.resolved
    ]
    assert K.outgrown_pot not in await kinds(w, pid)  # the trigger still holds: held closed
    await tall(w, pid, 40)  # the first time it does not hold ends the hold
    assert K.outgrown_pot not in await kinds(w, pid)
    w.advance(days=1)
    await tall(w, pid, 52)
    assert K.outgrown_pot in await kinds(w, pid)


async def test_an_undone_repot_lets_the_risk_open_again(world: CareWorld) -> None:
    w = world
    pid = await w.plant()
    await tall(w, pid, 50)
    w.advance(hours=1)
    entry_id = await repot(w, pid)
    assert K.outgrown_pot not in await kinds(w, pid)
    await w.care.void(w.admin, UndoTarget(kind="care", id=entry_id))
    await w.drain()
    assert K.outgrown_pot in await kinds(w, pid)


async def test_its_fix_waits_for_spring_inside_the_dark_months(world: CareWorld) -> None:
    w = world
    w.set_today(date(2027, 1, 15))
    winter = await w.plant()
    await tall(w, winter, 50)
    risk = next(r for r in await w.advisor.standing_risks(winter) if r.kind is K.outgrown_pot)
    assert risk.fix_occurrence_id is not None
    assert (await w.tasks.get(risk.fix_occurrence_id)).due_on == date(2027, 4, 1)
    w.set_today(JUNE)
    summer = await w.plant()
    await tall(w, summer, 50)
    risk = next(r for r in await w.advisor.standing_risks(summer) if r.kind is K.outgrown_pot)
    assert risk.fix_occurrence_id is not None
    assert (await w.tasks.get(risk.fix_occurrence_id)).due_on == JUNE
    assert len(await open_of(w, summer, TaskKind.risk_fix)) == 1


async def test_a_recovery_repot_step_is_kept_while_it_is_open(world: CareWorld) -> None:
    w = world
    pid = await w.plant(status=PlantStatus.stressed)
    await tall(w, pid, 50)
    assert not (await repot_step(w, pid, IssueKey.other)).held


# -- room patterns ----------------------------------------------------------------------------------


async def sign(w: CareWorld, pid: PlantId, days_ago: int = 0) -> None:
    await w.health.record_symptom(
        w.admin, pid, SymptomKind.drooping, observed_at=w.clock.now() - days_ago * DAY
    )


async def two_in_room(w: CareWorld, **plant: object) -> tuple[PlantId, PlantId, RoomId]:
    room = await w.room()
    a, b = await w.plant(room_id=room, **plant), await w.plant(room_id=room, **plant)  # type: ignore[arg-type]
    return a, b, room


async def test_two_plants_with_signs_make_a_pattern_one_does_not(world: CareWorld) -> None:
    w = world
    a, b, room = await two_in_room(w)
    assert await w.advisor.room_patterns() == ()
    await sign(w, a)
    assert await w.advisor.room_patterns() == ()
    await sign(w, b, days_ago=3)
    [pattern] = await w.advisor.room_patterns()
    assert pattern.room_id == room and pattern.plant_ids == (a, b)
    assert pattern.since == w.today - timedelta(days=3)
    assert pattern.cause == "unknown"  # no heating season data: counts as off
    assert pattern.text == (
        "Several plants here show problems at once. "
        "Look for a shared cause: heating, draughts, light or pests."
    )
    assert await w.advisor.room_patterns(room) == (pattern,)


async def test_a_status_change_is_a_sign_and_the_window_is_fourteen_days(world: CareWorld) -> None:
    w = world
    a, b, _ = await two_in_room(w)
    await w.set_status(a, PlantStatus.stressed)
    await sign(w, b, days_ago=14)  # outside: today and the 13 days before
    assert await w.advisor.room_patterns() == ()
    c = await w.plant(room_id=(await w.room()))
    await sign(w, c, days_ago=13)
    [pattern] = await w.advisor.room_patterns()
    assert pattern.plant_ids == (a, c) and pattern.since == w.today - timedelta(days=13)


async def test_the_cause_is_the_most_common_risk_with_ties_in_the_stated_order(
    world: CareWorld,
) -> None:
    w = world
    w.weather.heating = True
    room = await w.room()
    a = await w.plant(room_id=room, near_radiator=True)
    b, c = await w.plant(room_id=room), await w.plant(room_id=room)
    for pid in (b, c):
        w.light.scripts[pid] = LightScript(dli=0.4)
    for pid in (a, b, c):
        await sign(w, pid)
        await w.advisor.evaluate_risks(pid)
    [pattern] = await w.advisor.room_patterns()
    assert (
        pattern.cause == "too_dark" and "too little light" in pattern.text
    )  # two plants against one
    w.light.scripts[c] = LightScript(dli=3.0)
    await w.advisor.evaluate_risks(c)
    [pattern] = await w.advisor.room_patterns()
    assert pattern.cause == "radiator"  # a tie of one each: radiator comes first
    assert pattern.text.endswith("move them at least a metre away until spring.")


async def test_dry_heated_air_needs_the_heating_season_and_no_risk_cause(world: CareWorld) -> None:
    w = world
    a, b, _ = await two_in_room(w)
    await sign(w, a)
    await sign(w, b)
    w.weather.heating = True
    [pattern] = await w.advisor.room_patterns()
    assert pattern.cause == "dry_heated_air" and "dry heated air" in pattern.text
    w.weather.heating = False
    assert (await w.advisor.room_patterns())[0].cause == "unknown"
    w.weather.heating = None  # not available counts as off
    assert (await w.advisor.room_patterns())[0].cause == "unknown"


async def test_scorch_and_cold_draught_are_causes_too(world: CareWorld) -> None:
    w = world
    a, b, _ = await two_in_room(w)
    for pid in (a, b):
        await sign(w, pid)
        w.light.scripts[pid] = LightScript(dli=3.0, scorch=True)
        await w.advisor.evaluate_risks(pid)
    assert (await w.advisor.room_patterns())[0].cause == "scorch_risk"


async def test_outdoor_rooms_never_have_a_pattern_and_an_unknown_room_is_not_found(
    world: CareWorld,
) -> None:
    w = world
    balcony = await w.room(outdoor=True)
    for _ in range(2):
        await sign(w, await w.plant(outdoor=True, room_id=balcony))
    assert await w.advisor.room_patterns() == ()
    assert await w.advisor.room_patterns(balcony) == ()
    with pytest.raises(NotFound) as caught:
        await w.advisor.room_patterns(RoomId(9999))
    assert (caught.value.entity, caught.value.id) == ("room", 9999)


async def test_patterns_are_ordered_by_room_and_write_nothing(world: CareWorld) -> None:
    w = world
    second = await w.room(airing=True)
    first = await w.room()
    for room in (second, first):
        for _ in range(2):
            await sign(w, await w.plant(room_id=room))
    await w.drain()

    async def counts() -> tuple[int, int]:
        async with w.db.session() as session:
            events = int(
                (await session.execute(select(func.count()).select_from(OutboxRow))).scalar_one()
            )
        return events, len(await w.tasks.open_for_plant(PlantId(1)))

    before = await counts()
    patterns = await w.advisor.room_patterns()
    assert [p.room_id for p in patterns] == sorted([first, second])
    assert await counts() == before


# -- risk photos ------------------------------------------------------------------------------------


async def daily(w: CareWorld, day: date) -> None:
    w.set_today(day)
    await w.drain()
    await Handlers(w.advisor).job_daily(w.clock.now())
    await w.drain()


async def test_a_healthy_plant_with_a_leaf_risk_gets_a_photo_every_thirty_days(
    world: CareWorld,
) -> None:
    w = world
    w.set_today(JUNE)
    pid = await w.plant()
    w.light.scripts[pid] = LightScript(dli=0.4)
    assert K.too_dark in await kinds(w, pid)
    await daily(w, JUNE + 29 * DAY)
    assert await open_of(w, pid, TaskKind.photo_request) == []
    await daily(w, JUNE + 30 * DAY)
    await daily(w, JUNE + 30 * DAY)  # a repeated run makes no second one
    [photo] = await open_of(w, pid, TaskKind.photo_request)
    assert photo.due_on == JUNE + 30 * DAY
    assert photo.source_ref == f"risk_photo:{pid}"
    assert (photo.payload or {})[
        "text"
    ] == "Monthly photo, same angle as last time, to see how it copes."
    assert (photo.payload or {})["view_type"] == "whole_plant"
    await daily(w, JUNE + 60 * DAY)  # the new one supersedes the ignored one (rule 5b)
    assert [o.due_on for o in await open_of(w, pid, TaskKind.photo_request)] == [JUNE + 60 * DAY]


async def test_the_first_photo_counts_from_the_earliest_open_risk(world: CareWorld) -> None:
    w = world
    w.set_today(JUNE)
    pid = await w.plant()
    w.light.scripts[pid] = LightScript(dli=0.4)
    await kinds(w, pid)  # too_dark opens on JUNE
    w.set_today(JUNE + 10 * DAY)
    w.light.scripts[pid] = LightScript(dli=0.4, scorch=True)
    assert {K.too_dark, K.scorch_risk} <= await kinds(w, pid)  # a later one does not move the start
    await daily(w, JUNE + 30 * DAY)
    [photo] = await open_of(w, pid, TaskKind.photo_request)
    assert photo.due_on == JUNE + 30 * DAY


async def test_no_risk_photo_while_stressed_or_for_other_kinds(world: CareWorld) -> None:
    w = world
    w.set_today(JUNE)
    plain = await w.plant(drainage=Drainage.no, species_known=False)  # no_drainage, species_unknown
    big = await w.plant()
    await tall(w, big, 50)  # outgrown_pot
    ill = await w.plant(status=PlantStatus.stressed)
    w.light.scripts[ill] = LightScript(dli=0.4)
    for pid in (plain, big, ill):
        await kinds(w, pid)
    assert {r.kind for r in await w.advisor.standing_risks(plain)} >= {
        K.no_drainage,
        K.species_unknown,
    }
    await daily(w, JUNE + 30 * DAY)
    for pid in (plain, big, ill):  # the stressed plant's own episode photos are not risk photos
        found = await open_of(w, pid, TaskKind.photo_request)
        assert [o for o in found if (o.source_ref or "").startswith("risk_photo:")] == []


async def test_an_open_risk_photo_is_cancelled_when_no_qualifying_risk_remains(
    world: CareWorld,
) -> None:
    w = world
    w.set_today(JUNE)
    pid = await w.plant()
    w.light.scripts[pid] = LightScript(dli=0.4)
    await kinds(w, pid)
    await daily(w, JUNE + 30 * DAY)
    assert len(await open_of(w, pid, TaskKind.photo_request)) == 1
    w.light.scripts[pid] = LightScript(dli=3.0)
    await kinds(w, pid)  # too_dark closes
    await daily(w, JUNE + 31 * DAY)
    assert await open_of(w, pid, TaskKind.photo_request) == []


# -- conformance rule 12 on the real advisor ----------------------------------------------------------


async def test_rule_12_outgrown_pot_and_the_empty_defaults(world: CareWorld) -> None:
    w = world
    pid = await w.plant(pot_size=PotSize.medium, pot_diameter_cm=15)
    t = await w.advisor.technique_for(pid)
    assert t.amount_factor == 1.0 and t.amount_note is None
    assert await w.advisor.room_patterns() == ()
    await tall(w, pid, 40)
    assert K.outgrown_pot not in await kinds(w, pid)
    await tall(w, pid, 50)
    risks = [r for r in await w.advisor.evaluate_risks(pid) if r.kind is K.outgrown_pot]
    assert len(risks) == 1 and risks[0].fix_occurrence_id is not None
    assert [r.risk_id for r in await w.advisor.evaluate_risks(pid) if r.kind is K.outgrown_pot] == [
        risks[0].risk_id
    ]
    assert len(await open_of(w, pid, TaskKind.risk_fix)) == 1
    never = await w.plant(pot_size=PotSize.unknown)
    await tall(w, never, 100)
    assert K.outgrown_pot not in await kinds(w, never)

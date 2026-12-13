"""QA round F1: one photo request per plant, late photos due today, repot and hold rules (care-advisor.md)."""

from __future__ import annotations

from datetime import date

from plantnurse.domain.enums import Drainage, PlantStatus, StandingRiskKind, TaskKind
from tests.care.conftest import DAY, CareWorld
from tests.care.stubs import LightScript
from tests.care.test_health_h1a import daily, noticed, repot, tall
from tests.care.test_recovery import open_of

K = StandingRiskKind
JUNE = date(2027, 6, 7)


async def test_q3_ignored_progress_photos_never_pile_up(world: CareWorld) -> None:
    w = world
    w.set_today(JUNE)
    w.ai.refuses = True
    pid = await w.plant(status=PlantStatus.critical)
    for n in range(1, 61):
        await daily(w, JUNE + n * DAY)
        assert len(await open_of(w, pid, TaskKind.photo_request)) <= 1
    [photo] = await open_of(w, pid, TaskKind.photo_request)
    assert photo.due_on == JUNE + 56 * DAY  # the newest one stays


async def test_q3_no_risk_photo_beside_the_episode_photo(world: CareWorld) -> None:
    w = world
    w.set_today(JUNE)
    w.ai.refuses = True
    pid = await w.plant()
    w.light.scripts[pid] = LightScript(dli=0.4)
    await w.advisor.evaluate_risks(pid)
    await daily(w, JUNE + 30 * DAY)
    [risk_photo] = await open_of(w, pid, TaskKind.photo_request)
    assert risk_photo.source_ref == f"risk_photo:{pid}"
    await w.set_status(pid, PlantStatus.stressed)
    await w.drain()
    for n in range(31, 80):
        await daily(w, JUNE + n * DAY)
        found = await open_of(w, pid, TaskKind.photo_request)
        assert len(found) <= 1
        if n > 45:  # the first episode photo (day 44) has superseded the risk photo
            assert all((o.source_ref or "").startswith("episode:") for o in found)
    assert len(await open_of(w, pid, TaskKind.photo_request)) == 1


async def test_q11_a_risk_photo_found_late_is_due_the_day_it_is_created(world: CareWorld) -> None:
    w = world
    w.set_today(date(2027, 4, 1))
    pid = await w.plant()
    w.light.scripts[pid] = LightScript(dli=0.4)
    await w.advisor.evaluate_risks(pid)
    late = date(2027, 6, 25)  # 85 days on: the nominal due day is day 60
    await daily(w, late)
    [photo] = await open_of(w, pid, TaskKind.photo_request)
    assert photo.due_on == late
    await daily(w, late)  # a repeat changes nothing
    await daily(w, late + DAY)  # nor does a later day: the key keeps the nominal date
    assert [o.id for o in await open_of(w, pid, TaskKind.photo_request)] == [photo.id]


async def test_q11_a_late_reanchored_risk_photo_is_due_today(world: CareWorld) -> None:
    w = world
    w.set_today(JUNE)
    pid = await w.plant()
    w.light.scripts[pid] = LightScript(dli=0.4)
    await w.advisor.evaluate_risks(pid)  # too_dark, day 0
    w.set_today(JUNE + 40 * DAY)
    w.light.scripts[pid] = LightScript(dli=0.4, scorch=True)
    await w.advisor.evaluate_risks(pid)  # scorch, day 40
    w.light.scripts[pid] = LightScript(dli=3.0, scorch=True)  # too_dark closes
    await w.advisor.evaluate_risks(pid)
    today = JUNE + 95 * DAY
    await daily(w, today)  # anchor day 40: the nominal due day is day 70
    [photo] = await open_of(w, pid, TaskKind.photo_request)
    assert photo.due_on == today


async def test_q4_a_diagnosis_never_opens_outgrown_pot(world: CareWorld) -> None:
    w = world
    pid = await w.plant()  # no plant height: the trigger is unknown
    await w.diagnose(pid, risks_noticed=(K.outgrown_pot,))
    await w.drain()
    assert K.outgrown_pot not in {r.kind for r in await w.advisor.standing_risks(pid)}


async def test_q4_a_repot_closes_outgrown_pot_when_the_height_is_later_unknown(
    world: CareWorld,
) -> None:
    w = world
    w.set_today(JUNE)
    pid = await w.plant()
    await tall(w, pid, 50)
    assert K.outgrown_pot in {r.kind for r in await w.advisor.standing_risks(pid)}
    from plantnurse.domain.services import PlantFactsUpdate

    await w.inventory.update_facts(w.admin, pid, PlantFactsUpdate(plant_height_cm=None))
    await w.drain()
    w.advance(hours=1)
    await repot(w, pid)
    await w.advisor.evaluate_risks(pid)
    assert K.outgrown_pot not in {r.kind for r in await w.advisor.standing_risks(pid)}
    [closed] = [r for r in await w.advisor.store.risk_history() if r.kind is K.outgrown_pot]
    assert closed.close_reason is not None and closed.close_reason.value == "resolved"


async def test_q10_a_repeat_diagnosis_does_not_reopen_a_risk_held_after_a_repot(
    world: CareWorld,
) -> None:
    w = world
    w.set_today(JUNE)
    pid = await w.plant()
    await tall(w, pid, 50)
    w.advance(hours=1)
    await repot(w, pid)
    assert K.outgrown_pot not in {r.kind for r in await w.advisor.standing_risks(pid)}
    w.advance(days=2)
    await w.diagnose(pid, risks_noticed=(K.outgrown_pot,))
    await w.drain()
    assert K.outgrown_pot not in {r.kind for r in await w.advisor.standing_risks(pid)}


async def test_q10_a_diagnosis_does_not_reopen_a_dismissed_risk(world: CareWorld) -> None:
    w = world
    pid = await w.plant()
    risk_id = await noticed(w, pid, K.dries_too_fast)
    await w.advisor.dismiss_risk(w.admin, risk_id, "not true")  # type: ignore[arg-type]
    await w.diagnose(pid, risks_noticed=(K.dries_too_fast,))
    await w.drain()
    assert K.dries_too_fast not in {r.kind for r in await w.advisor.standing_risks(pid)}


async def test_q21_the_drainage_unknown_note_is_never_tuned_up(world: CareWorld) -> None:
    w = world
    pid = await w.plant(drainage=Drainage.unknown)
    await noticed(w, pid, K.dries_too_fast)
    t = await w.advisor.technique_for(pid)
    assert t.amount_factor == 1.15
    assert t.notes[0].text == "If the pot has no drainage hole, give only about 265 ml."
    pid2 = await w.plant(drainage=Drainage.unknown)
    await noticed(w, pid2, K.chronically_wet)
    t2 = await w.advisor.technique_for(pid2)
    assert t2.notes[0].text == "If the pot has no drainage hole, give only about 225 ml."  # x 0.85

"""Final QA round G2: a dismissed diagnosis-noticed risk holds 90 days (C1); a closed risk's photo goes (C2)."""

from __future__ import annotations

from plantnurse.domain.enums import PlantStatus, StandingRiskKind, TaskKind
from tests.care.conftest import DAY, CareWorld
from tests.care.stubs import LightScript
from tests.care.test_health_h1a import daily, noticed
from tests.care.test_qa_f1 import JUNE
from tests.care.test_recovery import open_of

K = StandingRiskKind


async def kinds_of(w: CareWorld, pid: int) -> set[StandingRiskKind]:
    return {r.kind for r in await w.advisor.standing_risks(pid)}  # type: ignore[arg-type]


async def test_c1_a_dismissed_diagnosis_risk_stays_closed_through_an_evaluation(
    world: CareWorld,
) -> None:
    w = world
    w.set_today(JUNE)
    pid = await w.plant()
    risk_id = await noticed(w, pid, K.dries_too_fast)
    await w.advisor.dismiss_risk(w.admin, risk_id, "no")  # type: ignore[arg-type]
    await w.advisor.evaluate_risks(pid)  # the trigger is not measured: this used to end the hold
    w.advance(days=1)
    await w.diagnose(pid, risks_noticed=(K.dries_too_fast,))
    await w.drain()
    assert K.dries_too_fast not in await kinds_of(w, pid)
    t = await w.advisor.technique_for(pid)
    assert t.amount_factor == 1.0 and t.amount_note is None


async def test_c1_the_hold_ends_after_ninety_days(world: CareWorld) -> None:
    w = world
    w.set_today(JUNE)
    pid = await w.plant()
    risk_id = await noticed(w, pid, K.chronically_wet)
    await w.advisor.dismiss_risk(w.admin, risk_id, "no")  # type: ignore[arg-type]
    w.advance(days=89)
    await w.advisor.evaluate_risks(pid)
    await w.diagnose(pid, risks_noticed=(K.chronically_wet,))
    await w.drain()
    assert K.chronically_wet not in await kinds_of(w, pid)
    w.advance(days=1)
    await w.diagnose(pid, risks_noticed=(K.chronically_wet,))
    await w.drain()
    assert K.chronically_wet in await kinds_of(w, pid)


async def test_c2_a_risk_photo_goes_when_its_risk_closes_during_an_episode(
    world: CareWorld,
) -> None:
    w = world
    w.set_today(JUNE)
    pid = await w.plant()
    w.light.scripts[pid] = LightScript(dli=0.4)
    await w.advisor.evaluate_risks(pid)
    await daily(w, JUNE + 30 * DAY)

    async def risk_photos() -> list[object]:
        return [
            o
            for o in await open_of(w, pid, TaskKind.photo_request)
            if o.source_ref == f"risk_photo:{pid}"
        ]

    assert len(await risk_photos()) == 1
    await w.set_status(pid, PlantStatus.stressed)
    await w.drain()
    assert len(await risk_photos()) == 1  # the risk is still open: nothing changes yet
    w.light.scripts[pid] = LightScript(dli=3.0)
    await w.advisor.evaluate_risks(pid)
    await daily(w, JUNE + 35 * DAY)
    assert await risk_photos() == []

"""Registration, jobs, dismissal, the outdoor weather alerts and the rule that only two features call the AI."""

from __future__ import annotations

from datetime import date, time, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from plantnurse.care import register
from plantnurse.care.advisor import CareAdvisorImpl
from plantnurse.care.handlers import Handlers
from plantnurse.container import Daily, EveryTick, Monthly, SettingRef
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.enums import (
    Drainage,
    IssueKey,
    PestType,
    PlantStatus,
    RiskCloseReason,
    StandingRiskKind,
    UrgentAlertKind,
)
from plantnurse.domain.errors import NotFound, PermissionDenied, ValidationFailed
from plantnurse.domain.light_weather import OutdoorAlert
from plantnurse.domain.services import PlantFactsUpdate
from tests.care.conftest import DAY, CareWorld
from tests.care.helpers import event_count
from tests.care.stubs import LightScript

assert register is not None


async def test_register_provides_the_advisor_and_the_four_jobs(world: CareWorld) -> None:
    w = world
    assert isinstance(w.container.get(CareAdvisor), CareAdvisorImpl)
    jobs = {j.name: j for j in w.container.jobs.list() if j.name.startswith("care.")}
    assert set(jobs) == {"care.risks", "care.daily", "care.ai_requests", "care.monthly_report"}
    assert jobs["care.risks"].schedule == Daily(SettingRef("evaluation_time"))
    assert "light.yesterday" in jobs["care.risks"].after
    assert jobs["care.daily"].after == ("care.risks",)
    assert jobs["care.ai_requests"].schedule == EveryTick()
    assert jobs["care.monthly_report"].schedule == Monthly(1, time(6, 30))


async def test_the_risk_job_matches_the_events_and_catches_what_changed_without_one(
    world: CareWorld,
) -> None:
    w = world
    pid = await w.plant()
    w.light.scripts[pid] = LightScript(dli=3.0)
    await Handlers(w.advisor).job_risks(w.clock.now())
    assert await w.advisor.standing_risks(pid) == ()
    w.light.scripts[pid] = LightScript(dli=0.3)  # light changed with no event
    await Handlers(w.advisor).job_risks(w.clock.now())
    assert [r.kind for r in await w.advisor.standing_risks(pid)] == [StandingRiskKind.too_dark]
    await Handlers(w.advisor).job_risks(w.clock.now())
    assert len(await w.advisor.standing_risks(pid)) == 1


# -- dismissal --------------------------------------------------------------------------------


async def test_only_an_admin_dismisses_and_a_dismissed_risk_stays_closed_while_its_cause_lasts(
    world: CareWorld,
) -> None:
    w = world
    pid = await w.plant(drainage=Drainage.no)
    await w.advisor.evaluate_risks(pid)
    (risk,) = await w.advisor.standing_risks(pid)
    for actor in (w.helper, SYSTEM):
        with pytest.raises(PermissionDenied):
            await w.advisor.dismiss_risk(actor, risk.risk_id, "I know")
    for bad in ("", "  ", "x" * 201):
        with pytest.raises(ValidationFailed):
            await w.advisor.dismiss_risk(w.admin, risk.risk_id, bad)
    with pytest.raises(NotFound):
        await w.advisor.dismiss_risk(w.admin, 999, "no such risk")  # type: ignore[arg-type]
    closed = await w.advisor.dismiss_risk(w.admin, risk.risk_id, "  It is a cache pot.  ")
    assert closed.close_reason is RiskCloseReason.dismissed and closed.closed_at is not None
    assert (await w.tasks.get(risk.fix_occurrence_id)).state.value == "cancelled"  # type: ignore[arg-type]
    again = await w.advisor.dismiss_risk(w.admin, risk.risk_id, "twice")
    assert again.closed_at == closed.closed_at  # a second dismissal changes nothing
    assert await w.advisor.evaluate_risks(pid) == ()  # the cause is still there: it stays closed
    await w.inventory.update_facts(w.admin, pid, PlantFactsUpdate(drainage=Drainage.yes))
    assert await w.advisor.evaluate_risks(pid) == ()
    await w.inventory.update_facts(w.admin, pid, PlantFactsUpdate(drainage=Drainage.no))
    assert [r.kind for r in await w.advisor.evaluate_risks(pid)] == [StandingRiskKind.no_drainage]


# -- outdoor weather alerts -------------------------------------------------------------------


async def test_an_outdoor_alert_is_marked_once_and_raised_once(world: CareWorld) -> None:
    w = world
    pid = await w.plant(outdoor=True)
    indoor = await w.plant()
    now = w.clock.now()
    key = f"frost:{pid}:{w.today}"
    w.weather.alerts = [
        OutdoorAlert(
            plant_id=pid,
            kind=UrgentAlertKind.frost,
            urgent=True,
            first_hour_end=now + 5 * timedelta(hours=1),
            local_date=w.today,
            value=-3.0,
            threshold=2.0,
            key=key,
        ),
        OutdoorAlert(
            plant_id=pid,
            kind=UrgentAlertKind.heat,
            urgent=False,
            first_hour_end=now + timedelta(hours=9),
            local_date=w.today,
            value=31.0,
            threshold=30.0,
            key=f"heat:{pid}:{w.today}",
        ),
    ]
    handlers = Handlers(w.advisor)
    event: Any = SimpleNamespace(occurred_at=now, plant_ids=(), plant_id=None)
    for _ in range(2):
        await handlers.on_weather(event)
        await w.drain()
    assert list(w.alerts.raised) == [key]  # the non-urgent one is only an event
    kind, plants, payload = w.alerts.raised[key]
    assert kind is UrgentAlertKind.frost and plants == (pid,) and payload.forecast_min_c == -3.0  # type: ignore[union-attr]
    assert await event_count(w, "weather_alert") == 2
    assert indoor not in {p for _, ps, _ in w.alerts.raised.values() for p in ps}
    w.advance(days=15)
    await handlers.job_daily(w.clock.now())  # the markers age out after two weeks
    assert await w.advisor.d.slist("weather_alert:") == {}


# -- the AI is called for two things only -----------------------------------------------------


async def test_everything_else_makes_no_intelligence_call(world: CareWorld) -> None:
    w = world
    w.set_today(date(2027, 5, 3))
    handlers = Handlers(w.advisor)
    sick = await w.plant(status=PlantStatus.stressed)  # stressed, never critical: no rescue plan
    bugs = await w.plant()
    await w.diagnose(sick, issue_key=IssueKey.low_light)
    await w.diagnose(bugs, issue_key=IssueKey.pests, pest_type=PestType.mealybug)
    await w.advisor.technique_for(sick)
    await w.advisor.check_wording(sick)
    await w.advisor.evaluate_risks(sick)
    for day in range(1, 27):  # up to the day before a stall in the growing season
        w.set_today(date(2027, 5, 3) + day * DAY)
        await handlers.job_daily(w.clock.now())
        await handlers.job_ai_requests(w.clock.now())
        await handlers.job_risks(w.clock.now())
        await w.drain()
    assert w.ai.calls == 0 and w.ai.rescue_calls == [] and w.ai.opinion_calls == []

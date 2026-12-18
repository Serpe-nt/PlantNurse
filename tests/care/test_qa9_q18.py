"""QA round 9, batch Q18 (care recovery): stale episodes, replayed events, plan dates, plan card, wording cap."""

from __future__ import annotations

from datetime import date, time

from plantnurse.care.handlers import Handlers
from plantnurse.domain import events as ev
from plantnurse.domain.enums import DiagnosisAction as A
from plantnurse.domain.enums import (
    IssueKey,
    ObservationKind,
    PlantStatus,
    ProtocolKind,
    ProtocolState,
    RescueState,
    StatusSource,
    TaskKind,
)
from plantnurse.domain.light_weather import GeocodeCandidate
from plantnurse.domain.services import DiagnosisActionItem, Household
from tests.care.conftest import DAY, CareWorld, template_db, world  # noqa: F401  (pytest fixtures)
from tests.care.stubs import plan_of
from tests.care.test_recovery import jobs, open_of, stages


async def test_an_episode_left_active_on_a_healthy_plant_is_ended_and_asks_for_no_photo(
    world: CareWorld,  # noqa: F811
) -> None:
    w = world
    pid = await w.plant(status=PlantStatus.healthy)
    recovery = w.advisor.recovery
    await recovery.s.start_protocol(
        pid,
        ProtocolKind.recovery,
        recovery._fresh(w.clock.now(), RescueState.not_requested),
        started_at=w.clock.now(),
    )
    w.advance(days=20)
    await jobs(w)
    assert await open_of(w, pid, TaskKind.photo_request) == []
    assert await w.advisor.recovery_episode(pid) is None
    done = await recovery.s.protocols(plant_id=pid, kind=ProtocolKind.recovery)
    assert [p.state for p in done] == [ProtocolState.completed]


async def test_a_replayed_healthy_event_does_not_end_the_episode_or_pay_twice(
    world: CareWorld,  # noqa: F811
) -> None:
    w = world
    w.ai.rescue_script = stages(0, 3, 7)
    pid = await w.plant(status=PlantStatus.critical)
    await jobs(w)
    assert len(w.ai.rescue_calls) == 1
    stale = ev.StatusChangedEvent(
        plant_id=pid,
        old_status=PlantStatus.critical,
        new_status=PlantStatus.healthy,
        source=StatusSource.admin,
        occurred_at=w.clock.now(),
    )
    await Handlers(w.advisor).on_status(stale)
    assert await w.advisor.recovery_episode(pid) is not None
    w.advance(hours=1)
    await w.set_status(pid, PlantStatus.stressed)
    await w.set_status(pid, PlantStatus.critical)
    await jobs(w)
    assert len(w.ai.rescue_calls) == 1


async def test_a_real_healthy_change_still_ends_the_episode(world: CareWorld) -> None:  # noqa: F811
    w = world
    pid = await w.plant(status=PlantStatus.stressed)
    await w.drain()
    assert await w.advisor.recovery_episode(pid) is not None
    await w.set_status(pid, PlantStatus.healthy)
    await w.drain()
    assert await w.advisor.recovery_episode(pid) is None


async def test_plan_stage_dates_stay_put_when_the_city_moves_across_midnight(
    world: CareWorld,  # noqa: F811
) -> None:
    w = world
    w.set_today(date(2026, 12, 17), time(0, 30))
    w.ai.rescue_script = plan_of(
        (0, A.observe, "Check on day 0", ObservationKind.better),
        (3, A.observe, "Check on day 3", ObservationKind.better),
    )
    pid = await w.plant(status=PlantStatus.critical)
    await jobs(w)
    await w.container.get(Household).set_location(
        w.admin,
        GeocodeCandidate(
            city="Honolulu",
            region="Hawaii",
            country="United States",
            country_code="US",
            latitude=21.31,
            longitude=-157.86,
            elevation_m=10.0,
            time_zone="Pacific/Honolulu",
        ),
    )
    await w.drain()
    view = await w.advisor.current_plan(pid)
    assert view is not None
    assert view.starts_on == date(2026, 12, 17)
    assert [s.due_on for s in view.steps] == [date(2026, 12, 17), date(2026, 12, 17) + 3 * DAY]
    stored = sorted(await open_of(w, pid, TaskKind.rescue_checkpoint), key=lambda o: o.due_on)
    assert [o.due_on for o in stored] == [s.due_on for s in view.steps]


async def test_a_newer_diagnosis_plan_is_the_card_with_tappable_steps(
    world: CareWorld,  # noqa: F811
) -> None:
    w = world
    w.ai.rescue_script = stages(0, 3, 7)
    pid = await w.plant(status=PlantStatus.critical)
    await jobs(w)
    first = await w.advisor.current_plan(pid)
    assert first is not None and all(s.occurrence_id is not None for s in first.steps)
    w.advance(hours=1)
    await w.diagnose(
        pid,
        issue_key=IssueKey.low_light,
        actions=(DiagnosisActionItem(action=A.prune, wording="Cut the brown leaves."),),
    )
    await w.drain()
    view = await w.advisor.current_plan(pid)
    assert view is not None
    assert view.health_log_id is None and view.diagnosis_id is not None
    open_ids = {o.id for o in await open_of(w, pid, TaskKind.rescue_checkpoint)}
    tappable = {s.occurrence_id for s in view.steps if s.occurrence_id is not None}
    assert tappable and tappable <= open_ids


async def test_a_rescue_plan_recorded_after_the_diagnosis_stays_the_card(
    world: CareWorld,  # noqa: F811
) -> None:
    w = world
    pid = await w.plant(status=PlantStatus.stressed)
    await w.diagnose(
        pid,
        issue_key=IssueKey.low_light,
        actions=(DiagnosisActionItem(action=A.prune, wording="Cut the brown leaves."),),
    )
    await w.drain()
    w.advance(hours=1)
    w.ai.rescue_script = stages(0, 3)
    await w.set_status(pid, PlantStatus.critical)
    await jobs(w)
    view = await w.advisor.current_plan(pid)
    assert view is not None and view.health_log_id is not None
    assert all(s.occurrence_id is not None for s in view.steps)


async def test_model_plan_wording_is_cut_to_the_advisor_limit(world: CareWorld) -> None:  # noqa: F811
    w = world
    long_wording = "Look at the leaves and the soil closely and note any change. " * 10
    w.ai.rescue_script = plan_of((0, A.observe, long_wording, ObservationKind.better))
    pid = await w.plant(status=PlantStatus.critical)
    await jobs(w)
    plan = await w.advisor.current_plan(pid)
    assert plan is not None and plan.steps
    assert all(0 < len(s.wording) <= 200 for s in plan.steps)
    assert plan.steps[0].wording.startswith("Look at the leaves")

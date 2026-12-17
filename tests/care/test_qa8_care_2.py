"""QA round 8, care batch 2: failures and races in the pest watch, recovery episodes and the monthly report."""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from plantnurse.care.handlers import Handlers
from plantnurse.care.recovery import Recovery
from plantnurse.care.report import status_at
from plantnurse.domain import events as ev
from plantnurse.domain.enums import (
    PestType,
    PlantStatus,
    ProtocolKind,
    ProtocolState,
    StatusSource,
    TaskKind,
    TaskResponse,
)
from plantnurse.domain.errors import AIUnavailable
from tests.care.conftest import DAY, CareWorld
from tests.care.test_pests import finish, watch_checks
from tests.care.test_recovery import MAY, jobs


async def test_a_watch_finding_is_not_lost_when_the_protocol_start_fails_once(
    world: CareWorld,
) -> None:
    w = world
    pid = await w.plant(new_to_home_on=w.today)
    (first,) = await watch_checks(w, pid)
    w.advance(days=7)
    pests = w.advisor.pests
    real = pests.start
    calls: list[int] = []

    async def flaky(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("simulated database error")
        return await real(*args, **kwargs)

    pests.start = flaky  # type: ignore[method-assign]
    with contextlib.suppress(RuntimeError):  # the handler fails; the outbox retries it later
        await finish(w, first, TaskResponse.found_something)
    pests.start = real  # type: ignore[method-assign]
    await pests.sync()
    await w.drain()
    view = await w.advisor.active_pest_protocol(pid)
    assert view is not None and view.pest_type is PestType.other
    (watch,) = await w.advisor.store.protocols(plant_id=pid, kind=ProtocolKind.pest_watch)
    assert watch.state is ProtocolState.completed


async def test_a_stale_stressed_event_after_recovery_starts_no_episode(world: CareWorld) -> None:
    w = world
    pid = await w.plant(status=PlantStatus.stressed)
    await w.drain()
    await w.set_status(pid, PlantStatus.healthy)
    await w.drain()
    assert await w.advisor.recovery_episode(pid) is None
    stale = ev.StatusChangedEvent(
        plant_id=pid,
        old_status=PlantStatus.healthy,
        new_status=PlantStatus.stressed,
        source=StatusSource.admin,
        occurred_at=w.clock.now(),
    )
    await Handlers(w.advisor).on_status(stale)
    assert await w.advisor.recovery_episode(pid) is None


async def test_a_rescue_call_does_not_revert_protocol_data_written_during_it(
    world: CareWorld,
) -> None:
    w = world
    w.ai.rescue_script = None  # replaced below
    real = w.ai.rescue_plan
    store = w.advisor.store

    async def during(plant_id: Any, episode_id: Any, actor: Any) -> Any:
        proto = await store.protocol(episode_id)
        assert proto is not None
        proto.data["marker"] = "written-during-call"
        await store.save(proto)
        return await real(plant_id, episode_id, actor)

    from tests.care.test_recovery import stages

    w.ai.rescue_script = stages(0)
    w.ai.rescue_plan = during  # type: ignore[method-assign]
    pid = await w.plant(status=PlantStatus.critical)
    await jobs(w)
    (proto,) = await store.protocols(kind=ProtocolKind.recovery, plant_id=pid)
    assert proto.data["marker"] == "written-during-call"
    assert proto.data["rescue"] == "received" and proto.data["rescue_attempts"] == 1


async def test_an_episode_ended_while_the_daily_job_runs_gets_no_photo_request(
    world: CareWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = world
    pid = await w.plant(status=PlantStatus.critical)
    await w.drain()
    orig = Recovery._progress_photo
    fired: list[int] = []

    async def wrapped(self: Recovery, proto: Any, plant: Any) -> None:
        if not fired:
            fired.append(1)
            await self.on_status_changed(
                ev.StatusChangedEvent(
                    plant_id=pid,
                    old_status=PlantStatus.critical,
                    new_status=PlantStatus.healthy,
                    source=StatusSource.admin,
                    occurred_at=self.d.now(),
                )
            )
        await orig(self, proto, plant)

    monkeypatch.setattr(Recovery, "_progress_photo", wrapped)
    w.set_today(w.today + 8 * DAY)
    await Handlers(w.advisor).job_daily(w.clock.now())
    await w.drain()
    assert fired
    assert await w.advisor.recovery_episode(pid) is None
    open_photos = [o for o in await w.tasks.open_for_plant(pid) if o.kind is TaskKind.photo_request]
    assert open_photos == []


async def test_a_failing_second_opinion_is_retried_a_few_times_not_every_day(
    world: CareWorld,
) -> None:
    w = world
    calls: list[Any] = []

    async def failing(*args: Any, **kwargs: Any) -> Any:
        calls.append(w.today)
        raise AIUnavailable()

    w.ai.second_opinion = failing  # type: ignore[method-assign]
    w.set_today(MAY)
    await w.plant(status=PlantStatus.stressed)
    await jobs(w)
    for n in range(28, 60):
        w.set_today(MAY + timedelta(days=n))
        await jobs(w)
    assert 1 <= len(calls) <= 3


def test_a_status_change_at_the_exact_end_of_a_month_is_not_in_that_month() -> None:
    start = datetime(2026, 6, 1, tzinfo=UTC)
    end = datetime(2026, 7, 1, tzinfo=UTC)
    plant: Any = SimpleNamespace(status=PlantStatus.stressed)
    at_end: Any = [
        SimpleNamespace(
            happened_at=end, old_status=PlantStatus.healthy, new_status=PlantStatus.stressed
        )
    ]
    assert status_at(plant, at_end, end) is PlantStatus.healthy
    at_start: Any = [
        SimpleNamespace(
            happened_at=start, old_status=PlantStatus.healthy, new_status=PlantStatus.stressed
        )
    ]
    # a change at the first instant of M counts in M: it is in M's changes, so status_start is the one before it
    assert status_at(plant, at_start, start) is PlantStatus.healthy
    assert status_at(plant, at_start, end) is PlantStatus.stressed

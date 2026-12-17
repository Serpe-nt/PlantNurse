"""QA round 8, care batch 1: weather episodes across an indoor stay, and repeat-tolerant pest protocols and watch."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from plantnurse.care.handlers import Handlers
from plantnurse.domain.enums import (
    PestType,
    ProtocolKind,
    ProtocolState,
    TaskKind,
    TaskResponse,
    UrgentAlertKind,
)
from plantnurse.domain.light_weather import OutdoorAlert
from plantnurse.domain.services import PlacementInput, PlantFactsUpdate
from tests.care.conftest import DAY, CareWorld
from tests.care.test_pests import finish, infect, open_of, run_rounds, watch_checks

K = TaskKind


def _frost(pid: Any, w: CareWorld, hours: float, day: Any) -> OutdoorAlert:
    return OutdoorAlert(
        plant_id=pid, kind=UrgentAlertKind.frost, urgent=True,
        first_hour_end=w.clock.now() + timedelta(hours=hours),
        local_date=day, value=-3.0, threshold=2.0, key=f"frost:{pid}:{day}",
    )  # fmt: skip


async def test_second_frost_night_after_an_indoor_stay_raises_its_own_alert(
    world: CareWorld,
) -> None:
    w = world
    pid = await w.plant()
    outdoor, indoor = await w.room(True), await w.room(False)
    await w.inventory.place(w.admin, pid, PlacementInput(room_id=outdoor, x_m=None, y_m=None))
    handlers = Handlers(w.advisor)
    event: Any = SimpleNamespace(occurred_at=w.clock.now(), plant_ids=(), plant_id=None)
    w.weather.alerts = [_frost(pid, w, 3, w.today)]
    await handlers.on_weather(event)
    await w.drain()
    night1 = set(w.alerts.raised)
    assert len(night1) == 1
    await w.inventory.place(w.admin, pid, PlacementInput(room_id=indoor, x_m=None, y_m=None))
    w.advance(hours=13)
    w.weather.alerts = []
    await handlers.on_weather(event)  # the episode ends while the plant is indoors
    await w.inventory.place(w.admin, pid, PlacementInput(room_id=outdoor, x_m=None, y_m=None))
    w.advance(hours=2)
    w.weather.alerts = [_frost(pid, w, 0.5, w.today + DAY)]
    await handlers.on_weather(event)
    await w.drain()
    assert len(set(w.alerts.raised) - night1) == 1, sorted(w.alerts.raised)


async def _diagnosed(w: CareWorld) -> Any:
    pid = await w.plant()
    await infect(w, pid, PestType.spider_mites)
    proto = await w.advisor.pests.active(pid)
    assert proto is not None and proto.source_diagnosis_id is not None
    return pid, proto, await w.inventory.plant(pid)


async def test_a_diagnosis_repeated_after_the_protocol_ended_starts_nothing(
    world: CareWorld,
) -> None:
    w = world
    pid, proto, plant = await _diagnosed(w)
    await run_rounds(w, pid, 3, 5)
    for inspection in await open_of(w, pid, K.pest_inspection):
        w.advance(days=7)
        await finish(w, inspection, TaskResponse.nothing_found)
    assert await w.advisor.pests.active(pid) is None
    assert (
        await w.advisor.pests.start(plant, PestType.spider_mites, proto.source_diagnosis_id) is None
    )
    await w.drain()
    assert len(await w.advisor.store.protocols(plant_id=pid, kind=ProtocolKind.pest)) == 1
    assert await open_of(w, pid, K.pest_treatment) == []
    assert (
        len(await open_of(w, pid, K.isolate)) == 1
    )  # the one from the first diagnosis, not a second


async def test_a_diagnosis_repeated_during_the_protocol_keeps_the_next_due_date(
    world: CareWorld,
) -> None:
    w = world
    pid, proto, plant = await _diagnosed(w)
    (round1,) = await open_of(w, pid, K.pest_treatment)
    await finish(w, round1, TaskResponse.done)
    before = await w.advisor.active_pest_protocol(pid)
    assert (
        before is not None and before.rounds_done == 1 and before.next_due_on == w.today + 5 * DAY
    )
    w.advance(days=1)
    await w.advisor.pests.start(plant, PestType.spider_mites, proto.source_diagnosis_id)
    after = await w.advisor.active_pest_protocol(pid)
    assert (
        after is not None and after.next_due_on == before.next_due_on and after.text == before.text
    )
    assert len(await open_of(w, pid, K.pest_treatment)) == 1


async def test_a_protocol_whose_first_write_failed_is_finished_by_the_next_start(
    world: CareWorld,
) -> None:
    w = world
    pid = await w.plant()
    plant = await w.inventory.plant(pid)
    pests = w.advisor.pests
    real = pests._series
    calls: list[int] = []

    async def flaky(*args: Any, **kwargs: Any) -> None:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("simulated database error")
        await real(*args, **kwargs)

    pests._series = flaky  # type: ignore[method-assign]
    with pytest.raises(RuntimeError):
        await pests.start(plant, PestType.spider_mites)
    again = await pests.start(
        plant, PestType.spider_mites
    )  # no diagnosis: the neighbour and watch paths
    assert again is not None
    assert len(await open_of(w, pid, K.pest_treatment)) == 1
    assert len(await open_of(w, pid, K.isolate)) == 1
    assert len(await w.advisor.store.protocols(plant_id=pid, kind=ProtocolKind.pest)) == 1
    assert (
        await pests.start(plant, PestType.spider_mites) is None
    )  # now it is complete: a repeat adds nothing


async def test_setting_the_new_to_home_date_again_restores_the_watch(world: CareWorld) -> None:
    w = world
    pid = await w.plant(new_to_home_on=w.today)
    assert len(await watch_checks(w, pid)) == 1
    await w.inventory.update_facts(w.admin, pid, PlantFactsUpdate(new_to_home_on=None))
    await w.drain()
    assert await watch_checks(w, pid) == []
    await w.inventory.update_facts(w.admin, pid, PlantFactsUpdate(new_to_home_on=w.today))
    await w.drain()
    (check,) = await watch_checks(w, pid)
    assert check.due_on == w.today + 7 * DAY
    watches = await w.advisor.store.protocols(plant_id=pid, kind=ProtocolKind.pest_watch)
    assert [x.state for x in watches] == [ProtocolState.cancelled, ProtocolState.active]


async def test_moving_the_new_to_home_date_moves_the_open_check(world: CareWorld) -> None:
    w = world
    pid = await w.plant(new_to_home_on=w.today - 3 * DAY)
    (before,) = await watch_checks(w, pid)
    assert before.due_on == w.today + 4 * DAY
    await w.inventory.update_facts(w.admin, pid, PlantFactsUpdate(new_to_home_on=w.today))
    await w.drain()
    (after,) = await watch_checks(w, pid)
    assert after.id == before.id and after.due_on == w.today + 7 * DAY
    await w.inventory.update_facts(w.admin, pid, PlantFactsUpdate(new_to_home_on=w.today))
    await w.drain()  # the same date again moves nothing
    (same,) = await watch_checks(w, pid)
    assert same.due_on == after.due_on

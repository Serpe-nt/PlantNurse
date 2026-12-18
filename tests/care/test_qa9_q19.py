"""QA round 9, batch Q19: frost limit of an unprofiled plant, pest-watch dates and the watch's last day."""

from __future__ import annotations

from datetime import time, timedelta
from types import SimpleNamespace
from typing import Any

from plantnurse.care.handlers import Handlers
from plantnurse.domain.enums import (
    ProtocolKind,
    ProtocolState,
    TaskResponse,
    TaskState,
    UrgentAlertKind,
    WateringSensitivity,
)
from plantnurse.domain.light_weather import OutdoorAlert
from plantnurse.domain.nudges import FrostPayload
from plantnurse.domain.services import PlantFactsUpdate
from tests.care.conftest import DAY, CareWorld
from tests.care.test_pests import finish, watch_checks


async def _frost_payload(w: CareWorld, sensitivity: WateringSensitivity | None) -> FrostPayload:
    pid = await w.plant(outdoor=True, sensitivity=sensitivity)
    key = f"frost:{pid}:{w.today}"
    w.weather.alerts = [
        OutdoorAlert(
            plant_id=pid,
            kind=UrgentAlertKind.frost,
            urgent=True,
            first_hour_end=w.clock.now() + timedelta(hours=1),
            local_date=w.today,
            value=-3.0,
            threshold=2.0,
            key=key,
        )
    ]
    event: Any = SimpleNamespace(occurred_at=w.clock.now(), plant_ids=(), plant_id=None)
    await Handlers(w.advisor).on_weather(event)
    payload = w.alerts.raised[key][2]
    assert isinstance(payload, FrostPayload)
    return payload


async def test_frost_alert_of_a_plant_without_a_stored_profile_has_no_species_minimum(
    world: CareWorld,
) -> None:
    payload = await _frost_payload(world, None)
    assert (
        payload.species_min_c is None
    )  # the generic limit is an estimate, never a species minimum


async def test_frost_alert_of_a_plant_with_a_stored_profile_carries_its_minimum(
    world: CareWorld,
) -> None:
    payload = await _frost_payload(world, WateringSensitivity.average)
    pid = next(iter(world.weather.alerts)).plant_id
    plant = await world.inventory.plant(pid)
    assert plant.species_key is not None
    stored = await world.advisor.d.species.get(plant.species_key)
    assert stored is not None
    assert payload.species_min_c == stored.min_temperature_c


async def test_a_corrected_arrival_date_moves_the_open_second_watch_check(world: CareWorld) -> None:
    w = world
    start = w.today
    pid = await w.plant(new_to_home_on=start)
    (first,) = await watch_checks(w, pid)
    w.advance(days=7)
    await finish(w, first, TaskResponse.nothing_found)
    (second,) = await watch_checks(w, pid)
    assert second.due_on == start + 14 * DAY
    corrected = start + 3 * DAY
    await w.inventory.update_facts(w.admin, pid, PlantFactsUpdate(new_to_home_on=corrected))
    await w.drain()
    await w.advisor.pests.ensure_watch(await w.inventory.plant(pid))
    (moved,) = await watch_checks(w, pid)
    assert moved.id == second.id
    assert moved.due_on == corrected + 14 * DAY


async def test_the_second_watch_check_survives_its_due_day_and_is_ended_after(
    world: CareWorld,
) -> None:
    w = world
    on = w.today
    pid = await w.plant(new_to_home_on=on)
    (first,) = await watch_checks(w, pid)
    w.advance(days=7)
    await finish(w, first, TaskResponse.nothing_found)
    (second,) = await watch_checks(w, pid)
    w.set_today(on + 14 * DAY, time(9, 0))
    await w.advisor.evaluate_risks(pid)  # the new-to-home risk closes today
    await w.drain()
    assert (await w.tasks.get(second.id)).state in (TaskState.open, TaskState.snoozed)
    (watch,) = await w.advisor.store.protocols(plant_id=pid, kind=ProtocolKind.pest_watch)
    assert watch.state is ProtocolState.active
    await w.advisor.pests.ensure_watch(await w.inventory.plant(pid))  # the daily job, same day
    assert (await w.tasks.get(second.id)).state is TaskState.open

    w.set_today(on + 15 * DAY, time(9, 0))  # unanswered: the watch ends the next day
    await w.advisor.evaluate_risks(pid)
    await w.advisor.pests.ensure_watch(await w.inventory.plant(pid))
    await w.drain()
    assert (await w.tasks.get(second.id)).state is TaskState.cancelled
    (watch,) = await w.advisor.store.protocols(plant_id=pid, kind=ProtocolKind.pest_watch)
    assert watch.state is ProtocolState.cancelled


async def test_the_second_watch_check_can_be_answered_on_its_due_day(world: CareWorld) -> None:
    w = world
    on = w.today
    pid = await w.plant(new_to_home_on=on)
    (first,) = await watch_checks(w, pid)
    w.advance(days=7)
    await finish(w, first, TaskResponse.nothing_found)
    (second,) = await watch_checks(w, pid)
    w.set_today(on + 14 * DAY, time(9, 0))
    await w.advisor.evaluate_risks(pid)
    await w.drain()
    await finish(w, second, TaskResponse.nothing_found)
    await w.drain()
    (watch,) = await w.advisor.store.protocols(plant_id=pid, kind=ProtocolKind.pest_watch)
    assert watch.state is ProtocolState.completed

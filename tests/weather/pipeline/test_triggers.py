"""Contract rule 15: what each subscribed event does. Every test fails if its handler does nothing."""

from __future__ import annotations

import pytest

from plantnurse.domain.enums import HeatmapState, RoomKind, UnavailableReason, Wall
from plantnurse.domain.errors import NotAvailable
from plantnurse.domain.events import ArchiveRevisedEvent
from plantnurse.domain.ids import RoomId
from plantnurse.domain.light_weather import (
    HeatmapComputing,
    HeatmapNotAvailable,
    HeatmapReady,
    RoomFrame,
    WindowFrame,
)
from plantnurse.domain.services import PlacementInput
from plantnurse.weather.pipeline import store
from tests.weather.pipeline.conftest import Counts
from tests.weather.pipeline.support import Lab, utc

FRAME = RoomFrame(width_m=2.0, depth_m=2.0, height_m=2.5, rotation_deg=0.0)
WINDOW = WindowFrame(wall=Wall.C, offset_m=0.5, width_m=1.0, height_m=1.2, sill_m=0.8)


async def drain(lab: Lab) -> list[RoomId]:
    done = []
    while (room := await lab.svc.process_heatmap_queue()) is not None:
        done.append(room)
    return done


async def jobs(lab: Lab, room_id: RoomId) -> list[store.Job]:
    async with lab.w.db.session() as session:
        return await store.jobs_of(session, room_id)


async def queued(lab: Lab, room_id: RoomId) -> int:
    return sum(j.state is HeatmapState.queued for j in await jobs(lab, room_id))


async def two_rooms_with_results(lab: Lab) -> tuple[RoomId, RoomId]:
    await lab.location()
    await lab.weather_ready()
    first = await lab.room(FRAME, [WINDOW], name="First")
    second = await lab.room(FRAME, [WINDOW], name="Second")
    await lab.plant(first, 1.0, 1.4, 0.8, since=utc(2026, 11, 1))
    await lab.plant(second, 1.0, 1.4, 0.8, since=utc(2026, 11, 1))
    assert sorted(await drain(lab)) == [first.id, second.id]
    return first.id, second.id


async def test_a_new_location_makes_profiles_and_heatmaps_stale_and_queues_each_indoor_room(
    lab: Lab, counts: Counts
) -> None:
    first, second = await two_rooms_with_results(lab)
    garden = await lab.room(FRAME, [], kind=RoomKind.outdoor, name="Garden")
    plant = (await lab.inv.plants(room_id=first))[0]
    await lab.svc.monthly_profile(plant.id)
    assert counts.monthly == 1
    for room in (first, second):
        assert isinstance(await lab.svc.heatmap(room), HeatmapReady)
        assert await queued(lab, room) == 0

    await lab.location(52.5, 13.4, 34.0)  # the household moves: a new location, no archive yet

    for room in (first, second):
        assert await queued(lab, room) == 1  # one job each
        view = await lab.svc.heatmap(room)
        assert isinstance(view, HeatmapComputing) and view.previous is not None
    assert await jobs(lab, garden.id) == []  # an outdoor room has no heatmap
    with pytest.raises(NotAvailable) as err:  # the profile of the old location does not carry over
        await lab.svc.monthly_profile(plant.id)
    assert err.value.reason is UnavailableReason.not_computed

    await lab.archive()  # the new location's archive arrives: profiles and heatmaps are rebuilt
    await lab.svc.monthly_profile(plant.id)
    assert counts.monthly == 2
    assert sorted(await drain(lab)) == [first, second]
    view = await lab.svc.heatmap(first)
    assert isinstance(view, HeatmapReady)


async def test_a_new_archive_revision_queues_each_indoor_room(lab: Lab, counts: Counts) -> None:
    first, second = await two_rooms_with_results(lab)
    plant = (await lab.inv.plants(room_id=first))[0]
    old_revision = (await lab.svc.monthly_profile(plant.id)).archive_revision

    lab.clock.set(utc(2027, 1, 20, 12))  # from 15 January the newest complete year is 2026
    await lab.w.service.archive_job()
    loc = await lab.w.services.household.location()
    assert loc is not None
    for room in (first, second):
        assert isinstance(await lab.svc.heatmap(room), HeatmapNotAvailable)  # stale, nothing queued
        assert await queued(lab, room) == 0
    await lab.svc.on_archive_revised(
        ArchiveRevisedEvent(
            location_id=loc.id,
            revision=2026,
            first_year=2024,
            last_year=2026,
            occurred_at=lab.clock.now(),
        )
    )
    for room in (first, second):
        assert await queued(lab, room) == 1
        view = await lab.svc.heatmap(room)
        assert isinstance(view, HeatmapComputing) and view.previous is not None
    assert sorted(await drain(lab)) == [first, second]
    view = await lab.svc.heatmap(first)
    assert isinstance(view, HeatmapReady) and view.result.archive_revision == 2026
    assert (await lab.svc.monthly_profile(plant.id)).archive_revision == 2026 != old_revision


async def test_archiving_a_plant_requeues_its_room_and_restoring_it_makes_the_old_result_current(
    lab: Lab,
) -> None:
    first, second = await two_rooms_with_results(lab)
    plant = (await lab.inv.plants(room_id=first))[0]
    original = await lab.svc.heatmap(first)
    assert isinstance(original, HeatmapReady)

    await lab.inv.archive(lab.admin, plant.id)  # a plant spot leaves the room's key
    await lab.pump()
    assert await queued(lab, first) == 1 and await queued(lab, second) == 0
    view = await lab.svc.heatmap(first)
    assert isinstance(view, HeatmapComputing) and view.previous == original.result

    await lab.inv.restore(
        lab.admin, plant.id
    )  # the key is the old one again: its result is current
    await lab.pump()
    assert await queued(lab, first) == 0  # the obsolete job is gone
    assert await lab.svc.heatmap(first) == original


async def test_purging_a_plant_checks_every_room_again(lab: Lab) -> None:
    first, second = await two_rooms_with_results(lab)
    plants = await lab.inv.plants(room_id=first)
    doomed = await lab.plant(second, 0.5, 0.5, 0.8, since=utc(2026, 11, 1), deliver=False)
    await drain(
        lab
    )  # nothing queued: the plant was added without an event, so its key was never seen
    await lab.inv.archive(lab.admin, doomed.id)
    await lab.pump()
    await drain(lab)
    # a change the pipeline has not heard of: the first room's plant moves without an event
    await lab.inv.place(
        lab.admin,
        plants[0].id,
        PlacementInput(
            room_id=first,
            x_m=0.5,
            y_m=1.5,
            height_preset=plants[0].placement.height_preset,  # type: ignore[union-attr]
            canopy_height_m=0.8,
            canopy_width_m=0.3,
        ),
    )
    lab._seen = len(lab.w.services.store.events)  # the pipeline never hears of that move
    assert await queued(lab, first) == 0
    await lab.inv.purge(lab.admin, doomed.id)
    await lab.pump()
    assert await queued(lab, first) == 1  # the purge event looked at every room
    assert await queued(lab, second) == 0  # whose key did not change


async def test_the_first_heatmap_run_of_a_process_requeues_stale_work(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = await two_rooms_with_results(lab)
    # a job that was running when the old process died ...
    async with lab.w.db.transaction() as session:
        rows = await store.heatmap_rows(session, second)
        rows[0].state = HeatmapState.running
        rows[0].result = None
    # ... and a version change while it was down: first's result is of an older key
    from plantnurse.light.integration import constants as t15

    monkeypatch.setattr(t15, "INTEGRATION_VERSION", "2")
    assert await queued(lab, first) == 0

    lab.restart()  # a new process
    assert await lab.svc.process_heatmap_queue() in {first, second}  # the scan queued both
    assert await lab.svc.process_heatmap_queue() in {first, second}
    assert await lab.svc.process_heatmap_queue() is None
    for room in (first, second):
        view = await lab.svc.heatmap(room)
        assert isinstance(view, HeatmapReady) and view.result.model_key.endswith(".i2")

    # the scan happens once per process: a later stale key waits for its event or request
    monkeypatch.setattr(t15, "INTEGRATION_VERSION", "3")
    assert await lab.svc.process_heatmap_queue() is None
    assert await queued(lab, first) == 0


async def test_the_queue_waits_while_the_archive_is_incomplete(lab: Lab) -> None:
    await lab.location()
    room = await lab.room(FRAME, [WINDOW], deliver=False)
    assert await lab.svc.request_heatmap(room.id) is True
    assert await lab.svc.process_heatmap_queue() is None
    assert [j.state for j in await jobs(lab, room.id)] == [
        HeatmapState.queued
    ]  # not claimed, not failed
    await lab.archive()
    assert await lab.svc.process_heatmap_queue() == room.id
    assert isinstance(await lab.svc.heatmap(room.id), HeatmapReady)

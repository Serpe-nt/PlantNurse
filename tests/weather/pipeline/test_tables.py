"""Acceptance 1 and 2: what a change rebuilds, and what a version bump rebuilds."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from plantnurse.db.models.weather import LightDailyRow
from plantnurse.domain.enums import HeatmapState, Wall
from plantnurse.domain.events import PlacementChangedEvent
from plantnurse.domain.light_weather import HeatmapNotAvailable, HeatmapReady, WindowFrame
from plantnurse.light import constants as t11
from plantnurse.light import integration as li
from plantnurse.light.integration import constants as t15
from plantnurse.weather.pipeline import store
from tests.weather.pipeline.conftest import Counts
from tests.weather.pipeline.support import Lab, quick_room_frame, utc

SOUTH = WindowFrame(wall=Wall.C, offset_m=1.0, width_m=1.2, height_m=1.4, sill_m=0.85)
WIDER = WindowFrame(wall=Wall.C, offset_m=1.0, width_m=1.6, height_m=1.4, sill_m=0.85)


async def drain(lab: Lab) -> None:
    while await lab.svc.process_heatmap_queue() is not None:
        pass


async def jobs(lab: Lab, room_id: object) -> list[store.Job]:
    async with lab.w.db.session() as session:
        return await store.jobs_of(session, room_id)  # type: ignore[arg-type]


async def test_a_move_rebuilds_one_plant_a_rename_none_a_window_the_room(
    lab: Lab, counts: Counts
) -> None:
    """Acceptance 1."""
    await lab.location()
    await lab.weather_ready()
    frame = quick_room_frame()
    room = await lab.room(frame, [SOUTH])
    first = await lab.plant(room, 1.0, 1.0, 0.8, since=utc(2026, 11, 1))
    await lab.plant(room, 3.0, 3.0, 0.8, since=utc(2026, 11, 1))
    await drain(lab)
    assert counts.room_tables == 1 and counts.plant_tables == 2  # the first build of each

    counts.reset()
    await lab.move(first.id, 2.0, 2.0, 0.8)
    assert (counts.plant_tables, counts.room_tables) == (1, 0)  # exactly one plant table

    counts.reset()
    await lab.change_room(room.id, frame, [SOUTH], name="A new name")
    assert (counts.plant_tables, counts.room_tables) == (0, 0)  # a rename rebuilds nothing

    await drain(lab)
    before = await jobs(lab, room.id)
    assert all(j.state is HeatmapState.complete for j in before)  # one per key it has had
    counts.reset()
    await lab.change_room(room.id, frame, [WIDER])  # one window resized, two plants in the room
    assert (counts.plant_tables, counts.room_tables) == (2, 1)
    queued = [j for j in await jobs(lab, room.id) if j.state is HeatmapState.queued]
    assert len(queued) == 1  # one heatmap job, whatever the number of changes


async def test_nothing_is_rebuilt_for_a_geometry_seen_before(lab: Lab, counts: Counts) -> None:
    await lab.location()
    room = await lab.room(quick_room_frame(), [SOUTH])
    plant = await lab.plant(room, 1.0, 1.0, 0.8, since=utc(2026, 11, 1))
    await lab.move(plant.id, 2.0, 2.0, 0.8)
    counts.reset()
    await lab.move(plant.id, 1.0, 1.0, 0.8)  # back to a stored table
    assert counts.plant_tables == 0

    # a repeated event builds nothing and queues nothing more
    event = next(
        e for e in reversed(lab.w.services.store.events) if isinstance(e, PlacementChangedEvent)
    )
    queued = len(await jobs(lab, room.id))
    await lab.svc.on_placement_changed(event)
    await lab.svc.on_placement_changed(event)
    assert counts.plant_tables == 0 and len(await jobs(lab, room.id)) == queued


async def test_version_bumps_rebuild_what_their_keys_cover_and_keep_stored_days(
    lab: Lab, counts: Counts, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Acceptance 2."""
    await lab.location()
    await lab.weather_ready()
    room = await lab.room(quick_room_frame(), [SOUTH])
    plant = await lab.plant(room, 2.0, 1.0, 0.8, since=utc(2026, 11, 1))
    day = lab.today() - timedelta(days=2)
    assert (await lab.svc.compute_light(day)).written == (plant.id,)

    async def stored() -> list[tuple[object, ...]]:
        async with lab.w.db.session() as session:
            rows = (await session.execute(select(LightDailyRow))).scalars()
            return [(r.local_date, r.dli_level, r.model_key, r.computed_at) for r in rows]

    async def build_everything() -> tuple[str, str]:
        profile = await lab.svc.monthly_profile(plant.id)
        await lab.svc.request_heatmap(room.id)  # a no-op while the room's own job is queued
        await drain(lab)
        view = await lab.svc.heatmap(room.id)
        assert isinstance(view, HeatmapReady)
        return profile.model_key, view.result.model_key

    old = await stored()
    first_keys = await build_everything()
    assert first_keys == (li.model_key(), li.model_key())
    assert (counts.monthly, counts.evaluate) == (1, 1)

    # integration version: profiles and heatmaps again, the tables (T11 key) stay
    counts.reset()
    monkeypatch.setattr(t15, "INTEGRATION_VERSION", "2")
    assert isinstance(
        await lab.svc.heatmap(room.id), HeatmapNotAvailable
    )  # nothing for the new key
    keys = await build_everything()
    assert keys == (li.model_key(), li.model_key()) and keys != first_keys
    assert keys[0].endswith(".i2")
    assert (counts.monthly, counts.evaluate) == (1, 1)
    assert (counts.plant_tables, counts.room_tables) == (0, 0)
    assert await stored() == old

    # model version: tables, profile and heatmap
    counts.reset()
    monkeypatch.setattr(t11, "MODEL_VERSION", "99")
    keys = await build_everything()
    assert keys[0].startswith("m99.")
    assert (counts.monthly, counts.evaluate) == (1, 1)
    assert counts.plant_tables == 1 and counts.room_tables >= 1
    assert await stored() == old
    assert (await lab.svc.compute_light(day)).written == ()  # the stored day is not recomputed

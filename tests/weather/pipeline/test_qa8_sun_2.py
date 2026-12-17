"""QA8 batch 2: heatmap job recovery and archived plants (light-weather.md items 16 and 22)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from plantnurse.domain.enums import LightClass, SunTolerance
from plantnurse.domain.light_weather import HeatmapReady
from plantnurse.domain.services import Room
from plantnurse.light import integration as li
from plantnurse.weather.pipeline import store
from tests.weather.pipeline.support import Lab, utc
from tests.weather.pipeline.test_heatmap import SMALL, SMALL_WINDOW
from tests.weather.pipeline.test_verdicts import ready, seasonal


async def test_db_error_finishing_a_job_does_not_strand_it_running(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    await lab.location()
    await lab.weather_ready()
    room = await lab.room(SMALL, [SMALL_WINDOW])
    await lab.plant(room, 1.0, 1.4, 0.8, since=utc(2026, 11, 1))
    real = store.finish_job

    async def broken(*args: object, **kwargs: object) -> bool:
        raise RuntimeError("database is locked")

    monkeypatch.setattr(store, "finish_job", broken)
    with pytest.raises(RuntimeError):
        await lab.svc.process_heatmap_queue()
    monkeypatch.setattr(store, "finish_job", real)

    assert await lab.svc.process_heatmap_queue() == room.id
    assert isinstance(await lab.svc.heatmap(room.id), HeatmapReady)


async def test_archived_plant_builds_no_profile_for_its_previous_spot(lab: Lab) -> None:
    room, _ = await ready(lab)
    assert isinstance(room, Room)
    s = lab.svc.thresholds(LightClass.medium).survival_min
    dli = seasonal(s, s)
    steady = {11: (1.5, 0.0, 0.0)}
    plant = await lab.plant(room, 2.0, 3.5, 0.8, since=utc(2026, 10, 1))
    old = (await lab.svc._ctx(plant.id)).geo
    await lab.move(plant.id, 2.0, 1.0, 0.8, at=lab.clock.now() - timedelta(days=10))
    await lab.script_profile(plant.id, dli, exceed={**steady, 12: (2.0, 0.0, 0.0)})
    await lab.inv.archive(lab.admin, plant.id)
    await lab.pump()
    loc = await lab.svc._location()
    state = await lab.svc.inputs.archive_state(loc)
    assert state is not None
    key = (old.hash, int(loc.id), state.revision, li.model_key())
    await lab.svc.light_verdict(plant.id, LightClass.medium, SunTolerance.none)
    async with lab.w.db.session() as session:
        assert await store.get_monthly(session, key) is None

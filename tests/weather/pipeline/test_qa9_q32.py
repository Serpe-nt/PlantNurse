"""QA round 9 batch Q32: a dormant plant keeps answering from its stored profile (rule 22)."""

from __future__ import annotations

from plantnurse.domain.enums import LightClass, SunTolerance, Wall
from plantnurse.domain.light_weather import WindowFrame
from tests.weather.pipeline.support import Lab, quick_room_frame, utc

SOUTH = WindowFrame(wall=Wall.C, offset_m=0.8, width_m=1.6, height_m=1.2, sill_m=0.9)


async def test_archived_plant_keeps_its_light_after_the_archive_rolls_forward(lab: Lab) -> None:
    """B053 and B061: the profile stored before archiving stays valid when the revision moves on."""
    await lab.location()
    await lab.weather_ready()
    room = await lab.room(quick_room_frame(), [SOUTH])
    plant = await lab.plant(room, 2.0, 1.0, 0.8, since=utc(2026, 11, 1))
    before = await lab.svc.monthly_profile(plant.id)
    await lab.inv.archive(lab.admin, plant.id)
    await lab.pump()

    lab.clock.set(utc(2027, 1, 20, 12))  # from 15 January the newest complete year moves on
    await lab.w.service.archive_job()

    verdict = await lab.svc.light_verdict(plant.id, LightClass.medium, SunTolerance.low)
    assert verdict.growing_season_dli > 0
    after = await lab.svc.monthly_profile(plant.id)
    assert after.archive_revision == before.archive_revision  # the stored profile, nothing rebuilt
    assert after.months == before.months

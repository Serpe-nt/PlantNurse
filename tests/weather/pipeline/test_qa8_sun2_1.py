"""QA8 B47b follow-up: one plant placed outside its room must not stop the nightly light run."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from plantnurse.domain.ids import RoomId
from plantnurse.domain.services import Room
from tests.weather.pipeline.support import Lab, quick_room_frame, utc
from tests.weather.pipeline.test_daily import SOUTH


async def test_plant_outside_its_room_is_skipped_and_the_others_are_computed(
    lab: Lab, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await lab.location()
    day = date(2026, 11, 30)
    room = await lab.room(quick_room_frame(), [SOUTH])
    good = await lab.plant(room, 1.0, 1.0, 0.8, since=utc(2026, 11, 20))
    bad = await lab.plant(room, 2.0, 3.5, 0.8, since=utc(2026, 11, 20))
    await lab.measured_days(day - timedelta(days=1), day)
    # the room shrinks around a placement that is now outside it (stranded before the web fix);
    # Inventory refuses that shrink now, so the stored room is swapped on read
    real = lab.inv.room
    shrunk = {"width_m": 2.0, "depth_m": 2.0, "height_m": 2.5, "windows": []}

    async def room_of(room_id: RoomId) -> Room:
        found = await real(room_id)
        return found.model_copy(update=shrunk) if found.id == room.id else found

    monkeypatch.setattr(lab.inv, "room", room_of)
    run = await lab.svc.compute_light(day)
    assert run.written == (good.id,)
    assert run.skipped == (bad.id,)
    assert str(int(bad.id)) in caplog.text

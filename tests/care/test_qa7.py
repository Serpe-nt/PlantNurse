"""QA round 7 regressions: episode keys, medium-blind diagnosis risks, window numbers, tiny pots."""

from __future__ import annotations

import re
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from plantnurse.care.handlers import Handlers
from plantnurse.care.spots import where_of
from plantnurse.domain.enums import (
    Drainage,
    GrowingMedium,
    HeatmapSpotKind,
    IssueKey,
    RoomKind,
    StandingRiskKind,
    UrgentAlertKind,
    Wall,
    WateringMethod,
)
from plantnurse.domain.light_weather import OutdoorAlert
from plantnurse.domain.nudges import KEY_PATTERN
from plantnurse.domain.services import RoomGeometry, WindowInput
from tests.care.conftest import CareWorld
from tests.care.helpers import event_count
from tests.care.stubs import rated

K = StandingRiskKind


def _alert(w: CareWorld, pid: Any, first_in_h: int, key: str) -> OutdoorAlert:
    return OutdoorAlert(
        plant_id=pid, kind=UrgentAlertKind.frost, urgent=True,
        first_hour_end=w.clock.now() + timedelta(hours=first_in_h),
        local_date=w.today, value=-3.0, threshold=2.0, key=key,
    )  # fmt: skip


async def test_a_second_frost_night_on_the_same_date_gets_its_own_key(world: CareWorld) -> None:
    w = world
    pid = await w.plant(outdoor=True)
    handlers = Handlers(w.advisor)
    event: Any = SimpleNamespace(occurred_at=w.clock.now(), plant_ids=(), plant_id=None)
    key = f"frost:{pid}:{w.today}"
    w.weather.alerts = [_alert(w, pid, 1, key)]  # early hours, running
    await handlers.on_weather(event)
    w.weather.alerts = []  # cleared by the morning: the episode record goes
    await handlers.on_weather(event)
    w.weather.alerts = [_alert(w, pid, 2, key)]  # the evening frost, same household date
    await handlers.on_weather(event)
    w.advance(hours=3)  # it is running: one key, no third alert
    w.weather.alerts = [_alert(w, pid, 0, key)]
    await handlers.on_weather(event)
    w.weather.alerts = []
    await handlers.on_weather(event)
    w.weather.alerts = [_alert(w, pid, 4, key)]  # a third night, same date again
    await handlers.on_weather(event)
    await w.drain()
    assert list(w.alerts.raised) == [key, f"{key}.2", f"{key}.3"]
    assert all(re.fullmatch(KEY_PATTERN, k) and len(k) <= 64 for k in w.alerts.raised)
    assert await event_count(w, "weather_alert") == 3
    assert await w.advisor.d.sget(f"weather_alert:{key}.2") is not None


async def test_a_suffixed_episode_keeps_its_key_before_it_starts(world: CareWorld) -> None:
    w = world
    pid = await w.plant(outdoor=True)
    handlers = Handlers(w.advisor)
    event: Any = SimpleNamespace(occurred_at=w.clock.now(), plant_ids=(), plant_id=None)
    key = f"frost:{pid}:{w.today}"
    for ahead in (1, None, 6, 5, 4):  # first night, a clear sync, then the same coming night thrice
        w.weather.alerts = [] if ahead is None else [_alert(w, pid, ahead, key)]
        await handlers.on_weather(event)
        w.advance(hours=1)
    assert len(w.alerts.raised) == 2


async def test_diagnosis_never_opens_a_risk_the_medium_cannot_have(world: CareWorld) -> None:
    w = world
    noticed = (K.chronically_wet, K.dries_too_fast, K.no_drainage)
    bark = await w.plant(medium=GrowingMedium.bark, drainage=Drainage.no)
    reservoir = await w.plant(medium=GrowingMedium.clay_pebbles_reservoir, drainage=Drainage.no)
    culture = await w.plant(medium=GrowingMedium.water_culture)
    soil = await w.plant(drainage=Drainage.unknown)
    for pid in (bark, reservoir, culture, soil):
        await w.diagnose(pid, issue_key=IssueKey.other, risks_noticed=noticed)
    await w.drain()

    async def open_kinds(pid: Any) -> set[StandingRiskKind]:
        return {r.kind for r in await w.advisor.standing_risks(pid)}

    assert await open_kinds(bark) == {K.dries_too_fast, K.no_drainage}  # not chronically_wet
    assert await open_kinds(reservoir) == set()
    assert await open_kinds(culture) == set()
    assert await open_kinds(soil) == set(noticed)  # soil: all three apply


async def test_same_facing_windows_are_numbered_left_to_right_not_by_id(world: CareWorld) -> None:
    w = world
    room = await w.inventory.create_room(
        w.admin,
        RoomGeometry(
            name="Two", kind=RoomKind.indoor, width_m=4.0, depth_m=5.0, height_m=2.5,
            rotation_deg=0.0,
            windows=(  # the first created (lower id) is the right-hand one
                WindowInput(wall=Wall.A, offset_m=2.5, width_m=1.0, height_m=1.4, sill_m=0.8),
                WindowInput(wall=Wall.A, offset_m=0.5, width_m=1.0, height_m=1.4, sill_m=0.8),
            ),
        ),
    )  # fmt: skip
    by_id = sorted(room.windows, key=lambda x: x.id)
    numbers = {}
    for win in by_id:
        spot = rated(room.id, win.offset_m + 0.5, 4.8, 3.0, kind=HeatmapSpotKind.sill,
                     window_id=win.id)  # fmt: skip
        numbers[win.offset_m] = where_of(room, spot).number
    assert numbers == {0.5: 1, 2.5: 2}  # facing wall A from inside, +x is the right hand


@pytest.mark.parametrize(
    ("kwargs", "text"),
    [
        ({"drainage": Drainage.yes}, "About 50 ml, soak and drain."),
        ({"drainage": Drainage.unknown}, "About 50 ml, soak and drain."),
    ],
)
async def test_a_tiny_pot_names_one_amount_not_a_span(
    world: CareWorld, kwargs: dict[str, Any], text: str
) -> None:
    w = world
    pid = await w.plant(pot_diameter_cm=3.0, pot_height_cm=3.0, **kwargs)
    t = await w.advisor.technique_for(pid)
    assert t.method is WateringMethod.soak_and_drain and t.text == text
    assert t.amount_min_ml == t.amount_max_ml == 50  # the numbers stay as they were

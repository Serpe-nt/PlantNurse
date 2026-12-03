"""Criterion 3: the shared east/west fixture, read in place from docs/contracts/fixtures."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pvlib
import pytest

from plantnurse.domain.enums import GlazingPreset, Wall
from plantnurse.light import Location, Window, beam_visible, make_room, solar_positions

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "docs" / "contracts" / "fixtures" / "room_frame_east_west.json"


def _load() -> dict[str, Any]:
    if not FIXTURE.exists():
        pytest.fail(f"shared fixture missing: {FIXTURE}")
    data: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return data


def test_fixture_is_not_copied_under_tests() -> None:
    _load()
    copies = [p for p in (REPO / "tests").rglob("room_frame_east_west*.json")]
    assert copies == [], f"fixture copied: {copies}"


def _cases() -> list[tuple[str, dict[str, Any], dict[str, Any]]]:
    fx = _load()
    return [(f"{c['id']}-{w['id']}", c, w) for c in fx["cases"] for w in c["windows"]]


@pytest.mark.parametrize(
    ("name", "case", "window"), _cases(), ids=lambda v: v if isinstance(v, str) else ""
)
def test_beam_before_or_after_solar_noon(
    name: str, case: dict[str, Any], window: dict[str, Any]
) -> None:
    fx = _load()
    loc = fx["location"]
    place = Location(loc["latitude"], loc["longitude"], loc["elevation_m"])
    zone = ZoneInfo(loc["time_zone"])
    day = datetime.fromisoformat(fx["local_date"]).replace(tzinfo=zone)
    midnight = pd.Timestamp(day)
    noon = (
        pvlib.solarposition.sun_rise_set_transit_spa(
            pd.DatetimeIndex([midnight]), place.latitude, place.longitude
        )["transit"]
        .iloc[0]
        .tz_convert("UTC")
    )
    # every 5-minute sub-step midpoint of the household-local date
    start = day.astimezone(UTC) + timedelta(minutes=2.5)
    mids = [start + timedelta(minutes=5 * k) for k in range(288)]
    sp = solar_positions(place, mids)

    r = case["room"]
    room = make_room(
        r["width_m"],
        r["depth_m"],
        r["height_m"],
        r["rotation_deg"],
        [
            Window(
                wall=Wall(window["wall"]),
                offset_m=window["offset_m"],
                width_m=window["width_m"],
                height_m=window["height_m"],
                sill_m=window["sill_m"],
                reveal_m=window["reveal_depth_m"],
                glazing=GlazingPreset(window["glazing"]),
                glazed_fraction=window["glazed_fraction"],
                obstruction_deg=(float(window["obstruction_deg"]),) * 24,
            )
        ],
    )
    rx = window["receiver"]
    lit = beam_visible(
        room,
        room.windows[0],
        rx["x_m"],
        rx["y_m"],
        rx["z_m"],
        sp.azimuth_deg,
        sp.apparent_elevation_deg,
    )
    times = np.array([m.timestamp() for m in mids])
    expect = window["expect"]
    assert lit.sum() >= expect["min_lit_substeps"]
    if expect["beam"] == "before_solar_noon_only":
        assert (times[lit] < noon.timestamp()).all()
    else:
        assert expect["beam"] == "after_solar_noon_only"
        assert (times[lit] > noon.timestamp()).all()

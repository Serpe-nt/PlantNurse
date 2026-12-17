"""Room-frame helpers against the shared fixture, round trips, validation codes, bands."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from plantnurse.domain import light_weather as lw
from plantnurse.domain.enums import Compass8, LightBand, LightClass, RoomKind, Wall
from plantnurse.domain.errors import ValidationFailed

FIXTURE = (
    Path(__file__).resolve().parents[3]
    / "docs"
    / "contracts"
    / "fixtures"
    / "room_frame_east_west.json"
)
FX: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
TOL = FX["tolerances"]
SCALE = FX["screen"]["scale_px_per_m"]


def close(
    a: tuple[float, ...] | list[float], b: tuple[float, ...] | list[float], tol: float
) -> None:
    assert len(a) == len(b)
    for u, v in zip(a, b, strict=True):
        assert abs(u - v) <= tol, (a, b)


def _room(raw: dict[str, Any]) -> lw.RoomFrame:
    return lw.RoomFrame(
        width_m=raw["width_m"],
        depth_m=raw["depth_m"],
        height_m=raw["height_m"],
        rotation_deg=raw["rotation_deg"],
    )


def _window(raw: dict[str, Any]) -> lw.WindowFrame:
    return lw.WindowFrame(
        wall=Wall(raw["wall"]),
        offset_m=raw["offset_m"],
        width_m=raw["width_m"],
        height_m=raw["height_m"],
        sill_m=raw["sill_m"],
        reveal_depth_m=raw["reveal_depth_m"],
    )


CASES = [(c["id"], c, w) for c in FX["cases"] for w in c["windows"]]


@pytest.mark.parametrize(
    ("case_id", "case", "win"), CASES, ids=[f"{c}-{w['id']}" for c, _, w in CASES]
)
def test_fixture_cases(case_id: str, case: dict[str, Any], win: dict[str, Any]) -> None:
    room, window, exp = _room(case["room"]), _window(win), win["expect"]
    span = lw.window_span(room, window)
    assert abs(span.outward_azimuth_deg - exp["outward_azimuth_deg"]) <= TOL["azimuth_deg"]
    assert span.facing == Compass8(exp["compass8"])
    assert lw.SCREEN_SIDE[window.wall] == exp["screen_side"]
    r = room.rotation_deg
    close(lw.room_to_enu(r, *span.outward_normal), exp["outward_normal_enu"], TOL["unit_vector"])
    close(span.start, exp["span_start_xy"], TOL["coordinate_m"])
    close(span.end, exp["span_end_xy"], TOL["coordinate_m"])
    close((span.z_bottom, span.z_top), exp["z_range"], TOL["coordinate_m"])
    close(
        lw.room_to_screen(room, *span.start, SCALE), exp["span_start_screen_px"], TOL["screen_px"]
    )
    close(lw.room_to_screen(room, *span.end, SCALE), exp["span_end_screen_px"], TOL["screen_px"])
    rx, ry = win["receiver"]["x_m"], win["receiver"]["y_m"]
    close(lw.room_to_enu(r, rx, ry), exp["receiver_enu_m"], TOL["coordinate_m"])
    close(lw.room_to_screen(room, rx, ry, SCALE), exp["receiver_screen_px"], TOL["screen_px"])
    # East windows face east and west windows west, whatever the rotation.
    assert span.facing in (Compass8.e, Compass8.w)
    assert (span.facing is Compass8.e) == (exp["beam"] == "before_solar_noon_only")


@pytest.mark.parametrize(
    "ex", FX["frame_examples"]["rotations"], ids=lambda e: str(e["rotation_deg"])
)
def test_rotation_table(ex: dict[str, Any]) -> None:
    r = ex["rotation_deg"]
    for name, (azimuth, label) in ex["walls"].items():
        wall = Wall(name)
        assert abs(lw.wall_azimuth(r, wall) - azimuth) <= TOL["azimuth_deg"]
        assert lw.compass8(lw.wall_azimuth(r, wall)) == Compass8(label)
    close(lw.room_to_enu(r, 1, 0), ex["x_axis_enu"], TOL["unit_vector"])
    close(lw.room_to_enu(r, 0, 1), ex["y_axis_enu"], TOL["unit_vector"])


@pytest.mark.parametrize(("azimuth", "label"), FX["frame_examples"]["compass8_bins"])
def test_compass8_bins(azimuth: float, label: str) -> None:
    assert lw.compass8(azimuth) == Compass8(label)


@pytest.mark.parametrize("ex", FX["frame_examples"]["sun_vectors_room"])
def test_sun_vectors(ex: dict[str, Any]) -> None:
    vec = lw.sun_vector_room(ex["azimuth_deg"], ex["elevation_deg"], ex["rotation_deg"])
    close(vec, ex["vector"], TOL["unit_vector"])


def test_per_wall_worked_example() -> None:
    ex = FX["frame_examples"]["per_wall"]
    room = _room(ex["room"])
    for name, exp in ex["walls"].items():
        w = _window({"wall": name, **ex["window"]})
        span = lw.window_span(room, w)
        close(span.start, exp["start_xy"], TOL["coordinate_m"])
        close(span.end, exp["end_xy"], TOL["coordinate_m"])
        close(span.outer_start, exp["outer_start_xy"], TOL["coordinate_m"])
        close(span.outer_end, exp["outer_end_xy"], TOL["coordinate_m"])
        close(lw.room_to_screen(room, *span.start, SCALE), exp["start_screen_px"], TOL["screen_px"])
        close(lw.room_to_screen(room, *span.end, SCALE), exp["end_screen_px"], TOL["screen_px"])
        assert lw.SCREEN_SIDE[Wall(name)] == exp["screen_side"]
        fits = ex["offset_3_0_fits"][name]
        late = lw.WindowFrame(**{**w.model_dump(), "offset_m": 3.0})
        if fits:
            lw.validate_room_geometry(room, RoomKind.indoor, [late])
        else:
            with pytest.raises(ValidationFailed) as err:
                lw.validate_room_geometry(room, RoomKind.indoor, [late])
            assert (err.value.field, err.value.reason) == ("windows[0].offset_m", "exceeds_wall")


def test_facing_labels_follow_the_contract_cases() -> None:
    # render.md: r = 0 window on B is E; r = 90 on A is E; r = 30 on C is SW.
    assert lw.compass8(lw.wall_azimuth(0, Wall.B)) is Compass8.e
    assert lw.compass8(lw.wall_azimuth(90, Wall.A)) is Compass8.e
    assert lw.compass8(lw.wall_azimuth(30, Wall.C)) is Compass8.sw


def test_right_when_facing_and_normals() -> None:
    assert lw.right_when_facing(Wall.A) == (1, 0)
    assert lw.right_when_facing(Wall.B) == (0, -1)
    assert lw.right_when_facing(Wall.C) == (-1, 0)
    assert lw.right_when_facing(Wall.D) == (0, 1)
    assert [lw.outward_normal(w) for w in Wall] == [(0, 1), (1, 0), (0, -1), (-1, 0)]


def test_wall_length_and_azimuth_range() -> None:
    room = lw.RoomFrame(width_m=4, depth_m=5, height_m=2.6, rotation_deg=0)
    assert [lw.wall_length(room, w) for w in Wall] == [4, 5, 4, 5]
    assert lw.wall_azimuth(359.9, Wall.D) == pytest.approx(269.9)
    assert all(0 <= lw.wall_azimuth(r, w) < 360 for r in (0, 137, 359.99) for w in Wall)


def test_vector_azimuth() -> None:
    assert lw.vector_azimuth(0, 0, 1) == 0
    assert lw.vector_azimuth(0, 1, 0) == pytest.approx(90)
    assert lw.vector_azimuth(90, 0, 1) == pytest.approx(90)  # +y of a room rotated 90 is east
    assert lw.vector_azimuth(270, 1, 0) == pytest.approx(0)  # +x of that room is north


ROTATIONS = st.one_of(st.sampled_from([0.0, 90.0, 137.0, 359.0]), st.floats(0, 359.99))
COORD = st.floats(-50, 50)


@given(ROTATIONS, COORD, COORD)
def test_enu_round_trip(r: float, x: float, y: float) -> None:
    east, north = lw.room_to_enu(r, x, y)
    x2, y2 = lw.enu_to_room(r, east, north)
    assert abs(x - x2) < 1e-3
    assert abs(y - y2) < 1e-3
    assert math.isclose(math.hypot(east, north), math.hypot(x, y), abs_tol=1e-9)


@given(
    ROTATIONS,
    st.floats(0.5, 20),
    st.floats(0.5, 20),
    COORD,
    COORD,
    st.floats(1, 500),
    st.floats(0, 100),
)
def test_screen_round_trip(
    r: float, w: float, d: float, x: float, y: float, s: float, pad: float
) -> None:
    room = lw.RoomFrame(width_m=w, depth_m=d, height_m=2.5, rotation_deg=r)
    px, py = lw.room_to_screen(room, x, y, s, pad)
    x2, y2 = lw.screen_to_room(room, px, py, s, pad)
    assert abs(x - x2) < 1e-3
    assert abs(y - y2) < 1e-3


def test_screen_y_runs_down() -> None:
    room = lw.RoomFrame(width_m=4, depth_m=5, height_m=2.6, rotation_deg=0)
    assert lw.room_to_screen(room, 0, 5, 100) == (0, 0)  # corner of walls A and D is top-left
    assert lw.room_to_screen(room, 4, 0, 100, 10) == (410, 510)


@given(ROTATIONS, st.floats(0, 89.9))
def test_sun_vector_is_a_unit_vector_and_follows_the_room(r: float, e: float) -> None:
    a = 123.0
    v = lw.sun_vector_room(a, e, r)
    assert math.isclose(math.sqrt(sum(c * c for c in v)), 1.0, abs_tol=1e-9)
    # Seen from the room the sun azimuth is a - r: the horizontal part points there.
    assert lw.vector_azimuth(r, v[0], v[1]) == pytest.approx(a, abs=1e-6)


# --- validation --------------------------------------------------------------------------------

ROOM = lw.RoomFrame(width_m=4, depth_m=5, height_m=2.6, rotation_deg=0)


def win(wall: Wall = Wall.B, **kw: float) -> lw.WindowFrame:
    base = {"offset_m": 1.0, "width_m": 1.2, "height_m": 1.4, "sill_m": 0.85, "reveal_depth_m": 0.2}
    return lw.WindowFrame(wall=wall, **{**base, **kw})


def room(**kw: float) -> lw.RoomFrame:
    return lw.RoomFrame(**{**ROOM.model_dump(), **kw})


GEOMETRY_CASES: list[tuple[str, lw.RoomFrame, RoomKind, list[lw.WindowFrame], tuple[str, str]]] = [
    ("width", room(width_m=0), RoomKind.indoor, [], ("width_m", "not_positive")),
    ("depth", room(depth_m=-1), RoomKind.indoor, [], ("depth_m", "not_positive")),
    ("height", room(height_m=0.0004), RoomKind.indoor, [], ("height_m", "not_positive")),
    ("rot neg", room(rotation_deg=-0.01), RoomKind.indoor, [], ("rotation_deg", "out_of_range")),
    ("rot 360", room(rotation_deg=360), RoomKind.indoor, [], ("rotation_deg", "out_of_range")),
    (
        "rot rounds up",
        room(rotation_deg=359.996),
        RoomKind.indoor,
        [],
        ("rotation_deg", "out_of_range"),
    ),
    ("outdoor", ROOM, RoomKind.outdoor, [win()], ("windows", "windows_outdoor")),
    ("w width", ROOM, RoomKind.indoor, [win(width_m=0)], ("windows[0].width_m", "not_positive")),
    (
        "w height",
        ROOM,
        RoomKind.indoor,
        [win(), win(height_m=0)],
        ("windows[1].height_m", "not_positive"),
    ),
    (
        "w offset",
        ROOM,
        RoomKind.indoor,
        [win(offset_m=-0.001)],
        ("windows[0].offset_m", "negative"),
    ),
    (
        "w wall A",
        ROOM,
        RoomKind.indoor,
        [win(Wall.A, offset_m=3.0)],
        ("windows[0].offset_m", "exceeds_wall"),
    ),
    (
        "w wall B",
        ROOM,
        RoomKind.indoor,
        [win(Wall.B, offset_m=3.9)],
        ("windows[0].offset_m", "exceeds_wall"),
    ),
    ("w sill", ROOM, RoomKind.indoor, [win(sill_m=-0.1)], ("windows[0].sill_m", "negative")),
    (
        "w ceiling",
        ROOM,
        RoomKind.indoor,
        [win(sill_m=1.3)],
        ("windows[0].height_m", "exceeds_ceiling"),
    ),
    (
        "w reveal neg",
        ROOM,
        RoomKind.indoor,
        [win(reveal_depth_m=-0.1)],
        ("windows[0].reveal_depth_m", "out_of_range"),
    ),
    (
        "w reveal big",
        ROOM,
        RoomKind.indoor,
        [win(reveal_depth_m=1.001)],
        ("windows[0].reveal_depth_m", "out_of_range"),
    ),
    (
        "overlap",
        ROOM,
        RoomKind.indoor,
        [win(Wall.A), win(Wall.B), win(Wall.A, offset_m=2.0)],
        ("windows[2].offset_m", "overlaps_window"),
    ),
    ("nan", ROOM, RoomKind.indoor, [win(offset_m=math.nan)], ("windows[0].offset_m", "negative")),
    (
        "window checks before overlap",
        ROOM,
        RoomKind.indoor,
        [win(Wall.A), win(Wall.A, offset_m=1.1), win(Wall.C, width_m=0)],
        ("windows[2].width_m", "not_positive"),
    ),
]


@pytest.mark.parametrize(
    ("windows", "kind", "expected"),
    [(c[3], c[2], c[4]) for c in GEOMETRY_CASES],
    ids=[c[0] for c in GEOMETRY_CASES],
)
def test_validate_room_geometry_codes(
    windows: list[lw.WindowFrame],
    kind: RoomKind,
    expected: tuple[str, str],
    request: pytest.FixtureRequest,
) -> None:
    frame = next(c[1] for c in GEOMETRY_CASES if c[0] == request.node.callspec.id)
    with pytest.raises(ValidationFailed) as err:
        lw.validate_room_geometry(frame, kind, windows)
    assert (err.value.field, err.value.reason) == expected


def test_validate_room_geometry_accepts_the_edges() -> None:
    lw.validate_room_geometry(ROOM, RoomKind.indoor, [])
    lw.validate_room_geometry(ROOM, RoomKind.outdoor, [])
    # touching windows, a window ending exactly at the wall end and under the ceiling, reveal 0 and 1
    lw.validate_room_geometry(
        ROOM,
        RoomKind.indoor,
        [
            win(Wall.A, offset_m=0.0, width_m=2.0, reveal_depth_m=0.0),
            win(Wall.A, offset_m=2.0, width_m=2.0, reveal_depth_m=1.0, sill_m=1.2),
            win(Wall.B, offset_m=2.0, width_m=3.0),
        ],
    )
    # the 1 mm rounding makes 0.1 + 0.2 fit a 0.3 m wall
    tiny = lw.RoomFrame(width_m=0.3, depth_m=1, height_m=1, rotation_deg=359.99)
    lw.validate_room_geometry(
        tiny, RoomKind.indoor, [win(Wall.A, offset_m=0.1, width_m=0.2, sill_m=0, height_m=1)]
    )


POSITION_CASES = [
    ((-0.001, 1, 1), ("x_m", "outside_floor")),
    ((4.001, 1, 1), ("x_m", "outside_floor")),
    ((1, -0.002, 1), ("y_m", "outside_floor")),
    ((1, 5.002, 1), ("y_m", "outside_floor")),
    ((1, 1, -0.5), ("canopy_height_m", "negative")),
    ((1, 1, 2.601), ("canopy_height_m", "exceeds_ceiling")),
    ((9, 9, 9), ("x_m", "outside_floor")),
    ((1, 1, math.nan), ("canopy_height_m", "out_of_range")),
    ((1, 1, math.inf), ("canopy_height_m", "out_of_range")),
    ((1, 1, -math.inf), ("canopy_height_m", "out_of_range")),
]


@pytest.mark.parametrize(("point", "expected"), POSITION_CASES)
def test_validate_position_codes(
    point: tuple[float, float, float], expected: tuple[str, str]
) -> None:
    with pytest.raises(ValidationFailed) as err:
        lw.validate_position(ROOM, *point)
    assert (err.value.field, err.value.reason) == expected


@pytest.mark.parametrize("point", [(0, 0, 0), (4, 5, 2.6), (4.0004, 5, 2.6004), (2, 2.5, 0.5)])
def test_validate_position_accepts_the_edges(point: tuple[float, float, float]) -> None:
    lw.validate_position(ROOM, *point)


def test_reason_codes_are_fixed_snake_case() -> None:
    allowed = {
        "not_positive",
        "negative",
        "out_of_range",
        "windows_outdoor",
        "exceeds_wall",
        "exceeds_ceiling",
        "overlaps_window",
        "outside_floor",
    }
    assert {c[4][1] for c in GEOMETRY_CASES} | {c[1][1] for c in POSITION_CASES} <= allowed


# --- bands and dark months -----------------------------------------------------------------------


def _thr(survival: float, good: float) -> lw.ClassThresholds:
    return lw.ClassThresholds(
        light_class=LightClass.medium,
        survival_min=survival,
        good_growth_min=good,
        very_bright_from=3 * good,
    )


@pytest.mark.parametrize(("survival", "good"), [(0.5, 1.5), (1, 3), (2, 5), (4, 8), (8, 15)])
def test_light_band_boundaries(survival: float, good: float) -> None:
    t = _thr(survival, good)
    assert lw.light_band(survival - 0.001, t) is LightBand.too_dark
    assert lw.light_band(survival, t) is LightBand.low
    assert lw.light_band(good - 0.001, t) is LightBand.low
    assert lw.light_band(good, t) is LightBand.good
    assert lw.light_band(3 * good - 0.001, t) is LightBand.good
    assert lw.light_band(3 * good, t) is LightBand.very_bright
    assert lw.light_band(3.1 * good, t) is LightBand.very_bright
    assert lw.light_band(0, t) is LightBand.too_dark


def test_fallback_dark_months() -> None:
    assert lw.fallback_dark_months(None) == (1, 2, 3, 10, 11, 12)
    assert lw.fallback_dark_months(50.0) == lw.FALLBACK_DARK_MONTHS
    assert lw.fallback_dark_months(0.0) == lw.FALLBACK_DARK_MONTHS
    assert lw.fallback_dark_months(-33.9) == (4, 5, 6, 7, 8, 9) == lw.FALLBACK_DARK_MONTHS_SOUTH


def test_attributions() -> None:
    assert lw.ATTRIBUTION_OPEN_METEO == "Weather data by Open-Meteo.com"
    assert lw.ATTRIBUTION_COPERNICUS == (
        "Generated using Copernicus Climate Change Service information"
    )


def test_a_length_too_large_for_millimetres_fails_validation() -> None:
    # 1e306 m is finite, but 1e306 * 1000 is not: a 422, never an OverflowError (QA round 7)
    room = ROOM.model_copy(update={"width_m": 1e306})
    with pytest.raises(ValidationFailed) as err:
        lw.validate_room_geometry(room, RoomKind.indoor, [])
    assert (err.value.field, err.value.reason) == ("width_m", "not_positive")

"""Acceptance 5: room map orientation in the room frame, and the rest of the map's rules."""

from __future__ import annotations

import math

import pytest

from plantnurse.domain.enums import LightBand, RoomKind, UnavailableReason, Wall
from plantnurse.domain.light_weather import compass8
from plantnurse.render import theme
from plantnurse.render.layout import Ellipse, Line, Polygon, Rect, Spec
from plantnurse.render.roommap import (
    COMPASS_C,
    build_room_map,
    north_vector,
    room_to_pixel,
    sun_direction,
)
from tests.render import factories as f


def floor(spec: Spec) -> Rect:
    (item,) = spec.of_role("floor")
    assert isinstance(item, Rect)
    return item


def window_rect(spec: Spec, wall: Wall) -> Rect:
    (item,) = spec.of_role(f"window:{wall.value}")
    assert isinstance(item, Rect)
    return item


def labels(spec: Spec) -> list[str]:
    return [t.text for t in spec.texts if t.role == "window_label"]


def north_tip(spec: Spec) -> tuple[float, float]:
    (arrow,) = spec.of_role("north_arrow")
    assert isinstance(arrow, Polygon)
    return arrow.points[0]


def test_rotation_0_window_on_wall_b_is_on_the_right_edge_and_labelled_east() -> None:
    spec = build_room_map(f.room(rotation_deg=0.0, windows=(f.window(Wall.B),)))
    fl, win = floor(spec), window_rect(spec, Wall.B)
    assert win.box.center[0] == pytest.approx(fl.box.x1)
    assert fl.box.y0 < win.box.center[1] < fl.box.y1
    assert labels(spec) == ["E"]
    (label,) = [t for t in spec.texts if t.role == "window_label"]
    assert label.box.x0 > fl.box.x1  # outside the right wall


def test_rotation_90_window_on_wall_a_is_on_the_top_edge_labelled_east_and_north_points_left() -> (
    None
):
    spec = build_room_map(f.room(rotation_deg=90.0, windows=(f.window(Wall.A),)))
    fl, win = floor(spec), window_rect(spec, Wall.A)
    assert win.box.center[1] == pytest.approx(fl.box.y0)
    assert labels(spec) == ["E"]
    tip = north_tip(spec)
    assert tip[0] < COMPASS_C[0] - 20
    assert tip[1] == pytest.approx(COMPASS_C[1], abs=1.0)
    (letter,) = [t for t in spec.texts if t.role == "compass_N"]
    assert letter.box.center[0] < COMPASS_C[0]


def test_rotation_30_window_on_wall_c_is_on_the_bottom_edge_labelled_south_west() -> None:
    spec = build_room_map(f.room(rotation_deg=30.0, windows=(f.window(Wall.C),)))
    fl, win = floor(spec), window_rect(spec, Wall.C)
    assert win.box.center[1] == pytest.approx(fl.box.y1)
    assert labels(spec) == ["SW"]
    assert (30.0 + 180.0) % 360 == 210.0
    assert compass8(210.0).value == "sw"


@pytest.mark.parametrize("rotation", [0, 30, 90, 135, 180, 270, 315])
def test_every_wall_is_labelled_by_its_outward_azimuth(rotation: float) -> None:
    wins = tuple(f.window(w, 0.5, 0.8, i + 1) for i, w in enumerate(Wall))
    spec = build_room_map(f.room(rotation_deg=rotation, windows=wins))
    expected = {
        w: compass8(rotation + off).value.upper()
        for w, off in zip(Wall, (0, 90, 180, 270), strict=True)
    }
    assert sorted(labels(spec)) == sorted(expected.values())
    fl = floor(spec)
    assert window_rect(spec, Wall.A).box.center[1] == pytest.approx(fl.box.y0)
    assert window_rect(spec, Wall.B).box.center[0] == pytest.approx(fl.box.x1)
    assert window_rect(spec, Wall.C).box.center[1] == pytest.approx(fl.box.y1)
    assert window_rect(spec, Wall.D).box.center[0] == pytest.approx(fl.box.x0)


def test_wall_offsets_follow_the_start_corners_of_the_contract() -> None:
    # B and D offsets run along +y from the bottom (wall C) corner; A and C along +x from the left.
    spec = build_room_map(
        f.room(windows=(f.window(Wall.B, 0.0, 1.0), f.window(Wall.A, 0.0, 1.0, 2)))
    )
    fl = floor(spec)
    b, a = window_rect(spec, Wall.B), window_rect(spec, Wall.A)
    assert b.box.y1 == pytest.approx(fl.box.y1)  # starts at the bottom of the right wall
    assert a.box.x0 == pytest.approx(fl.box.x0)  # starts at the left of the top wall


def test_a_plant_is_drawn_at_the_room_frame_pixel() -> None:
    spec = build_room_map(f.room(plants=(f.plant(1, x=1.0, y=1.0), f.plant(2, x=4.0, y=3.0))))
    fl = floor(spec)
    s = fl.box.width / 5.0
    assert fl.box.height == pytest.approx(4.0 * s)
    for marker, (x, y) in zip(spec.of_role("marker"), ((1.0, 1.0), (4.0, 3.0)), strict=True):
        assert isinstance(marker, Ellipse)
        expected = room_to_pixel(x, y, 4.0, fl.box.x0, fl.box.y0, s)
        assert marker.box.center == pytest.approx(expected)
    # y runs upward in the room and downward in the image: the plant at y = 3 is above the one at y = 1
    first, second = spec.of_role("marker")
    assert second.box.center[1] < first.box.center[1]  # type: ignore[union-attr]


def test_north_vector_is_the_rotation_counter_clockwise_from_up() -> None:
    assert north_vector(0) == pytest.approx((0, -1))
    assert north_vector(90) == pytest.approx((-1, 0))
    assert north_vector(180) == pytest.approx((0, 1))
    assert north_vector(270) == pytest.approx((1, 0))


def test_sun_direction_is_azimuth_minus_rotation() -> None:
    assert sun_direction(90, 0) == pytest.approx((1, 0))  # east is right when +y is north
    assert sun_direction(90, 90) == pytest.approx((0, -1))  # +y points east: east is up
    assert sun_direction(180, 0) == pytest.approx((0, 1))  # south is down


def test_the_sun_path_is_one_arc_in_the_room_frame() -> None:
    path = f.sun((80, 3), (120, 12), (180, 15), (240, 12), (280, 3))
    spec = build_room_map(f.room(rotation_deg=0.0, sun_path=path))
    (arc,) = spec.of_role("sun_path")
    assert isinstance(arc, Line)
    cx, cy = floor(spec).box.center
    assert len(arc.points) == 5
    assert arc.points[0][0] > cx  # sunrise in the east: right of the centre
    assert arc.points[-1][0] < cx  # sunset in the west
    assert arc.points[2][1] > cy  # the noon sun is south: below the centre at rotation 0
    rotated = build_room_map(f.room(rotation_deg=90.0, sun_path=path))
    (arc90,) = rotated.of_role("sun_path")
    assert isinstance(arc90, Line)
    rx, ry = floor(rotated).box.center
    assert arc90.points[0][1] < ry  # east is up when +y points east
    assert arc90.points[2][0] > rx  # +x is +y turned clockwise, so south is on the right


def test_sun_path_notes() -> None:
    plain = build_room_map(f.room(sun_path=f.sun((90, 5), (180, 20))))
    assert "Orange line: the path of the sun on Tue 1 Dec" in [t.text for t in plain.texts]
    off = build_room_map(f.room(sun_path_unavailable=UnavailableReason.no_location))
    assert "Sun path not available: set your city in Settings" in [t.text for t in off.texts]
    polar = build_room_map(f.room())
    assert "The sun does not rise on Tue 1 Dec" in [t.text for t in polar.texts]
    assert not off.of_role("sun_path")


def test_markers_are_numbered_and_the_legend_has_number_name_and_word() -> None:
    spec = build_room_map(
        f.room(
            plants=(
                f.plant(1, band=LightBand.too_dark, name="Fern"),
                f.plant(2, band=LightBand.very_bright, name="Cactus", scorch=True),
                f.plant(3, band=None, name="Mystery"),
            )
        )
    )
    entries = [t.text for t in spec.texts if t.role == "legend_entry"]
    assert entries == [
        "Fern · too dark",
        "Cactus · very bright · scorch",
        "Mystery · light not available",
    ]
    assert [t.text for t in spec.texts if t.role == "marker_number"] == ["1", "2", "3"]
    assert [t.text for t in spec.texts if t.role == "legend_marker_number"] == ["1", "2", "3"]
    words = {w for e in entries for w in theme.VERDICT_WORD.values() if w in e}
    assert words <= set(theme.VERDICT_WORD.values())


def test_plants_without_a_position_are_listed_under_a_heading_and_not_drawn_in_the_room() -> None:
    spec = build_room_map(f.room(plants=(f.plant(1), f.plant(2, x=None, y=None, name="Floaty"))))
    assert len(spec.of_role("marker")) == 1
    texts = [t.text for t in spec.texts]
    assert texts.index("Position not set") < texts.index("Floaty · good")


def test_an_outdoor_room_has_no_floor_plan_and_an_outdoor_strip() -> None:
    spec = build_room_map(
        f.room(
            kind=RoomKind.outdoor,
            name="Balcony",
            rotation_deg=270.0,
            width_m=3.0,
            depth_m=1.5,
            plants=(
                f.plant(1, name="Basil"),
                f.plant(2, name="Rosemary", band=LightBand.very_bright),
            ),
        )
    )
    texts = [t.text for t in spec.texts]
    assert not spec.of_role("floor") and not spec.of_role("marker")
    assert "Outdoor" in texts and "Faces W" in texts
    assert "Basil · good" in texts and "Rosemary · very bright" in texts
    assert spec.problems() == []
    tip = north_tip(spec)
    assert tip[0] > COMPASS_C[0] + 20  # rotation 270: north points right


def test_coincident_plants_are_pushed_apart_and_joined_to_their_true_spot_by_a_leader() -> None:
    spec = build_room_map(f.room(plants=(f.plant(1, x=2.0, y=2.0), f.plant(2, x=2.0, y=2.0))))
    a, b = spec.of_role("marker")
    assert math.dist(a.box.center, b.box.center) >= 40  # type: ignore[union-attr]
    assert spec.of_role("leader")


def _legend_geometry(spec: Spec) -> tuple[list[Ellipse], list[Ellipse]]:
    markers = [i for i in spec.of_role("legend_marker") if isinstance(i, Ellipse)]
    badges = [i for i in spec.of_role("legend_marker_badge") if isinstance(i, Ellipse)]
    return markers, badges


def _outdoor_map(n: int) -> Spec:
    plants = tuple(
        f.plant(
            i,
            name=f"Outdoor plant with a long name {i}",
            band=list(LightBand)[i % 4],
            scorch=i % 5 == 0,
        )
        for i in range(1, n + 1)
    )
    return build_room_map(f.room(kind=RoomKind.outdoor, name="Balcony", plants=plants))


@pytest.mark.parametrize("n", [1, 3, 10, 24])
def test_outdoor_legend_markers_and_badges_sit_inside_the_panel_and_apart(n: int) -> None:
    spec = _outdoor_map(n)
    (panel,) = [i for i in spec.of_role("strip") if isinstance(i, Rect)]
    markers, badges = _legend_geometry(spec)
    assert len(markers) == len(badges) == n
    for item in (*markers, *badges):
        assert panel.box.x0 <= item.box.x0 and item.box.x1 <= panel.box.x1
        assert panel.box.y0 <= item.box.y0 and item.box.y1 <= panel.box.y1
    for text in (t for t in spec.texts if t.role == "legend_entry"):
        assert panel.box.y0 <= text.box.y0 and text.box.y1 <= panel.box.y1
    footer = next(t for t in spec.texts if t.role == "footer")
    assert panel.box.y1 <= footer.box.y0
    _assert_apart(markers, badges)
    assert spec.problems() == []


@pytest.mark.parametrize("n", [1, 3, 11, 33, 40])
def test_indoor_legend_markers_and_badges_fit_the_page_and_stay_apart(n: int) -> None:
    plants = tuple(f.plant(i, x=None, y=None, scorch=i % 4 == 0) for i in range(1, n + 1))
    spec = build_room_map(f.room(plants=plants))
    markers, badges = _legend_geometry(spec)
    assert len(markers) == len(badges) > 0
    footer = next(t for t in spec.texts if t.role == "footer")
    for item in (*markers, *badges):
        assert item.box.inside(spec.width, spec.height) and item.box.y1 <= footer.box.y0
    _assert_apart(markers, badges)
    assert spec.problems() == []


@pytest.mark.parametrize("outdoor", [False, True])
def test_two_digit_legend_numbers_stay_inside_their_marker(outdoor: bool) -> None:
    spec = (
        _outdoor_map(24)
        if outdoor
        else build_room_map(f.room(plants=tuple(f.plant(i, x=None, y=None) for i in range(1, 34))))
    )
    markers, _ = _legend_geometry(spec)
    numbers = [t for t in spec.texts if t.role == "legend_marker_number"]
    assert len(numbers) == len(markers) >= 24
    for m, t in zip(markers, numbers, strict=True):
        assert m.box.x0 <= t.box.x0 and t.box.x1 <= m.box.x1, (t.text, t.box, m.box)


def _assert_apart(markers: list[Ellipse], badges: list[Ellipse]) -> None:
    """A marker and its own badge overlap by design; no other pair of circles may."""
    circles = [*markers, *badges]
    own = {(i, len(markers) + i) for i in range(len(markers))}
    for i, a in enumerate(circles):
        for j in range(i + 1, len(circles)):
            if (i, j) not in own:
                assert not a.box.intersects(circles[j].box), (a.role, a.box, circles[j].role)


# QA L1 bug 5: the window label below wall C used to overlap the sun-path caption.
@pytest.mark.parametrize("wall", list(Wall))
@pytest.mark.parametrize("size", [(5.0, 4.0), (3.0, 6.0), (6.0, 3.0), (4.0, 4.0), (8.0, 2.0)])
def test_window_labels_clear_of_the_sun_path_caption(wall: Wall, size: tuple[float, float]) -> None:
    spec = build_room_map(
        f.room(
            width_m=size[0],
            depth_m=size[1],
            windows=(f.window(wall),),
            sun_path=f.sun((90, 10), (180, 50), (270, 10)),
        )
    )
    assert spec.problems() == []
    assert any(t.role == "note" and t.text.startswith("Orange line") for t in spec.texts)

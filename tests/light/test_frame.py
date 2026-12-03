"""Criterion 1: the room frame, the window-offset convention and the fit rule."""

from __future__ import annotations

import math

import pytest

from plantnurse.domain.enums import GlazingPreset, Wall
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.light_weather import RoomFrame, WindowFrame
from plantnurse.domain.services import ObstructionProfile, WindowSpec
from plantnurse.domain.services import Overhang as OverhangSpec
from plantnurse.light import Overhang, window_from_spec
from plantnurse.light.frame import (
    make_room,
    room_to_enu,
    sun_vector,
    sun_vector_room,
    wall_azimuth,
    window_span,
)

from ._helpers import win

S = math.sqrt(3) / 2
TABLE = [
    # rotation, azimuths of A B C D, +x in ENU, +y in ENU
    (0, (0, 90, 180, 270), (1, 0), (0, 1)),
    (30, (30, 120, 210, 300), (S, -0.5), (0.5, S)),
    (90, (90, 180, 270, 0), (0, -1), (1, 0)),
    (270, (270, 0, 90, 180), (0, 1), (-1, 0)),
]


@pytest.mark.parametrize(("rot", "azimuths", "x_axis", "y_axis"), TABLE)
def test_worked_examples(
    rot: float,
    azimuths: tuple[float, ...],
    x_axis: tuple[float, float],
    y_axis: tuple[float, float],
) -> None:
    for wall, expected in zip((Wall.A, Wall.B, Wall.C, Wall.D), azimuths, strict=True):
        assert wall_azimuth(rot, wall) == pytest.approx(expected, abs=1e-9)
    ex, ny = room_to_enu(rot, 1.0, 0.0)
    assert (ex, ny) == pytest.approx(x_axis, abs=1e-9)
    assert room_to_enu(rot, 0.0, 1.0) == pytest.approx(y_axis, abs=1e-9)


def test_sun_vector_matches_contract_and_numpy_form() -> None:
    assert sun_vector_room(90, 0, 0) == pytest.approx((1, 0, 0), abs=1e-9)
    assert sun_vector_room(90, 0, 90) == pytest.approx((0, 1, 0), abs=1e-9)
    assert tuple(sun_vector(180, 30, 90)) == pytest.approx((S, 0, 0.5), abs=1e-9)


def test_window_offset_convention() -> None:
    frame = RoomFrame(width_m=4, depth_m=5, height_m=2.6, rotation_deg=0)
    a = window_span(
        frame, WindowFrame(wall=Wall.A, offset_m=1.0, width_m=1.2, height_m=1.4, sill_m=0.85)
    )
    b = window_span(
        frame, WindowFrame(wall=Wall.B, offset_m=1.0, width_m=1.2, height_m=1.4, sill_m=0.85)
    )
    assert (a.start, a.end) == ((1.0, 5.0), (2.2, 5.0))
    assert (b.start, b.end) == ((4.0, 1.0), (4.0, 2.2))
    assert a.outer_start == pytest.approx((1.0, 5.2))


def test_window_that_does_not_fit_is_rejected() -> None:
    with pytest.raises(ValidationFailed) as err:
        make_room(4, 5, 2.6, 0, [win(Wall.A, offset=3.0, width=1.2, height=1.4, sill=0.85)])
    assert (err.value.field, err.value.reason) == ("windows[0].offset_m", "exceeds_wall")
    make_room(4, 5, 2.6, 0, [win(Wall.B, offset=3.0, width=1.2, height=1.4, sill=0.85)])
    with pytest.raises(ValidationFailed) as err2:
        make_room(4, 5, 2.6, 0, [win(Wall.B, offset=1.0, width=1.2, height=2.0, sill=1.0)])
    assert err2.value.reason == "exceeds_ceiling"


def _spec(**kw: object) -> WindowSpec:
    base: dict[str, object] = {
        "wall": Wall.B,
        "offset_m": 1.1,
        "width_m": 1.2,
        "height_m": 1.3,
        "sill_m": 0.8,
        "reveal_depth_m": 0.25,
        "glazing": GlazingPreset.triple,
        "glazed_fraction": 0.7,
        "obstruction": ObstructionProfile(elevations_deg=tuple(float(i) for i in range(24))),
    }
    return WindowSpec(**{**base, **kw})


def test_window_from_spec_maps_every_field() -> None:
    w = window_from_spec(_spec(overhang=OverhangSpec(depth_m=0.6, height_m=2.3)))
    assert (w.wall, w.offset_m, w.width_m, w.height_m, w.sill_m) == (Wall.B, 1.1, 1.2, 1.3, 0.8)
    assert (w.reveal_m, w.glazing, w.glazed_fraction) == (0.25, GlazingPreset.triple, 0.7)
    assert w.obstruction_deg == tuple(float(i) for i in range(24))
    assert w.overhang == Overhang(0.6, 2.3)
    bare = window_from_spec(_spec())
    assert bare.overhang is None
    assert window_from_spec(_spec()).reveal_m == 0.25

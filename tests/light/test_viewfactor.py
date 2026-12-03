"""Criteria 10-13 and energy conservation for sky and ground seen through windows."""

from __future__ import annotations

import itertools
import math

import numpy as np
import pytest

from plantnurse.domain.enums import Wall
from plantnurse.light import diffuse_areas, window_view_factors

from ._helpers import clear_win, room

LEVEL = np.array([[0.0, 0.0, 1.0]])


def total(rm, w, point, normal) -> float:  # type: ignore[no-untyped-def]
    sky, ground = window_view_factors(rm, w, point, np.array([normal]))
    return float(sky[0] + ground[0])


def test_parallel_plane_view_factor_closed_form() -> None:
    w = clear_win(wall=Wall.A, offset=1.0, width=1.0, height=1.0, sill=1.0, reveal=0.0)
    rm = room([w], width=6, depth=5, height=3)
    x = y = 1.0
    f = (1 / (2 * math.pi)) * (
        x / math.sqrt(1 + x * x) * math.atan(y / math.sqrt(1 + x * x))
        + y / math.sqrt(1 + y * y) * math.atan(x / math.sqrt(1 + y * y))
    )
    assert f == pytest.approx(0.1385, abs=1e-4)
    # receiver 1 m in front of the window, level with its bottom edge, foot at its corner
    got = total(rm, w, (1.0, 4.0, 1.0), (0.0, 1.0, 0.0))
    assert got == pytest.approx(f, rel=0.01)


def test_level_plane_view_factor_closed_form() -> None:
    w = clear_win(wall=Wall.A, offset=1.0, width=1.0, height=1.0, sill=1.0, reveal=0.0)
    rm = room([w], width=6, depth=5, height=3)
    a = b = c = 1.0
    root = math.sqrt(b * b + c * c)
    f = (1 / (2 * math.pi)) * (math.atan(a / c) - c / root * math.atan(a / root))
    assert f == pytest.approx(0.0557, abs=1e-4)
    assert total(rm, w, (1.0, 4.0, 1.0), (0.0, 0.0, 1.0)) == pytest.approx(f, rel=0.01)


@pytest.mark.parametrize("reveal", [0.0, 0.2])
def test_diffuse_never_gains_moving_back(reveal: float) -> None:
    w = clear_win(wall=Wall.A, offset=1.5, width=1.0, height=1.2, sill=0.8, reveal=reveal)
    rm = room([w], depth=5.0)
    values = [total(rm, w, (2.0, 5.0 - d, 1.2), (0, 0, 1)) for d in 0.02 + 0.1 * np.arange(40)]
    assert all(b <= a + 1e-12 for a, b in itertools.pairwise(values)), values


def test_below_sill_factor_grows_when_moving_in() -> None:
    w = clear_win(wall=Wall.A, offset=1.5, width=1.0, height=1.2, sill=0.5, reveal=0.0)
    rm = room([w])
    near = total(rm, w, (2.0, 5.0 - 0.02, 0.0), (0, 0, 1))
    far = total(rm, w, (2.0, 5.0 - 0.5, 0.0), (0, 0, 1))
    assert far >= 10 * near
    assert far / near == pytest.approx(12.8, rel=0.05)


def test_beside_the_window_factor_grows_when_moving_in() -> None:
    w = clear_win(wall=Wall.A, offset=1.5, width=1.0, height=1.2, sill=0.5, reveal=0.0)
    rm = room([w])
    x = 1.5 - 0.5  # 0.5 m beside the window's edge, level with the sill
    near = total(rm, w, (x, 5.0 - 0.02, 0.5), (0, 0, 1))
    far = total(rm, w, (x, 5.0 - 1.0, 0.5), (0, 0, 1))
    assert far >= 5 * near
    assert far / near == pytest.approx(12.0, rel=0.1)


def test_receiver_on_the_wall_sees_nothing() -> None:
    w = clear_win(wall=Wall.A, offset=1.5, width=1.0, height=1.2, sill=0.5)
    assert total(room([w]), w, (0.3, 5.0, 1.0), (0, 0, 1)) == 0.0


@pytest.mark.parametrize("reveal", [0.0, 0.3])
def test_open_window_sees_half_sky_half_ground_and_conserves_energy(reveal: float) -> None:
    w = clear_win(wall=Wall.B, offset=1.0, width=1.2, height=1.4, sill=0.85, reveal=0.0)
    sky, ground = diffuse_areas(room([w]), w)
    assert sky == pytest.approx(w.area / 2, rel=2e-3)
    assert ground == pytest.approx(w.area / 2, rel=2e-3)
    wr = clear_win(wall=Wall.B, offset=1.0, width=1.2, height=1.4, sill=0.85, reveal=reveal)
    s2, g2 = diffuse_areas(room([wr]), wr)
    assert s2 + g2 <= wr.area * (1 + 2e-3)
    if reveal:
        assert s2 + g2 < wr.area  # the reveal shades some of the view


def test_obstruction_moves_sky_to_ground_without_loss() -> None:
    from plantnurse.light.frame import Window

    base = clear_win(wall=Wall.A, offset=1.0, width=1.0, height=1.0, sill=1.0, reveal=0.0)
    rm0 = room([base])
    s0, g0 = diffuse_areas(rm0, base)
    blocked = Window(**{**base.__dict__, "obstruction_deg": (40.0,) * 24})
    s1, g1 = diffuse_areas(room([blocked]), blocked)
    assert s1 < s0 and g1 > g0
    assert s1 + g1 == pytest.approx(s0 + g0, rel=1e-9)
    # and at the receiver: sky plus ground on the level plane is unchanged by the obstruction
    p = (1.5, 3.0, 1.2)
    a = window_view_factors(rm0, base, p, LEVEL)
    b = window_view_factors(room([blocked]), blocked, p, LEVEL)
    assert (a[0] + a[1])[0] == pytest.approx((b[0] + b[1])[0], rel=1e-9)
    assert b[0][0] < a[0][0]

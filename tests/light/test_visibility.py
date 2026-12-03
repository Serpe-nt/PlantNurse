"""Criteria 5-9 and 18: reveal, direct visibility, overhang, obstruction, brute-force cells."""

from __future__ import annotations

import math

import numpy as np
import pytest

from plantnurse.domain.enums import GlazingPreset, Wall
from plantnurse.light import (
    Overhang,
    PlantPosition,
    beam_transmittance,
    beam_visible,
    build_plant_table,
    lit_areas,
    opening_lit_fraction,
)
from plantnurse.light.frame import Window, room_to_enu, sun_vector

from ._helpers import room, win

NORTH = 0.0  # a wall-A window on a rotation-0 room faces azimuth 0


def visible(rm, w, point, az, el) -> bool:  # type: ignore[no-untyped-def]
    return bool(beam_visible(rm, w, point[0], point[1], point[2], az, el))


@pytest.mark.parametrize("reveal", [0.0, 0.2])
def test_direct_beam_counterexample(reveal: float) -> None:
    """45 degree sun square to a window 1-2 m up: close in it is blocked, further in it is lit."""
    w = win(Wall.A, offset=1.0, width=2.0, height=1.0, sill=1.0, reveal=reveal)
    rm = room([w])
    near = (2.0, 5.0 - 0.2, 0.5)  # 0.2 m into the room: reaches the wall at 0.7 m
    far = (2.0, 5.0 - 1.0, 0.5)  # 1.0 m in: crosses the inner face at 1.5 m
    assert not visible(rm, w, near, NORTH, 45)
    assert visible(rm, w, far, NORTH, 45)


def test_reveal_lit_width_and_area() -> None:
    w = win(Wall.A, offset=1.0, width=1.0, height=1.0, sill=1.0, reveal=0.30)
    flat = tuple(sun_vector(60, 0, 0.0))
    assert opening_lit_fraction(w, flat) * w.area == pytest.approx(
        1 - 0.30 * math.tan(math.radians(60)), abs=0.005
    )
    raised = tuple(sun_vector(60, 20, 0.0))
    expected = 0.480 * (1 - 0.30 * math.tan(math.radians(20)) / math.cos(math.radians(60)))
    assert expected == pytest.approx(0.375, abs=0.001)
    assert opening_lit_fraction(w, raised) == pytest.approx(0.375, abs=0.005)
    # sun behind the wall lights nothing
    assert opening_lit_fraction(w, tuple(sun_vector(180, 30, 0.0))) == 0.0


def test_canopy_height_decides() -> None:
    w = win(Wall.A, offset=1.0, width=2.0, height=1.2, sill=0.9, reveal=0.2)
    rm = room([w])
    assert visible(rm, w, (2.0, 3.5, 0.4), NORTH, 30)
    assert not visible(rm, w, (2.0, 3.5, 1.6), NORTH, 30)


def _overhang_case(overhang: Overhang | None) -> tuple[object, Window]:
    w = win(Wall.A, offset=1.0, width=2.0, height=1.2, sill=0.9, reveal=0.2, overhang=overhang)
    return room([w]), w


def test_overhang_isolated() -> None:
    rm, w = _overhang_case(Overhang(0.6, 2.1))  # slab at the window head, 0.6 m deep
    rm0, w0 = _overhang_case(None)
    p = (2.0, 5.0 - 0.3, 0.9)  # 0.3 m inside, at sill height
    assert not visible(rm, w, p, NORTH, 60)  # needs only 0.193 m of travel to reach the head
    assert visible(rm0, w0, p, NORTH, 60)
    assert visible(rm, w, p, NORTH, 15)  # needs 3.98 m: clears the slab
    assert visible(rm0, w0, p, NORTH, 15)


def test_overhang_spans_the_window_width_per_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    """Contract 3.2: the slab reaches over the window's width. A ray that drifts past the window's
    side before it rises to the slab is not stopped; widening the slab (a constant) stops it."""
    from plantnurse.light import constants as C
    from plantnurse.light.visibility import overhang_blocked

    _, w = _overhang_case(Overhang(0.6, 2.1))  # window spans x 1.0 to 3.0
    args = (2.99, 1.8, 0.47, 0.5, 0.7)  # crosses the outer face near the right edge, drifting right
    assert not bool(overhang_blocked(w, *args))
    monkeypatch.setattr(C, "OVERHANG_SIDE_MARGIN_M", 0.5)
    assert bool(overhang_blocked(w, *args))


def test_overhang_area_matches_sampling() -> None:
    w = win(
        Wall.A, offset=1.0, width=2.0, height=1.2, sill=0.9, reveal=0.2, overhang=Overhang(0.6, 2.1)
    )
    s = sun_vector(20, 55, 0.0)
    lit, clear = lit_areas(w, s[0], s[1], s[2])
    # brute force: rays through a fine grid of the inner opening
    n = 400
    u = 1.0 + (np.arange(n) + 0.5) * 2.0 / n
    z = 0.9 + (np.arange(n) + 0.5) * 1.2 / n
    uu, zz = np.meshgrid(u, z, indexing="ij")
    t_out = 0.2 / s[1]
    uq, zq = uu + t_out * s[0], zz + t_out * s[2]
    inside = (uq >= 1.0) & (uq <= 3.0) & (zq >= 0.9) & (zq <= 2.1)
    t = (2.1 - zq) / s[2]
    blocked = (zq < 2.1) & (0.2 + t * s[1] <= 0.6) & (uq + t * s[0] >= 1.0) & (uq + t * s[0] <= 3.0)
    cell = 2.0 * 1.2 / n**2
    assert lit == pytest.approx((inside).sum() * cell, rel=0.01)
    assert clear == pytest.approx((inside & ~blocked).sum() * cell, rel=0.02)


def test_obstruction_profile_blocks_beam() -> None:
    rm = room([win(Wall.A, offset=1.0, width=2.0, height=1.2, sill=0.9, obstruction=30.0)])
    w = rm.windows[0]
    p = (2.0, 4.0, 0.9)
    assert not visible(rm, w, p, NORTH, 25)
    assert visible(rm, w, p, NORTH, 35)
    assert not visible(rm, w, p, NORTH, 30)  # at the profile counts as blocked


def test_blocked_profile_gives_no_direct_no_sky_but_ground() -> None:
    w = win(Wall.A, offset=1.0, width=2.0, height=1.2, sill=0.9, obstruction=90.0)
    plant = build_plant_table(room([w]), PlantPosition(2.0, 3.0, 0.8, 0.7))
    assert plant.direct.max() == 0
    assert plant.sky.max() == 0.0
    assert (plant.ground[:, 1] > 0).all()  # tilted plane
    assert (plant.ground[:, 0] > 0).all()  # obstruction counts as ground


def _brute_cell(rm, plant_xyz, az, el) -> float:  # type: ignore[no-untyped-def]
    """Independent ray test in ENU for every window: plane intersections, no shared helpers."""
    rot = rm.rotation_deg
    px, py = room_to_enu(rot, plant_xyz[0], plant_xyz[1])
    p = (px, py, plant_xyz[2])
    a, e = math.radians(az), math.radians(el)
    s = (math.sin(a) * math.cos(e), math.cos(a) * math.cos(e), math.sin(e))
    total = 0.0
    for w in rm.windows:
        nx, ny = {Wall.A: (0, 1), Wall.B: (1, 0), Wall.C: (0, -1), Wall.D: (-1, 0)}[w.wall]
        n = (*room_to_enu(rot, nx, ny), 0.0)
        ex, ey = (1, 0) if w.wall in (Wall.A, Wall.C) else (0, 1)
        along = (*room_to_enu(rot, ex, ey), 0.0)
        corner = {
            Wall.A: (w.offset_m, rm.depth_m),
            Wall.B: (rm.width_m, w.offset_m),
            Wall.C: (w.offset_m, 0.0),
            Wall.D: (0.0, w.offset_m),
        }[w.wall]
        c0 = (*room_to_enu(rot, *corner), 0.0)
        sn = sum(si * ni for si, ni in zip(s, n, strict=True))
        if sn <= 1e-12 or el <= 0:
            continue
        ok = True
        for depth in (0.0, w.reveal_m):
            plane = tuple(c0[i] + depth * n[i] for i in range(3))
            t = sum((plane[i] - p[i]) * n[i] for i in range(3)) / sn
            if t < 0:
                ok = False
                break
            h = [p[i] + t * s[i] for i in range(3)]
            u = sum((h[i] - plane[i]) * along[i] for i in range(3))
            if not (
                -1e-9 <= u <= w.width_m + 1e-9
                and w.sill_m - 1e-9 <= h[2] <= w.sill_m + w.height_m + 1e-9
            ):
                ok = False
                break
        if not ok:
            continue
        sector = int(((az + 7.5) % 360) // 15) % 24
        if el <= w.obstruction_deg[sector]:
            continue
        if w.overhang is not None and s[2] > 0:
            ts = (w.overhang.height_m - p[2]) / s[2]
            hit = [p[i] + ts * s[i] for i in range(3)]
            out = sum((hit[i] - c0[i]) * n[i] for i in range(3))
            lat = sum((hit[i] - c0[i]) * along[i] for i in range(3))
            if 0 <= out <= w.overhang.depth_m and 0 <= lat <= w.width_m and ts > 0:
                continue
        total += float(
            beam_transmittance(w.glazing, w.glazed_fraction, math.degrees(math.acos(min(1.0, sn))))
        )
    return total


def test_direct_table_matches_brute_force_for_two_windows() -> None:
    obstruction = tuple(35.0 if 90 <= 15 * i <= 210 else 0.0 for i in range(24))
    w1 = Window(Wall.B, 0.8, 1.3, 1.1, 0.9, 0.25, GlazingPreset.double, 0.75, obstruction, None)
    w2 = win(
        Wall.C,
        offset=1.1,
        width=1.6,
        height=1.3,
        sill=0.8,
        reveal=0.15,
        overhang=Overhang(0.9, 2.3),
    )
    rm = room([w1, w2], width=4.3, depth=5.1, rotation=27.3)
    plant = build_plant_table(rm, PlantPosition(2.31, 2.17, 1.03, 0.2))
    table = plant.direct[0].astype(np.float64)
    worst = 0.0
    for i in range(0, 360):
        for j in range(0, 90):
            expect = _brute_cell(rm, (2.31, 2.17, 1.03), i + 0.5, j + 0.5)
            worst = max(worst, abs(table[i, j] - expect))
    assert worst < 1e-3  # float16 precision of values below 1
    assert table.max() > 0.1

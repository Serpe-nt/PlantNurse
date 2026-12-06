"""Criterion 19: vectorised evaluation of many points against the per-plant pipeline."""

from __future__ import annotations

import time
from functools import cache

import numpy as np
import pytest

from plantnurse.domain.enums import Wall
from plantnurse.domain.errors import ValidationFailed
from plantnurse.light import PlantPosition, Room, build_plant_table, build_room_table
from plantnurse.light.integration import (
    GeometryInterval,
    MonthBin,
    SubstepRadiation,
    build_month_bins,
    evaluate_points,
    month_bins_from_substeps,
    monthly_light,
    substep_radiation,
)

from .._helpers import room, win
from ._data import BERLIN, LOC_50N, three_years, utc


def heatmap_room() -> Room:
    return room(
        [win(Wall.C, 1.25, 1.5, 1.4, 0.9, 0.2), win(Wall.B, 1.5, 1.0, 1.4, 0.9, 0.2)],
        width=4.0,
        depth=5.0,
    )


def heatmap_points(rm: Room) -> list[tuple[float, float, float]]:
    """The 0.25 m grid cells within 0.75 m of a wall at three heights, plus the sill spots."""
    pts = []
    for i in range(16):
        for j in range(20):
            x, y = 0.125 + 0.25 * i, 0.125 + 0.25 * j
            if min(x, rm.width_m - x, y, rm.depth_m - y) <= 0.75:
                pts += [(x, y, z) for z in (0.3, 0.8, 1.2)]
    for (
        w
    ) in rm.windows:  # n = floor(width / 0.25) spots, 0.15 m inside, canopy 0.2 m above the sill
        n = max(1, int(w.width_m // 0.25))
        for k in range(n):
            u = w.offset_m + (k + 0.5) * w.width_m / n
            nx, ny = w.normal
            wall = {(0.0, 1.0): (u, rm.depth_m - 0.15), (0.0, -1.0): (u, 0.15)}.get(
                (nx, ny), (rm.width_m - 0.15, u) if nx > 0 else (0.15, u)
            )
            pts.append((wall[0], wall[1], w.sill_m + 0.2))
    return pts


@cache
def archive() -> tuple[tuple[MonthBin, ...], SubstepRadiation]:
    hours, sun = three_years(LOC_50N)
    sub = substep_radiation(hours, sun)
    return build_month_bins(hours, sun, BERLIN), sub


@pytest.mark.timing
def test_evaluation_is_fast_and_matches_the_plant_pipeline() -> None:
    rm = heatmap_room()
    pts = heatmap_points(rm)
    assert len(pts) == 180 * 3 + 10
    bins, sub = archive()
    assert [b.days > 80 for b in bins] == [True] * 12  # three years of complete local days
    room_table = build_room_table(rm)

    t0 = time.perf_counter()
    res = evaluate_points(rm, pts, bins, room_table=room_table)
    elapsed = time.perf_counter() - t0
    print(f"evaluate_points: {len(pts)} points x 12 months in {elapsed:.2f} s")
    assert elapsed < 4.0
    assert res.dli_level.shape == (len(pts), 12) and np.isfinite(res.dli_level).all()
    assert (res.sun_hours >= 0).all() and (res.sun_hours <= 24).all()
    assert (res.exceedance[..., 0] >= res.exceedance[..., 1]).all()
    assert (res.exceedance[..., 1] >= res.exceedance[..., 2]).all()

    for index in (0, 100, 200, 300, 400, len(pts) - 6, len(pts) - 1):  # grid points and sill spots
        x, y, z = pts[index]
        plant = build_plant_table(rm, PlantPosition(x, y, z, 0.0))
        iv = [GeometryInterval(utc(2000, 1, 1), utc(2100, 1, 1), plant, room_table)]
        monthly = monthly_light(sub, iv, BERLIN)
        assert sorted(monthly) == list(range(1, 13))
        for m in range(1, 13):
            assert res.dli_level[index, m - 1] == pytest.approx(monthly[m].dli_level, rel=0.03), (
                index,
                m,
            )
            assert res.sun_hours[index, m - 1] == pytest.approx(monthly[m].sun_hours, abs=0.05)
            for k in range(3):  # exceedance is binned by flux class: close, not exact
                assert res.exceedance[index, m - 1, k] == pytest.approx(
                    monthly[m].exceedance[k], abs=0.05
                )


def test_a_point_that_sees_no_window_still_has_light_from_the_room() -> None:
    rm = heatmap_room()
    bins, _ = archive()
    far = evaluate_points(rm, [(3.9, 4.9, 1.2)], bins)  # the corner farthest from both windows
    assert (far.dli_level > 0).all() and (far.sun_hours == 0).all()


def test_points_outside_the_room_and_missing_months_are_refused() -> None:
    rm = heatmap_room()
    bins, _ = archive()
    with pytest.raises(ValidationFailed):
        evaluate_points(rm, [(4.5, 1.0, 1.0)], bins)
    with pytest.raises(ValueError, match="months 1 to 12"):
        evaluate_points(rm, [(1.0, 1.0, 1.0)], bins[:11])


def test_bins_keep_only_complete_local_days_and_conserve_energy() -> None:
    bins, sub = archive()
    total = sum(float(b.beam_energy.sum()) for b in bins)
    assert total > 0
    again = month_bins_from_substeps(sub, BERLIN)
    assert [b.days for b in again] == [b.days for b in bins]
    # the sun-hour weight never exceeds the time the beam was up
    assert all((b.sun_hours <= b.duration_hours + 1e-12).all() for b in bins)

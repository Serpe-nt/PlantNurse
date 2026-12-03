"""Criteria 2 and 4, plus sun sanity: southern symmetry, polar night, extraterrestrial flux."""

from __future__ import annotations

import itertools
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from plantnurse.light import Location, solar_positions, substep_times, sun_positions_for_hours


def test_substeps_of_noon_hour() -> None:
    mids = substep_times(datetime(2026, 3, 20, 12, 0, tzinfo=UTC))
    assert len(mids) == 12
    assert mids[0] == datetime(2026, 3, 20, 11, 2, 30, tzinfo=UTC)
    assert mids[-1] == datetime(2026, 3, 20, 11, 57, 30, tzinfo=UTC)
    assert {b - a for a, b in itertools.pairwise(mids)} == {timedelta(minutes=5)}


def test_positions_for_hours_shape_and_naive_rejected() -> None:
    sp = sun_positions_for_hours(
        Location(50, 8, 100), [datetime(2026, 6, 21, h, tzinfo=UTC) for h in (10, 11)]
    )
    assert sp.azimuth_deg.shape == sp.apparent_elevation_deg.shape == (2, 12)
    assert (sp.apparent_elevation_deg >= sp.true_elevation_deg - 1e-9).all()
    with pytest.raises(ValueError):
        substep_times(datetime(2026, 3, 20, 12, 0))  # noqa: DTZ001


@pytest.mark.parametrize("lat", [0.0, 35.0, 60.0])
@pytest.mark.parametrize(("day", "decl"), [((2026, 6, 21), 23.44), ((2026, 12, 21), -23.44)])
def test_solar_noon_true_elevation_closed_form(
    lat: float, day: tuple[int, int, int], decl: float
) -> None:
    start = datetime(*day, tzinfo=UTC)
    times = [start + timedelta(minutes=m) for m in range(0, 24 * 60, 2)]
    sp = solar_positions(Location(lat, 0.0, 0.0), times)
    assert sp.true_elevation_deg.max() == pytest.approx(90.0 - abs(lat - decl), abs=0.2)


def test_southern_hemisphere_mirrors_northern() -> None:
    """Equinox: the noon sun of -50 deg is as far north as the noon sun of +50 deg is south."""
    day = datetime(2026, 3, 20, tzinfo=UTC)
    times = [day + timedelta(minutes=m) for m in range(0, 24 * 60, 5)]
    north = solar_positions(Location(50.0, 8.0, 0.0), times)
    south = solar_positions(Location(-50.0, 8.0, 0.0), times)
    assert south.true_elevation_deg.max() == pytest.approx(north.true_elevation_deg.max(), abs=0.5)
    n_noon, s_noon = north.true_elevation_deg.argmax(), south.true_elevation_deg.argmax()
    assert 150 < north.azimuth_deg[n_noon] < 210
    assert south.azimuth_deg[s_noon] < 30 or south.azimuth_deg[s_noon] > 330


def test_polar_night_and_extraterrestrial_flux() -> None:
    day = datetime(2026, 12, 21, tzinfo=UTC)
    times = [day + timedelta(minutes=m) for m in range(0, 24 * 60, 10)]
    sp = solar_positions(Location(80.0, 10.0, 0.0), times)
    assert (sp.apparent_elevation_deg < 0).all()
    jan = solar_positions(Location(0, 0, 0), [datetime(2026, 1, 3, 12, tzinfo=UTC)]).e0n[0]
    jul = solar_positions(Location(0, 0, 0), [datetime(2026, 7, 4, 12, tzinfo=UTC)]).e0n[0]
    assert 1395 < jan < 1425 and 1305 < jul < 1330 and np.isfinite(jan)

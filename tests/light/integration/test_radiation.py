"""Criteria 1-3: renormalisation, the sky split, hour alignment."""

from __future__ import annotations

from datetime import date

import numpy as np
import pytest

from plantnurse.light import SunPositions, solar_positions, substep_times, sun_positions_for_hours
from plantnurse.light.integration import (
    HourInput,
    renormalise,
    sky_split,
    substep_radiation,
)

from ._data import LOC_50N, around, clear_sky_hours, utc


def test_clear_day_hours_conserve_horizontal_beam() -> None:
    """Criterion 1: sunrise, midday and sunset hours give back B within 0.1 percent."""
    hours, sun = clear_sky_hours(LOC_50N, around(date(2026, 6, 21)))
    sub = substep_radiation(hours, sun)
    beam = np.array([h.beam_horizontal for h in hours])
    back = (sub.dni * np.sin(np.radians(np.clip(sub.elevation_deg, 0, None)))).mean(axis=1)
    lit = np.nonzero(beam > 0)[0]
    # the three hours the brief names: the first and last with sun, and the brightest
    for k in (lit[0], int(np.argmax(beam)), lit[-1]):
        assert back[k] == pytest.approx(beam[k], rel=1e-3)
        assert (sub.dni[k] <= sub.e0n[k]).all()
    assert (sub.dhi == sub.dhi[:, :1]).all()  # DHI spread evenly over the sub-steps
    np.testing.assert_allclose(back[lit], beam[lit], rtol=1e-3)


def test_capped_hour_moves_exactly_the_removed_energy_into_dhi() -> None:
    el = np.array([[-2.0] * 6 + [1.0] * 6])
    e0n = np.full((1, 12), 1361.0)
    b, dhi_in = np.array([100.0]), np.array([20.0])
    dni, dhi = renormalise(b, dhi_in, el, e0n)
    s = np.sin(np.radians(1.0))
    assert (dni[0, :6] == 0).all() and (dni[0, 6:] == 1361.0).all()  # capped at E0n
    kept = (dni * np.where(el > 0, np.sin(np.radians(el)), 0)).mean()
    assert kept == pytest.approx(0.5 * 1361.0 * s)
    assert dhi[0, 0] - dhi_in[0] == pytest.approx(b[0] - kept)  # exactly the removed energy
    assert kept + (dhi[0, 0] - dhi_in[0]) == pytest.approx(b[0])


def test_no_beam_or_no_sun_gives_zero_dni() -> None:
    el = np.array([[10.0] * 12, [-5.0] * 12])
    e0n = np.full((2, 12), 1361.0)
    dni, dhi = renormalise(np.array([0.0, 50.0]), np.array([5.0, 5.0]), el, e0n)
    assert (dni == 0).all() and (dhi == 5.0).all()


def test_sky_split_numbers() -> None:
    """Criterion 2: DNI 800, DHI 100, E0n 1361, elevation 40 degrees."""
    a, beam, iso = sky_split(np.array(800.0), np.array(100.0), np.array(1361.0), np.array(40.0))
    assert float(beam) == pytest.approx(891.4, abs=0.1)
    assert float(iso) == pytest.approx(41.2, abs=0.1)
    horizontal = float(beam) * np.sin(np.radians(40.0)) + float(iso)
    assert horizontal == pytest.approx(614.2, abs=0.1)
    assert horizontal == pytest.approx(800 * np.sin(np.radians(40.0)) + 100, abs=1e-9)
    assert float(a) == pytest.approx(800 / 1361)


def test_sky_split_below_five_degrees_does_not_divide_by_sin_el() -> None:
    a, beam, iso = sky_split(np.array(800.0), np.array(100.0), np.array(1361.0), np.array(4.0))
    assert float(a) == 0.0 and float(beam) == 800.0 and float(iso) == 100.0
    # and at the sun's edge, where sin(el) is exactly zero, nothing is divided
    a, beam, iso = sky_split(np.array(800.0), np.array(100.0), np.array(1361.0), np.array(0.0))
    assert np.isfinite([a, beam, iso]).all() and float(beam) == 800.0


def test_photon_conversion_at_the_input() -> None:
    sun = SunPositions(
        np.full((1, 12), 180.0),
        np.full((1, 12), 40.0),
        np.full((1, 12), 40.0),
        np.full((1, 12), 1361.0),
    )
    b = 800.0 * np.sin(np.radians(40.0))
    sub = substep_radiation([HourInput(utc(2026, 6, 21, 12), b, 100.0, 0.2)], sun)
    s = np.sin(np.radians(40.0))
    a = 800 / 1361
    assert sub.dni[0, 0] == pytest.approx(800.0)
    assert sub.beam_normal_photon[0, 0] == pytest.approx(2.0 * 800 + 2.35 * a * 100 / s)
    assert sub.sky_horizontal_photon[0, 0] == pytest.approx(2.35 * (1 - a) * 100)
    assert sub.ground_radiance_photon[0, 0] == pytest.approx(
        0.2 * (2.0 * 800 * s + 2.35 * 100) / np.pi
    )


def test_hour_is_integrated_over_the_preceding_hour() -> None:
    """Criterion 3: an hour stamped 12:00 UTC covers 11:00-12:00 UTC."""
    end = utc(2026, 6, 21, 12)
    mids = substep_radiation(
        [HourInput(end, 10.0, 5.0, 0.2)], sun_positions_for_hours(LOC_50N, [end])
    )
    ns = mids.midpoints_ns()[0]
    first, last = (
        utc(2026, 6, 21, 11, 2).timestamp() * 1e9 + 30e9,
        utc(2026, 6, 21, 11, 57).timestamp() * 1e9 + 30e9,
    )
    assert ns[0] == int(first) and ns[-1] == int(last)
    assert ns.min() > utc(2026, 6, 21, 11).timestamp() * 1e9 and ns.max() < end.timestamp() * 1e9
    # the sun positions are those of 11:xx, not 12:xx
    sp = solar_positions(LOC_50N, list(substep_times(end)))
    np.testing.assert_allclose(mids.elevation_deg[0], sp.apparent_elevation_deg)


def test_bad_input_is_refused() -> None:
    sun = sun_positions_for_hours(LOC_50N, [utc(2026, 6, 21, 12)])
    with pytest.raises(ValueError, match="finite"):
        substep_radiation([HourInput(utc(2026, 6, 21, 12), float("nan"), 1.0, 0.2)], sun)
    with pytest.raises(ValueError, match="albedo"):
        substep_radiation([HourInput(utc(2026, 6, 21, 12), 1.0, 1.0, 1.5)], sun)

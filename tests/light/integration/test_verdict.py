"""Criteria 14-18: verdict bands, the growing season, scorch, spot comparison."""

from __future__ import annotations

import pytest

from plantnurse.domain.enums import LightBand, LightClass, ScorchTrigger, SunTolerance
from plantnurse.light.integration import (
    MonthMeans,
    SpotCandidate,
    VerdictReason,
    brightest_months,
    class_thresholds,
    compare_spots,
    growing_season,
    scorch,
    verdict,
)

TABLE = {
    LightClass.low_light: (0.5, 1.5),
    LightClass.medium: (1.0, 3.0),
    LightClass.bright_indirect: (2.0, 5.0),
    LightClass.some_direct_sun: (4.0, 8.0),
    LightClass.full_sun: (8.0, 15.0),
}


def month(
    m: int, level: float, tilted: float | None = None, ex: tuple[float, float, float] = (0, 0, 0)
) -> MonthMeans:
    return MonthMeans(m, 30, level, level if tilted is None else tilted, 2.0, ex, 0.0)


def flat_profile(level: float, tilted: float | None = None) -> dict[int, MonthMeans]:
    return {m: month(m, level, tilted) for m in range(1, 13)}


@pytest.mark.parametrize("cls", list(LightClass))
def test_class_thresholds_follow_the_contract_table(cls: LightClass) -> None:
    t = class_thresholds(cls)
    survival, good = TABLE[cls]
    assert (t.survival_min, t.good_growth_min, t.very_bright_from) == (survival, good, 3 * good)


@pytest.mark.parametrize("cls", list(LightClass))
def test_band_boundaries_of_every_class(cls: LightClass) -> None:
    survival, good = TABLE[cls]
    for level, band, reason in [
        (survival - 1e-9, LightBand.too_dark, VerdictReason.BELOW_SURVIVAL),
        (survival, LightBand.low, VerdictReason.BELOW_GOOD_GROWTH),
        (good - 1e-9, LightBand.low, VerdictReason.BELOW_GOOD_GROWTH),
        (good, LightBand.good, VerdictReason.WITHIN_GOOD_RANGE),
        (3 * good - 1e-9, LightBand.good, VerdictReason.WITHIN_GOOD_RANGE),
        (3 * good, LightBand.very_bright, VerdictReason.AT_OR_ABOVE_VERY_BRIGHT),
    ]:
        v = verdict(flat_profile(level), cls, 6)
        assert (v.band, v.reason) == (band, reason), (cls, level)
        assert v.growing_season_dli == pytest.approx(level)
        assert (v.survival_min, v.good_growth_min, v.very_bright_from) == (survival, good, 3 * good)


def test_verdict_follows_the_six_brightest_months_and_still_reports_december() -> None:
    summer = {m: month(m, 6.0 if 4 <= m <= 9 else 0.3) for m in range(1, 13)}
    summer[12] = month(12, 0.1, 0.2)
    v = verdict(summer, LightClass.medium, current_month=12)
    assert v.band is LightBand.good and v.brightest_months == (4, 5, 6, 7, 8, 9)
    assert v.growing_season_dli == pytest.approx(6.0)
    assert v.current_month == 12 and v.current_month_dli == pytest.approx(0.1)
    assert v.current_month_tilted_dli == pytest.approx(0.2)
    assert (
        class_thresholds(LightClass.medium).survival_min > v.current_month_dli
    )  # December is dark


def test_brightest_months_break_ties_toward_the_lower_month() -> None:
    assert brightest_months({m: 1.0 for m in range(1, 13)}) == (1, 2, 3, 4, 5, 6)
    assert brightest_months({m: float(m) for m in range(1, 13)}) == (7, 8, 9, 10, 11, 12)


def test_growing_season_with_fewer_than_six_months_uses_what_there_is() -> None:
    g = growing_season({3: month(3, 2.0), 4: month(4, 4.0)})
    assert g.months == (3, 4) and g.dli_level == pytest.approx(3.0)
    with pytest.raises(ValueError, match="at least one"):
        growing_season({})


def test_verdict_uses_the_level_plane_not_the_tilted_one() -> None:
    survival, good = TABLE[LightClass.medium]
    v = verdict(flat_profile(survival - 0.1, tilted=good + 5.0), LightClass.medium, 6)
    assert v.band is LightBand.too_dark
    assert v.growing_season_tilted_dli == pytest.approx(good + 5.0)  # reported, never judged


# --- 17: scorch --------------------------------------------------------------------------------

NONE = SunTolerance.none  # threshold 300 -> index 0


def ex(h: float) -> tuple[float, float, float]:
    return (h, h, h)


def test_intensity_alone_never_flags() -> None:
    s = scorch(NONE, ex(2.0), last_month=ex(2.0))  # steady, no recent move
    assert not s.risk and s.trigger is None and s.current_exceedance_hours == 2.0
    assert not scorch(NONE, ex(2.0)).risk  # nothing known about last month or a move


def test_step_change_alone_never_flags() -> None:
    assert not scorch(NONE, ex(0.5), days_since_move=3, previous_spot_this_month=ex(0.0)).risk
    assert not scorch(NONE, ex(0.5), last_month=ex(0.0)).risk


def test_a_recent_move_to_a_sunnier_spot_flags() -> None:
    s = scorch(NONE, ex(2.0), days_since_move=10, previous_spot_this_month=ex(0.4))
    assert s.risk and s.trigger is ScorchTrigger.move and s.threshold_umol == 300.0
    # a move to a spot that is not sunnier, or an old move, is no step change
    assert not scorch(NONE, ex(2.0), days_since_move=10, previous_spot_this_month=ex(2.0)).risk
    assert not scorch(NONE, ex(2.0), days_since_move=22, previous_spot_this_month=ex(0.4)).risk
    assert scorch(NONE, ex(2.0), days_since_move=21, previous_spot_this_month=ex(0.4)).risk


def test_a_spring_rise_flags() -> None:
    s = scorch(NONE, ex(1.5), last_month=ex(0.2))
    assert s.risk and s.trigger is ScorchTrigger.spring_rise
    assert not scorch(NONE, ex(1.5), last_month=ex(0.5)).risk  # last month must be under 0.5
    assert not scorch(NONE, ex(0.99), last_month=ex(0.2)).risk  # and this month at least 1.0
    assert scorch(NONE, ex(1.0), last_month=ex(0.2)).risk


def test_move_is_reported_when_both_hold() -> None:
    s = scorch(
        NONE, ex(2.0), last_month=ex(0.0), days_since_move=1, previous_spot_this_month=ex(0.0)
    )
    assert s.trigger is ScorchTrigger.move


def test_full_sun_tolerance_never_flags() -> None:
    s = scorch(
        SunTolerance.high,
        ex(9.0),
        last_month=ex(0.0),
        days_since_move=1,
        previous_spot_this_month=ex(0.0),
    )
    assert not s.risk and s.threshold_umol is None and s.current_exceedance_hours is None


@pytest.mark.parametrize(
    ("tol", "index", "threshold"),
    [(SunTolerance.none, 0, 300.0), (SunTolerance.low, 1, 500.0), (SunTolerance.medium, 2, 800.0)],
)
def test_each_tolerance_reads_its_own_threshold(
    tol: SunTolerance, index: int, threshold: float
) -> None:
    hours = [0.0, 0.0, 0.0]
    hours[index] = 3.0
    s = scorch(tol, (hours[0], hours[1], hours[2]), last_month=ex(0.0))
    assert s.risk and s.threshold_umol == threshold and s.current_exceedance_hours == 3.0


# --- 18: spot comparison ----------------------------------------------------------------------


def test_spots_are_ranked_and_the_minima_reported() -> None:
    spots = [SpotCandidate("hall", 2.0), SpotCandidate("sill", 9.0), SpotCandidate("desk", 4.5)]
    r = compare_spots(spots, LightClass.bright_indirect)  # survival 2, good growth 5
    assert [s.key for s in r.ranked] == ["sill", "desk", "hall"]
    assert r.brightest is not None and r.brightest.key == "sill"
    assert r.any_reaches_survival and r.any_reaches_good_growth
    r = compare_spots(spots[:1] + spots[2:], LightClass.bright_indirect)
    assert r.any_reaches_survival and not r.any_reaches_good_growth


def test_nothing_reaches_survival_is_said_so() -> None:
    r = compare_spots(
        [SpotCandidate("a", 0.2), SpotCandidate("b", 0.4)], LightClass.some_direct_sun
    )
    assert not r.any_reaches_survival and not r.any_reaches_good_growth
    assert r.brightest is not None and r.brightest.key == "b"  # still the brightest of them
    assert compare_spots([], LightClass.medium).brightest is None

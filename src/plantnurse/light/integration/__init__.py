"""Light integration (T15): hourly radiation to the light a plant receives over time. Pure functions
over plain data; storage and scheduling belong to the `weather` package."""

from __future__ import annotations

from typing import TYPE_CHECKING

from plantnurse.light.integration.constants import (
    INTEGRATION_VERSION,
    constants_fingerprint,
    model_key,
)
from plantnurse.light.integration.daily import (
    DayResult,
    GeometryInterval,
    MonthMeans,
    SubstepLight,
    daily_light,
    monthly_from_days,
    monthly_light,
    substep_light,
)
from plantnurse.light.integration.points import (
    MonthBin,
    PointMonths,
    build_month_bins,
    evaluate_points,
    month_bins_from_substeps,
)
from plantnurse.light.integration.radiation import (
    HourInput,
    SubstepRadiation,
    renormalise,
    sky_split,
    substep_radiation,
)
from plantnurse.light.integration.verdict import (
    GrowingSeason,
    Scorch,
    SpotCandidate,
    SpotRanking,
    Verdict,
    VerdictReason,
    brightest_months,
    class_thresholds,
    compare_spots,
    exceedance_at,
    growing_season,
    scorch,
    verdict,
)

if TYPE_CHECKING:
    from plantnurse.container import Container

__all__ = [
    "INTEGRATION_VERSION",
    "DayResult",
    "GeometryInterval",
    "GrowingSeason",
    "HourInput",
    "MonthBin",
    "MonthMeans",
    "PointMonths",
    "Scorch",
    "SpotCandidate",
    "SpotRanking",
    "SubstepLight",
    "SubstepRadiation",
    "Verdict",
    "VerdictReason",
    "brightest_months",
    "build_month_bins",
    "class_thresholds",
    "compare_spots",
    "constants_fingerprint",
    "daily_light",
    "evaluate_points",
    "exceedance_at",
    "growing_season",
    "model_key",
    "month_bins_from_substeps",
    "monthly_from_days",
    "monthly_light",
    "register",
    "renormalise",
    "scorch",
    "sky_split",
    "substep_light",
    "substep_radiation",
    "verdict",
]


def register(container: Container) -> None:
    """Registers nothing: a pure library. T11's `light.register` calls it."""

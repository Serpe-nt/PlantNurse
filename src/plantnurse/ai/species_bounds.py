"""Sanity bounds of a generated species profile (ai-routes.md SpeciesKnowledge rule 5).

Every number below is a STARTING VALUE, marked as one and listed in the T21 report. A model value outside
its bound is rejected (never clamped) and replaced by the seed-derived or generic value.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from plantnurse.domain.enums import WateringSensitivity

# --- starting values: inclusive bounds ------------------------------------------------------------
BASE_INTERVAL_DAYS: Final = (2, 60)  # starting value: days between waterings, both seasons
MIN_TEMPERATURE_C: Final = (-20.0, 20.0)  # starting value: lowest temperature the plant tolerates
MAX_TEMPERATURE_C: Final = (15.0, 45.0)  # starting value: highest temperature the plant tolerates
FEEDING_INTERVAL_DAYS: Final = (7, 120)  # starting value
REPOT_INTERVAL_MONTHS: Final = (6, 60)  # starting value
MONTHS: Final = (1, 12)  # calendar months of feeding_months and dormancy_months

# --- starting values: the replacement when a field is rejected --------------------------------------
GENERIC_BASE_INTERVALS: Final = (8, 12)  # starting value: (growing, rest), the generic profile
GENERIC_TEMPERATURES_C: Final = (10.0, 30.0)  # starting value: (minimum, maximum)
GENERIC_FEEDING_INTERVAL_DAYS: Final = 30  # starting value
GENERIC_REPOT_INTERVAL_MONTHS: Final = 24  # starting value
GENERIC_FEEDING_MONTHS: Final = (4, 5, 6, 7, 8, 9)  # starting value

# starting values: (growing, rest) days between waterings by watering class, used instead of the generic
# pair when a seed row names the class (a rejected interval, and the seed fallback profile)
CLASS_BASE_INTERVALS: Final[Mapping[WateringSensitivity, tuple[int, int]]] = MappingProxyType(
    {
        WateringSensitivity.moisture_loving: (5, 8),
        WateringSensitivity.average: GENERIC_BASE_INTERVALS,
        WateringSensitivity.drought_tolerant: (14, 30),
    }
)

# starting value: characters of the current profile JSON sent (fenced, model-written) on a regeneration
CURRENT_PROFILE_FENCE_CAP: Final = 8_000


def within(value: float, bounds: tuple[int, int] | tuple[float, float]) -> bool:
    return bounds[0] <= value <= bounds[1]

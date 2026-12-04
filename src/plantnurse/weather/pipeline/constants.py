"""Constants of the light pipeline (T27). One module, one note per value; all are starting values.

Physics constants live in `plantnurse.light` and `plantnurse.light.integration`; shared thresholds
come from `plantnurse.config.DEFAULTS`. This module holds only what the pipeline itself decides.
"""

from __future__ import annotations

from datetime import time
from typing import Final

from plantnurse.domain import presets
from plantnurse.weather import constants as weather_constants

# --- heatmap candidate spots (light-weather.md 3.7) --------------------------------------------
HEATMAP_GRID_M: Final = 0.25  # grid cell of the wall band, and the spacing of sill spots
HEATMAP_BAND_M: Final = 0.75  # a grid centre within this of a wall is a candidate
HEATMAP_HEIGHTS_M: Final = (0.3, 0.8, 1.2)  # canopy heights of band and plant spots
SILL_SPOT_INSET_M: Final = 0.15  # a sill spot sits this far inside the inner face
SILL_SPOT_ABOVE_SILL_M: Final = 0.2  # canopy height of a sill spot above the sill
SPOT_ROUND_DECIMALS: Final = 4  # spot coordinates are stored to 0.1 mm

# --- verdicts and comparison ---------------------------------------------------------------
BRIGHTEST_MARGIN: Final = (
    1.10  # the current spot is "the brightest" unless one is this much brighter
)
RECENT_DAYS_MAX: Final = 31  # most stored days `recent_light` returns
MONTHS_IN_OUTLOOK: Final = 12  # months the outlook looks ahead, the current one included

# --- daily light ---------------------------------------------------------------------------
YESTERDAY_LOOKBACK_DAYS: Final = 5  # `compute_yesterday` fills gaps back this many days
YESTERDAY_AT: Final = time(5, 30)  # household-local time of the `light.yesterday` job
INTERVAL_PAD_DAYS: Final = (
    2  # geometry intervals reach this far past the day, never to the ends of time
)

# --- spot evaluation -----------------------------------------------------------------------
EVALUATE_SPOT_DAY: Final = 21  # day of the month a spot is evaluated on when none is given

# --- caches (in-process; the database is the cache of record) ------------------------------
TABLE_CACHE_SIZE: Final = 24  # decoded plant and room tables kept in memory
HEATMAP_CACHE_SIZE: Final = 8  # decoded heatmap results kept in memory
ARCHIVE_YEARS: Final = (
    weather_constants.ARCHIVE_YEARS
)  # complete years that make an archive complete
CANOPY_WIDTH_DEFAULT_M: Final = (
    presets.DEFAULT_CANOPY_WIDTH_M
)  # when a placement has no width: an estimate

# --- job names (light-weather.md, Jobs) ----------------------------------------------------
YESTERDAY_JOB: Final = "light.yesterday"
HEATMAP_JOB: Final = "light.heatmaps"

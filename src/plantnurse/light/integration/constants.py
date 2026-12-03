"""Constants of the light integration (T15). One module, one note per value; all are starting values.

A change to any value here bumps INTEGRATION_VERSION; a change to a formula bumps
plantnurse.light.MODEL_VERSION. tests/light/integration/test_constants.py pins a fingerprint of these
values, so a forgotten bump fails. The class thresholds and the very-bright factor are shared numbers
and are read from `plantnurse.config.DEFAULTS` (contract light-weather.md 3.4), not repeated here.
"""

from __future__ import annotations

import hashlib
import json
from typing import Final

from plantnurse.light import constants as geometry

INTEGRATION_VERSION: Final = "1"  # bump when any value below changes

# --- radiation -------------------------------------------------------------------------------
# umol/J for direct sunlight (starting value)
PHOTON_PER_JOULE_BEAM: Final = 2.0
# umol/J for sky light; the circumsolar share keeps it (starting value)
PHOTON_PER_JOULE_DIFFUSE: Final = 2.35
# below this apparent elevation the anisotropy index is 0 (starting value)
ANISOTROPY_MIN_ELEVATION_DEG: Final = 5.0
# a sub-step counts as direct sun at or above this renormalised DNI, W/m2 (starting value)
SUN_HOUR_DNI_WM2: Final = 120.0

# --- exceedance and scorch -------------------------------------------------------------------
# level-plane beam thresholds, umol/m2/s; all three are always reported (starting values)
EXCEEDANCE_THRESHOLDS_UMOL: Final = (300.0, 500.0, 800.0)
# scorch threshold by direct-sun tolerance; high is never flagged (starting values)
SCORCH_THRESHOLD_UMOL: Final = {"none": 300.0, "low": 500.0, "medium": 800.0}
# intensity: exceedance hours per day at the threshold needed to flag (starting value)
SCORCH_MIN_EXCEEDANCE_H: Final = 1.0
# a move this many days ago or fewer is a step change (starting value)
SCORCH_MOVE_WINDOW_DAYS: Final = 21
# spring rise: last month's exceedance hours per day are below this (starting value)
SCORCH_SPRING_PREVIOUS_MAX_H: Final = 0.5

# --- verdict ---------------------------------------------------------------------------------
# the verdict looks at this many brightest months (starting value)
GROWING_SEASON_MONTHS: Final = 6

# --- vectorised evaluation -------------------------------------------------------------------
# month bins split a sun cell by beam flux in this many steps per doubling, about 19 percent each
FLUX_CLASSES_PER_OCTAVE: Final = 4
# points evaluated together; only keeps the working arrays small, never changes a result
POINT_CHUNK: Final = 96


def model_key() -> str:
    """Key of daily, monthly and heatmap results: the T11 model key plus the integration version."""
    return f"{geometry.model_key()}.i{INTEGRATION_VERSION}"


def constants_fingerprint() -> str:
    """SHA-256 over every upper-case value of this module except the version."""
    values = {
        k: v for k, v in sorted(globals().items()) if k.isupper() and k != "INTEGRATION_VERSION"
    }
    text = json.dumps(values, sort_keys=True, separators=(",", ":"), default=repr)
    return hashlib.sha256(text.encode()).hexdigest()

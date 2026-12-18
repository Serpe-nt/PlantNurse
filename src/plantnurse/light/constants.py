"""Constants of the light geometry model (T11). One module, one note per value.

A change to any value here bumps CONSTANTS_VERSION; a change to a formula bumps MODEL_VERSION.
tests/light/test_tables_keys.py pins a fingerprint of these values, so a forgotten bump fails.
"""

from __future__ import annotations

import hashlib
import json
from enum import Enum
from typing import Any, Final

from plantnurse.domain import presets
from plantnurse.domain.enums import GlazingPreset, Railing, WallReflectance

MODEL_VERSION: Final = "2"  # bump when a formula changes (2: canopy mm rounding)
CONSTANTS_VERSION: Final = "1"  # bump when any value below changes

# --- sub-steps -------------------------------------------------------------------------------
SUBSTEP_MINUTES: Final = 5  # an hourly value stamped t covers (t - 1 h, t] in 5-minute sub-steps
SUBSTEPS_PER_HOUR: Final = 12  # 60 / SUBSTEP_MINUTES

# --- glazing ---------------------------------------------------------------------------------
GLAZING_TAU_N: Final = {
    g.value: v for g, v in presets.GLAZING_TRANSMITTANCE.items()
}  # visible, normal incidence
GLAZING_PANES: Final = {  # panes per preset; IAM is raised to this power
    GlazingPreset.single.value: 1,
    GlazingPreset.double.value: 2,
    GlazingPreset.low_e_double.value: 2,
    GlazingPreset.triple.value: 3,
    GlazingPreset.unglazed.value: 0,
}
IAM_REFRACTIVE_INDEX: Final = 1.526  # pvlib.iam.physical n, one glass pane
IAM_EXTINCTION_K: Final = 4.0  # pvlib.iam.physical K (1/m)
IAM_THICKNESS_L: Final = 0.002  # pvlib.iam.physical L (m)
DIFFUSE_TRANSMITTANCE_FACTOR: Final = 0.9  # diffuse = this x tau_n x glazed fraction x maintenance
GLAZED_FRACTION_DEFAULT: Final = (
    presets.WINDOW_GLAZED_FRACTION
)  # share of the opening that is glass
MAINTENANCE_FACTOR: Final = 0.9  # dirt and ageing on the glass (not applied to an unglazed opening)
REVEAL_DEPTH_DEFAULT_M: Final = presets.WINDOW_REVEAL_DEPTH_M  # wall thickness around a window

# --- room surfaces ---------------------------------------------------------------------------
WALL_REFLECTANCE: Final = {w.value: v for w, v in presets.WALL_REFLECTANCE.items()}  # by preset
WALL_REFLECTANCE_DEFAULT: Final = WallReflectance.medium.value  # preset used when none is given
CEILING_REFLECTANCE: Final = 0.7  # diffuse reflectance of the ceiling
FLOOR_REFLECTANCE: Final = 0.3  # diffuse reflectance of the floor
WINDOW_OPENING_REFLECTANCE: Final = 0.1  # starting value: what the room sees of a window opening

# --- sampling --------------------------------------------------------------------------------
VIEW_GRID_CELLS: Final = 40  # cells per axis on each side of the horizon (brief: at least 20)
VIEW_MIN_DISTANCE_M: Final = 1e-3  # receiver distance from the window plane is clamped to this
VIEW_ON_WALL_M: Final = 1e-6  # a receiver closer than this to the wall plane sees no window
OVERHANG_Z_SAMPLES: Final = 64  # vertical samples when integrating the overhang shadow area
OVERHANG_SIDE_MARGIN_M: Final = (
    0.0  # overhang reaches this far past each window side (contract: none)
)
DIFFUSE_DIRECTION_STEP_DEG: Final = (
    2.0  # hemisphere grid of the room's entering sky and ground areas
)
SUN_GRID_AZIMUTH_CELLS: Final = 360  # 1 degree cells, azimuth 0-359
SUN_GRID_ELEVATION_CELLS: Final = 90  # 1 degree cells, elevation 0-90
BEAM_EPS: Final = 1e-9  # tolerance on window-edge tests and the outward-normal component

# --- canopy ----------------------------------------------------------------------------------
CANOPY_ONE_SAMPLE_BELOW_M: Final = 0.3  # narrower canopies are one point
CANOPY_THREE_SAMPLES_BELOW_M: Final = 0.6  # narrower: three points; this wide or more: five
CANOPY_SPREAD_DIVISOR: Final = 3.0  # outer samples sit at +/- width / this from the centre

# --- outdoor ---------------------------------------------------------------------------------
OUTDOOR_QUADRATURE_STEP_DEG: Final = (
    1.0  # hemisphere quadrature step (the brief asks 1 degree or finer)
)
OUTDOOR_BUILDING_MASK_DEG: Final = 90.0  # horizon elevation behind the building
OUTDOOR_POINT_DISTANCE_M: Final = presets.OUTDOOR_FIRST_PLACEMENT_Y_M  # from the wall
OUTDOOR_CANOPY_HEIGHT_M: Final = presets.OUTDOOR_FIRST_PLACEMENT_CANOPY_M  # above the balcony floor
OUTDOOR_SLAB_ABOVE_FLOOR_M: Final = presets.OUTDOOR_SLAB_HEIGHT_M  # slab underside above the floor
OUTDOOR_SLAB_DEPTH_M: Final = presets.OUTDOOR_SLAB_DEPTH_M  # slab reach out from the wall
OUTDOOR_RAILING_DISTANCE_M: Final = presets.OUTDOOR_RAILING_DISTANCE_M  # railing from the wall
OUTDOOR_RAILING_TOP_ABOVE_FLOOR_M: Final = presets.OUTDOOR_RAILING_HEIGHT_M  # railing top height
OUTDOOR_RAILING_TRANSMITTANCE: Final = {
    r.value: v for r, v in presets.RAILING_TRANSMITTANCE.items()
}
OUTDOOR_NO_RAILING: Final = Railing.none.value  # the answer "no railing"
OUTDOOR_COMPASS8_AZIMUTH: Final = {c.value: v for c, v in presets.COMPASS8_AZIMUTH.items()}


def model_key() -> str:
    """The model part of every table key: formula version plus constants version."""
    return f"m{MODEL_VERSION}.c{CONSTANTS_VERSION}"


def _plain(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {
            str(_plain(k)): _plain(v)
            for k, v in sorted(value.items(), key=lambda kv: str(_plain(kv[0])))
        }
    if isinstance(value, (tuple, list)):
        return [_plain(v) for v in value]
    if isinstance(value, float):
        return repr(value)
    return value


def constants_fingerprint() -> str:
    """SHA-256 over every upper-case value of this module except the two versions."""
    values = {
        k: v
        for k, v in sorted(globals().items())
        if k.isupper() and k not in ("MODEL_VERSION", "CONSTANTS_VERSION")
    }
    text = json.dumps(_plain(values), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()

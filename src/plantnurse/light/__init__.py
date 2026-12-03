"""Light geometry (T11): a pure library. Frame, windows, visibility, glazing, view factors, room
reflection, tables, the outdoor point. Imported by the `weather` package only."""

from __future__ import annotations

import importlib
import importlib.util
from typing import TYPE_CHECKING

from plantnurse.light.constants import (
    CONSTANTS_VERSION,
    MODEL_VERSION,
    constants_fingerprint,
    model_key,
)
from plantnurse.light.frame import (
    Overhang,
    PlantPosition,
    Room,
    Window,
    make_room,
    window_from_spec,
)
from plantnurse.light.glazing import beam_transmittance, diffuse_transmittance, iam
from plantnurse.light.keys import plant_hash, room_hash, table_key
from plantnurse.light.outdoor import (
    OutdoorPoint,
    OutdoorRailing,
    OutdoorSlab,
    build_outdoor_table,
    outdoor_hash,
    outdoor_point_from_answers,
    outdoor_visibility,
)
from plantnurse.light.reflection import SplitFlux, split_flux_coefficients
from plantnurse.light.solar import (
    Location,
    SunPositions,
    solar_positions,
    substep_times,
    sun_positions_for_hours,
)
from plantnurse.light.tables import (
    Plane,
    PlantTable,
    PointIrradiance,
    RoomTable,
    build_plant_table,
    build_room_table,
    canopy_samples,
    point_irradiance,
)
from plantnurse.light.viewfactor import diffuse_areas, window_view_factors
from plantnurse.light.visibility import beam_visible, lit_areas, opening_lit_fraction

if TYPE_CHECKING:
    from plantnurse.container import Container

__all__ = [
    "CONSTANTS_VERSION",
    "MODEL_VERSION",
    "Location",
    "OutdoorPoint",
    "OutdoorRailing",
    "OutdoorSlab",
    "Overhang",
    "Plane",
    "PlantPosition",
    "PlantTable",
    "PointIrradiance",
    "Room",
    "RoomTable",
    "SplitFlux",
    "SunPositions",
    "Window",
    "beam_transmittance",
    "beam_visible",
    "build_outdoor_table",
    "build_plant_table",
    "build_room_table",
    "canopy_samples",
    "constants_fingerprint",
    "diffuse_areas",
    "diffuse_transmittance",
    "iam",
    "lit_areas",
    "make_room",
    "model_key",
    "opening_lit_fraction",
    "outdoor_hash",
    "outdoor_point_from_answers",
    "outdoor_visibility",
    "plant_hash",
    "point_irradiance",
    "register",
    "room_hash",
    "solar_positions",
    "split_flux_coefficients",
    "substep_times",
    "sun_positions_for_hours",
    "table_key",
    "window_from_spec",
    "window_view_factors",
]

INTEGRATION = "plantnurse.light.integration"


def register(container: Container) -> None:
    """Registers nothing of its own; discovers the optional `light.integration` (app.md 2.4)."""
    if importlib.util.find_spec(INTEGRATION) is not None:
        importlib.import_module(INTEGRATION).register(container)

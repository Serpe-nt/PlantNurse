"""A plant's outdoor point from its room and placement, and whether the beam reaches it (pure)."""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from plantnurse.domain.enums import Railing
from plantnurse.domain.services import Placement, Room
from plantnurse.light import constants as light_constants
from plantnurse.light.outdoor import (
    OutdoorPoint,
    OutdoorRailing,
    OutdoorSlab,
    building_mask,
    outdoor_visibility,
)


def outdoor_point_of(room: Room, placement: Placement) -> OutdoorPoint | None:
    """The point T11 evaluates (light-weather.md section 2.8). None when the room is not outdoor or
    the plant has no position: the caller then assumes the beam reaches it."""
    setup = room.outdoor
    if setup is None or placement.y_m is None:
        return None
    canopy = placement.canopy_height_m
    # A slab plane at or below the canopy never shades the plant (section 2.8: a plane at z = slab_height).
    slab = (
        OutdoorSlab(setup.slab_height_m - canopy, setup.slab_depth_m)
        if setup.slab_above and setup.slab_height_m > canopy
        else None
    )
    railing = (
        None
        if setup.railing is Railing.none
        else OutdoorRailing(
            setup.railing_distance_m,
            setup.railing_height_m - canopy,
            light_constants.OUTDOOR_RAILING_TRANSMITTANCE[setup.railing.value],
        )
    )
    return OutdoorPoint(
        facing_deg=room.rotation_deg,
        horizon_deg=building_mask(room.rotation_deg),
        distance_m=placement.y_m,
        canopy_height_m=canopy,
        slab=slab,
        railing=railing,
    )


def beam_reaches(
    point: OutdoorPoint | None,
    azimuth_deg: NDArray[np.float64],
    apparent_elevation_deg: NDArray[np.float64],
) -> bool:
    """True when at one or more of the sub-step sun positions the sun is up and its beam reaches
    the point (a beam through a railing with transmittance above 0 counts). Without a point the
    geometry is unknown and counts as open: only the sun being up is required."""
    up = apparent_elevation_deg > 0.0
    if point is None:
        return bool(up.any())
    visible = outdoor_visibility(point, azimuth_deg, apparent_elevation_deg)
    return bool(((visible > 0.0) & up).any())

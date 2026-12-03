"""Hand-built tables and sub-step radiation for tests that need exact numbers."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

import numpy as np

from plantnurse.light import PlantTable, SunPositions
from plantnurse.light.integration import HourInput, SubstepRadiation, substep_radiation


def synth_plant(
    cells: Iterable[tuple[int, int, int, float]] = (),
    samples: int = 1,
    sky: float = 0.0,
    ground: float = 0.0,
    name: str = "synthetic",
    rotation_deg: float = 0.0,
    tilt: tuple[float, float, float] = (0.0, 0.0, 1.0),
) -> PlantTable:
    """A plant table whose beam values are given as (sample, azimuth cell, elevation cell, value)."""
    direct = np.zeros((samples, 360, 90), dtype=np.float16)
    for s, i, j, v in cells:
        direct[s, i, j] = v
    return PlantTable(
        geometry_hash=name,
        model_key="test",
        rotation_deg=rotation_deg,
        samples=np.zeros((samples, 3)),
        direct=direct,
        sky=np.full((samples, 2), sky),
        ground=np.full((samples, 2), ground),
        tilt_normal=tilt,
        dominant_window=-1,
    )


def fixed_sun(n_hours: int, az: float, el: float, e0n: float = 1361.0) -> SunPositions:
    shape = (n_hours, 12)
    return SunPositions(
        np.full(shape, az), np.full(shape, el), np.full(shape, el), np.full(shape, e0n)
    )


def fixed_sun_sub(
    ends: list[datetime], az: float, el: float, beam_horizontal: float, dhi: float = 0.0
) -> SubstepRadiation:
    """Sub-step radiation with the sun held at (az, el) for every hour."""
    hours = [HourInput(e, beam_horizontal, dhi, 0.0) for e in ends]
    return substep_radiation(hours, fixed_sun(len(ends), az, el))

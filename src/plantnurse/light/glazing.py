"""Glazing: transmittance of beam and diffuse light through a window's glass."""

from __future__ import annotations

import numpy as np
import pvlib
from numpy.typing import ArrayLike, NDArray

from plantnurse.domain.enums import GlazingPreset
from plantnurse.light import constants as C

Arr = NDArray[np.float64]


def iam(theta_deg: ArrayLike, panes: int = 1) -> Arr:
    """Incidence angle modifier of `panes` panes (pvlib physical model); 0 at 90 degrees."""
    theta = np.asarray(theta_deg, dtype=float)
    if panes == 0:
        return np.ones_like(theta)
    one = pvlib.iam.physical(
        np.clip(theta, 0.0, 90.0),
        n=C.IAM_REFRACTIVE_INDEX,
        K=C.IAM_EXTINCTION_K,
        L=C.IAM_THICKNESS_L,
    )
    out = np.where(theta >= 90.0, 0.0, np.clip(np.asarray(one, dtype=float), 0.0, 1.0))
    return np.asarray(out**panes)


def _static_factors(glazing: GlazingPreset, glazed_fraction: float) -> tuple[float, float]:
    """(tau_n x glazed fraction x maintenance); an unglazed opening is plain air: all three 1."""
    if glazing is GlazingPreset.unglazed:
        return 1.0, 1.0
    return C.GLAZING_TAU_N[glazing.value], glazed_fraction * C.MAINTENANCE_FACTOR


def beam_transmittance(glazing: GlazingPreset, glazed_fraction: float, theta_deg: ArrayLike) -> Arr:
    """tau_n x IAM(theta)^panes x glazed fraction x maintenance factor."""
    tau, rest = _static_factors(glazing, glazed_fraction)
    return np.asarray(tau * rest * iam(theta_deg, C.GLAZING_PANES[glazing.value]))


def diffuse_transmittance(glazing: GlazingPreset, glazed_fraction: float) -> float:
    """0.9 x tau_n x glazed fraction x maintenance factor (1 for an unglazed opening)."""
    if glazing is GlazingPreset.unglazed:
        return 1.0
    tau, rest = _static_factors(glazing, glazed_fraction)
    return C.DIFFUSE_TRANSMITTANCE_FACTOR * tau * rest

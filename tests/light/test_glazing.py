"""Criterion 14: glazing transmittance and the incidence modifier."""

from __future__ import annotations

import numpy as np
import pytest

from plantnurse.domain.enums import GlazingPreset
from plantnurse.light import beam_transmittance, diffuse_transmittance, iam


def test_double_glazing_values() -> None:
    assert float(beam_transmittance(GlazingPreset.double, 0.75, 0.0)) == pytest.approx(
        0.5265, abs=1e-4
    )
    assert diffuse_transmittance(GlazingPreset.double, 0.75) == pytest.approx(0.4739, abs=1e-4)


@pytest.mark.parametrize("panes", [1, 2, 3])
def test_iam_falls_monotonically_to_zero(panes: int) -> None:
    angles = np.linspace(0, 90, 91)
    v = iam(angles, panes)
    assert v[0] == pytest.approx(1.0)
    assert (np.diff(v) <= 1e-12).all()
    assert v[-1] == 0.0


def test_more_panes_transmit_less_at_an_angle_and_unglazed_is_open() -> None:
    one, two = iam(70.0, 1), iam(70.0, 2)
    assert two == pytest.approx(one**2)
    assert float(beam_transmittance(GlazingPreset.unglazed, 0.4, 60.0)) == 1.0
    assert diffuse_transmittance(GlazingPreset.unglazed, 0.4) == 1.0
    for g, tau in [("single", 0.88), ("low_e_double", 0.70), ("triple", 0.62)]:
        got = float(beam_transmittance(GlazingPreset(g), 0.75, 0.0))
        assert got == pytest.approx(tau * 0.75 * 0.9)

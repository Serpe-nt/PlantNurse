"""Every standing risk kind has a card label."""

from __future__ import annotations

from plantnurse.domain.enums import StandingRiskKind
from plantnurse.render import theme
from plantnurse.render.card import build_plant_card
from tests.render import factories as f


def test_risk_label_covers_every_kind() -> None:
    assert set(theme.RISK_LABEL) == set(StandingRiskKind)


def test_card_shows_the_outgrown_pot_label() -> None:
    spec = build_plant_card(f.card(risks=(StandingRiskKind.outgrown_pot,)))
    assert "Outgrown pot" in [t.text for t in spec.texts]
    assert spec.problems() == []

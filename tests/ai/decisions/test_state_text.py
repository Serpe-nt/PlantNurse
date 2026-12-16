"""state_text leaves humidity_need out: chore planning reads it, the advisor never sees it."""

from __future__ import annotations

import pytest

from plantnurse.ai.decision import state_text
from plantnurse.domain.enums import HumidityNeed
from plantnurse.domain.ids import PlantId
from tests.fakes.factories_edges import evaluation_state


@pytest.mark.parametrize("need", [None, *HumidityNeed])
def test_humidity_need_does_not_change_the_state_text(need: HumidityNeed | None) -> None:
    base = evaluation_state(PlantId(1))
    state = base.model_copy(update={"humidity_need": need})
    assert state_text(state) == state_text(base.model_copy(update={"humidity_need": None}))
    assert "humidity_need" not in state_text(state)

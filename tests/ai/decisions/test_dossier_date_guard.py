"""R7: a volatile value that reaches the dossier never escapes the protocol methods: the route's non-model path
is taken, no request is made and no ai_calls row is written."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from plantnurse.domain.ai import AdvisorFailure
from plantnurse.domain.enums import ComparisonOutcome, ViewType
from tests.ai.conftest import call_rows
from tests.ai.decisions.conftest import Rig


@pytest.fixture(autouse=True)
def dated_dossier(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("plantnurse.ai.dossier.fit", lambda inputs: "Watered on 2026-12-03.")


async def test_advise_with_a_dated_dossier_is_a_failure_without_a_request(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    result = await rig.advisor.advise(await rig.evaluation_state(plant))
    assert isinstance(result, AdvisorFailure) and result.reason == "invalid_output"
    assert rig.fake.requests == [] and await call_rows(rig.db) == []


async def test_compare_with_a_dated_dossier_is_inconclusive_without_a_request(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    earlier: Any = await rig.photo(plant, ViewType.whole_plant)
    rig.clock.advance(timedelta(minutes=5))
    later: Any = await rig.photo(plant, ViewType.whole_plant)
    result = await rig.comparer.compare(plant, later, earlier)
    assert result.outcome is ComparisonOutcome.inconclusive
    assert result.inconclusive_reason == "invalid_output"
    assert rig.fake.requests == [] and await call_rows(rig.db) == []
    assert await rig.analysis_count() == 0

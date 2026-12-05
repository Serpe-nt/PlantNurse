"""R7: a volatile value that reaches the dossier never escapes diagnose or the rescue routes: the non-model path is
taken, no request is made and no ai_calls row is written."""

from __future__ import annotations

import pytest

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.ai import DiagnosisRequest, DiagnosisUnavailable, RescueUnavailable
from plantnurse.domain.enums import SecondOpinionReason
from plantnurse.domain.ids import ProtocolId
from tests.ai.conftest import call_rows
from tests.ai.diagnosis.conftest import Rig
from tests.fakes.ai_routes import HELPER


@pytest.fixture(autouse=True)
def dated_dossier(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("plantnurse.ai.dossier.fit", lambda inputs: "Watered on 2026-12-03.")


async def test_diagnose_with_a_dated_dossier_is_unavailable_without_a_request(rig: Rig) -> None:
    plant = await rig.plant()
    result = await rig.intelligence.diagnose(DiagnosisRequest(plant_id=plant), HELPER)
    assert isinstance(result, DiagnosisUnavailable) and result.reason == "invalid_output"
    assert rig.fake.requests == [] and await call_rows(rig.db) == []
    assert await rig.analysis_count() == 0


async def test_rescue_plan_with_a_dated_dossier_is_unavailable_without_a_request(rig: Rig) -> None:
    plant = await rig.plant()
    result = await rig.intelligence.rescue_plan(plant, ProtocolId(1), SYSTEM)
    assert isinstance(result, RescueUnavailable) and result.reason == "invalid_output"
    assert rig.fake.requests == [] and await call_rows(rig.db) == []


async def test_second_opinion_with_a_dated_dossier_is_unavailable_without_a_request(
    rig: Rig,
) -> None:
    plant = await rig.plant()
    result = await rig.intelligence.second_opinion(plant, SecondOpinionReason.admin_request, SYSTEM)
    assert isinstance(result, RescueUnavailable) and result.reason == "invalid_output"
    assert rig.fake.requests == [] and await call_rows(rig.db) == []

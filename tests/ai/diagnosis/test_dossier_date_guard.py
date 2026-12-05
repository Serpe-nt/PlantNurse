"""R7: a volatile value that reaches the dossier never escapes diagnose or the rescue routes: the non-model path is
taken, no request is made and no ai_calls row is written."""

from __future__ import annotations

import pytest

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.ai import (
    DiagnosisRequest,
    DiagnosisUnavailable,
    RescuePlanResult,
    RescueUnavailable,
    SecondOpinionResult,
)
from plantnurse.domain.enums import PlanKind, SecondOpinionReason
from plantnurse.domain.errors import NotAvailable, NotFound
from plantnurse.domain.ids import PlantId, ProtocolId
from tests.ai.conftest import call_rows
from tests.ai.diagnosis.conftest import Rig
from tests.fakes.ai_routes import HELPER
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import rescue_output, second_opinion_output

DATED = "Watered on 2026-12-03."


@pytest.fixture
def dated_dossier(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("plantnurse.ai.dossier.fit", lambda inputs: DATED)


@pytest.mark.usefixtures("dated_dossier")
async def test_diagnose_with_a_dated_dossier_is_unavailable_without_a_request(rig: Rig) -> None:
    plant = await rig.plant()
    result = await rig.intelligence.diagnose(DiagnosisRequest(plant_id=plant), HELPER)
    assert isinstance(result, DiagnosisUnavailable) and result.reason == "invalid_output"
    assert rig.fake.requests == [] and await call_rows(rig.db) == []
    assert await rig.analysis_count() == 0


@pytest.mark.usefixtures("dated_dossier")
async def test_rescue_plan_with_a_dated_dossier_is_unavailable_without_a_request(rig: Rig) -> None:
    plant = await rig.plant()
    result = await rig.intelligence.rescue_plan(plant, ProtocolId(1), SYSTEM)
    assert isinstance(result, RescueUnavailable) and result.reason == "invalid_output"
    assert rig.fake.requests == [] and await call_rows(rig.db) == []


@pytest.mark.usefixtures("dated_dossier")
async def test_second_opinion_with_a_dated_dossier_is_unavailable_without_a_request(
    rig: Rig,
) -> None:
    plant = await rig.plant()
    result = await rig.intelligence.second_opinion(plant, SecondOpinionReason.admin_request, SYSTEM)
    assert isinstance(result, RescueUnavailable) and result.reason == "invalid_output"
    assert rig.fake.requests == [] and await call_rows(rig.db) == []


async def test_a_refused_rebuild_after_the_rescue_plan_keeps_the_recorded_plan(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    plant = await rig.plant()
    await rig.intelligence.dossier_text(plant)  # stored, so the call's own ensure needs no rebuild
    monkeypatch.setattr("plantnurse.ai.dossier.fit", lambda inputs: DATED)
    rig.fake.script("rescue_plan", ok(rescue_output()))
    with caplog.at_level("ERROR"):
        result = await rig.intelligence.rescue_plan(plant, ProtocolId(1), SYSTEM)
    assert isinstance(result, RescuePlanResult) and result.health_log_id is not None
    assert len(await rig.services.health.plans(plant, kinds=(PlanKind.rescue,))) == 1
    assert "dossier rebuild refused after a plan" in caplog.text and "2026" not in caplog.text


async def test_a_refused_rebuild_after_a_revised_second_opinion_keeps_the_recorded_opinion(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    plant = await rig.plant()
    await rig.intelligence.dossier_text(plant)
    monkeypatch.setattr("plantnurse.ai.dossier.fit", lambda inputs: DATED)
    scripted = second_opinion_output(True)
    revised = scripted.model_copy(
        update={
            "opinion": scripted.opinion.model_copy(update={"revised_plan": rescue_output().plan})
        }
    )
    rig.fake.script("rescue_plan", ok(revised))
    result = await rig.intelligence.second_opinion(plant, SecondOpinionReason.admin_request, SYSTEM)
    assert isinstance(result, SecondOpinionResult) and result.health_log_id is not None
    assert len(await rig.services.health.plans(plant, kinds=(PlanKind.second_opinion,))) == 1


async def test_dossier_text_returns_the_stored_dossier_when_the_rebuild_is_refused(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    plant = await rig.plant()
    stored = await rig.intelligence.dossier_text(plant)
    await rig.services.notes.add(rig.admin, plant, "a new note", source="card")  # inputs change
    monkeypatch.setattr("plantnurse.ai.dossier.fit", lambda inputs: DATED)
    with caplog.at_level("ERROR"):
        again = await rig.intelligence.dossier_text(plant)
    assert (again.text, again.text_hash) == (stored.text, stored.text_hash)
    assert "dossier rebuild refused" in caplog.text and "2026" not in caplog.text
    assert rig.fake.requests == []


@pytest.mark.usefixtures("dated_dossier")
async def test_dossier_text_without_a_stored_dossier_is_not_available_when_refused(
    rig: Rig,
) -> None:
    plant = await rig.plant()
    with pytest.raises(NotAvailable):
        await rig.intelligence.dossier_text(plant)
    with pytest.raises(NotFound):  # an unknown plant stays NotFound
        await rig.intelligence.dossier_text(PlantId(999_999))

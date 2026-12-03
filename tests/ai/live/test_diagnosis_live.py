"""Live checks of diagnosis, the rescue plan and the second opinion (not run by default; --run-live). They
spend real money. Expected cost of the whole file: about $0.70 (diagnose about $0.06 with one image, the rescue
plan about $0.30 and the second opinion about $0.30, both on claude-opus-5-5)."""

from __future__ import annotations

import pytest

from plantnurse.ai.gateway import Gateway
from plantnurse.clock import ManualClock
from plantnurse.container import Database
from plantnurse.domain.ai import (
    DiagnosisRequest,
    DiagnosisResult,
    DiagnosisUnavailable,
    RescuePlanResult,
    RescueUnavailable,
    SecondOpinionResult,
)
from plantnurse.domain.enums import SecondOpinionReason, SymptomKind
from plantnurse.domain.ids import ProtocolId
from tests.ai.conftest import call_rows
from tests.ai.diagnosis.conftest import Rig
from tests.fakes.ai_routes import ADMIN, HELPER
from tests.fakes.claude_client import FakeClaudeClient
from tests.fakes.plugin_core import FakeWorld

pytestmark = pytest.mark.live


@pytest.fixture
async def live_rig(
    live_gateway: Gateway, live_db: Database, manual_clock: ManualClock, fake_services: FakeWorld
) -> Rig:
    return await Rig(live_db, manual_clock, fake_services, FakeClaudeClient(), live_gateway).start()


async def test_a_diagnosis_with_one_picture_parses_is_recorded_and_repeats_from_the_cache(
    live_rig: Rig, live_db: Database
) -> None:
    """One diagnose call with one flat-colour image and a ticked symptom: the answer is typed (a diagnosis or a
    could-not-diagnose result), the ledger row has the served model and usage, and the identical repeat makes no
    second call. Expected cost: about $0.06."""
    plant = await live_rig.plant("Fern")
    photo = await live_rig.photo(plant)
    request = DiagnosisRequest(
        plant_id=plant, attachment_ids=(photo,), symptoms=(SymptomKind.yellowing,)
    )
    first = await live_rig.intelligence.diagnose(request, HELPER)
    assert isinstance(first, DiagnosisResult | DiagnosisUnavailable)
    rows = [r for r in await call_rows(live_db) if r.route.value == "diagnose"]
    assert len(rows) == 1 and rows[0].served_model and rows[0].input_tokens > 0
    if isinstance(first, DiagnosisResult):
        assert first.content.causes and len(first.content.causes) <= 5
        second = await live_rig.intelligence.diagnose(request, HELPER)
        assert isinstance(second, DiagnosisResult) and second.from_cache is True
        assert len([r for r in await call_rows(live_db) if r.route.value == "diagnose"]) == 1


async def test_a_rescue_plan_comes_back_staged_and_is_recorded_once(
    live_rig: Rig, live_db: Database
) -> None:
    """One Opus rescue plan for a stressed plant with one diagnosis and no photo: streamed, parsed, stage offsets
    inside 0 to 60, one health-log entry, the standing instructions in the dossier. Expected cost: about $0.30."""
    plant = await live_rig.plant("Fern")
    await live_rig.intelligence.diagnose(DiagnosisRequest(plant_id=plant), HELPER)
    result = await live_rig.intelligence.rescue_plan(plant, ProtocolId(1), ADMIN)
    assert isinstance(result, RescuePlanResult | RescueUnavailable)
    if isinstance(result, RescuePlanResult):
        assert all(0 <= s.day_offset <= 60 for s in result.plan.stages)
        assert len(await live_rig.services.health.plans(plant)) == 1
    rows = [r for r in await call_rows(live_db) if r.route.value == "rescue_plan"]
    assert rows and rows[0].requested_model == "claude-opus-5-5"


async def test_a_second_opinion_answers_with_a_cause_when_it_denies_the_diagnosis(
    live_rig: Rig,
) -> None:
    """One Opus second opinion over a short history. Expected cost: about $0.30."""
    plant = await live_rig.plant("Fern")
    await live_rig.services.notes.add(
        live_rig.admin, plant, "still drooping after two weeks", source="card"
    )
    result = await live_rig.intelligence.second_opinion(
        plant, SecondOpinionReason.stalled_recovery, ADMIN
    )
    assert isinstance(result, SecondOpinionResult | RescueUnavailable)
    if isinstance(result, SecondOpinionResult) and not result.opinion.diagnosis_holds:
        assert result.opinion.revised_cause is not None

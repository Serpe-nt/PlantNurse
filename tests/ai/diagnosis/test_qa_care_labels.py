"""QA A1 bug 1: intake and approximate care reach the model labelled as estimates, in diagnose, the rescue
plan's second opinion and (see tests/ai/decisions/test_qa_a1.py) the weekly review. CLAUDE.md: label estimates."""

from __future__ import annotations

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.ai import DiagnosisRequest, DiagnosisResult, SecondOpinionResult
from plantnurse.domain.enums import CareKind, LastWateringBand, SecondOpinionReason
from plantnurse.domain.ids import PlantId, ProtocolId
from plantnurse.domain.services import CareInput
from tests.ai.diagnosis.conftest import Rig
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import diagnose_output, rescue_output, second_opinion_output


async def seed_care(rig: Rig, plant: PlantId) -> None:
    care = rig.services.care
    await care.log_intake_watering(rig.admin, plant, LastWateringBand.few_days)
    await care.log_care(rig.admin, plant, CareInput(kind=CareKind.feed, approximate=True))
    await care.log_care(rig.admin, plant, CareInput(kind=CareKind.water, amount_ml=200))


def assert_labelled(lines: list[str]) -> None:
    assert any(x.endswith(" water (reported at intake, approximate)") for x in lines), lines
    assert any(x.endswith(" feed (approximate)") for x in lines), lines
    assert any(x.endswith(" water, 200 ml") for x in lines), lines  # a plain entry stays plain


async def test_diagnose_flags_intake_and_approximate_care(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    await seed_care(rig, plant)
    rig.fake.script("diagnose", ok(diagnose_output()))
    result = await rig.intelligence.diagnose(DiagnosisRequest(plant_id=plant), SYSTEM)
    assert isinstance(result, DiagnosisResult)
    text = rig.fake.requests[-1].body["messages"][0]["content"][-1]["text"]
    care = text.split("Care in the last 14 days:\n", 1)[1].split("\nReadings in", 1)[0]
    assert_labelled(care.splitlines())


async def test_second_opinion_flags_intake_and_approximate_care(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("rescue_plan", ok(rescue_output()))
    await rig.intelligence.rescue_plan(plant, ProtocolId(1), SYSTEM)
    await seed_care(rig, plant)
    rig.fake.script("rescue_plan", ok(second_opinion_output(True)))
    result = await rig.intelligence.second_opinion(
        plant, SecondOpinionReason.stalled_recovery, SYSTEM
    )
    assert isinstance(result, SecondOpinionResult)
    text = rig.fake.requests[-1].body["messages"][0]["content"][-1]["text"]
    care = text.split("Care:\n", 1)[1].split("\nThe plan that stalled", 1)[0]
    assert_labelled(care.splitlines())

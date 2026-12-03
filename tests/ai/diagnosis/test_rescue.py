"""Acceptance 1, 2, 5 and 6: the rescue plan and the second opinion on the Opus route."""

from __future__ import annotations

import base64
from typing import Any

import pytest

from plantnurse.domain.actor import STRANGER, SYSTEM
from plantnurse.domain.ai import (
    DiagnosisRequest,
    DiagnosisResult,
    RescueOutput,
    RescuePlanResult,
    RescueUnavailable,
    SecondOpinionOutput,
    SecondOpinionResult,
)
from plantnurse.domain.enums import (
    DiagnosisAction,
    IssueKey,
    PhotoSize,
    PlanKind,
    PlantStatus,
    SecondOpinionReason,
)
from plantnurse.domain.errors import NotFound, PermissionDenied
from plantnurse.domain.ids import PlantId, ProtocolId
from plantnurse.domain.services import (
    DiagnosisCause,
    HealthLogEntry,
    PlanStage,
    SecondOpinion,
    StagedPlan,
)
from tests.ai.diagnosis.conftest import Rig
from tests.fakes.ai_routes import ADMIN, HELPER
from tests.fakes.claude_client import fallback, invalid, max_tokens, ok, refusal
from tests.fakes.factories_edges import diagnose_output, rescue_output, second_opinion_output


def markers(node: Any) -> int:
    if isinstance(node, dict):
        return int("cache_control" in node) + sum(markers(v) for v in node.values())
    if isinstance(node, list):
        return sum(markers(v) for v in node)
    return 0


def body_of(rig: Rig) -> dict[str, Any]:
    return rig.fake.requests[-1].body


async def test_the_rescue_request_is_an_opus_one_shot_without_markers(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    photos = [
        await rig.photo(plant, (10, 90, 30)),
        await rig.photo(plant, (60, 20, 80)),
        await rig.photo(plant, (5, 5, 5)),
    ]
    rig.fake.script("diagnose", ok(diagnose_output(IssueKey.overwatering_or_root_rot)))
    from plantnurse.domain.ai import DiagnosisRequest

    await rig.intelligence.diagnose(DiagnosisRequest(plant_id=plant), HELPER)
    rig.fake.script("rescue_plan", ok(rescue_output()))
    result = await rig.intelligence.rescue_plan(plant, ProtocolId(1), SYSTEM)
    assert isinstance(result, RescuePlanResult)
    request = rig.fake.requests[-1]
    body = request.body
    assert request.route == "rescue_plan" and request.surface == "beta.messages.stream"
    assert body["model"] == "claude-opus-5-5" and body["thinking"] == {"type": "adaptive"}
    assert markers(body) == 0 and "cache_control" not in body  # no cache marker anywhere
    assert [m["role"] for m in body["messages"]] == [
        "user",
        "system",
    ]  # no assistant content, G at once
    assert "tools" not in body and "tool_choice" not in body
    user = body["messages"][0]["content"]
    assert [b["type"] for b in user] == ["text", "image", "image", "text"]  # the two latest photos
    assert user[-1]["text"].startswith(
        'INPUT KIND: rescue\nLatest diagnosis: <data label="latest_diagnosis" source="model">'
    )
    latest_two = await rig.services.photos.attachments(plant, limit=2)
    stored = [await rig.services.photos.stored(a.id, PhotoSize.px2576) for a in latest_two]
    assert [base64.b64decode(b["source"]["data"]) for b in user if b["type"] == "image"] == [
        s.data for s in stored
    ]
    assert photos[2] in [a.id for a in latest_two]


async def test_the_plan_is_stored_once_per_episode_with_its_log_entry_and_digest(rig: Rig) -> None:
    plant = await rig.plant()
    scripted = rescue_output()
    rig.fake.script("rescue_plan", ok(scripted))
    first = await rig.intelligence.rescue_plan(plant, ProtocolId(7), ADMIN)
    assert isinstance(first, RescuePlanResult)
    assert first.plan.stages == scripted.plan.stages and first.health_log_id is not None
    (entry,) = await rig.services.health.plans(plant, kinds=(PlanKind.rescue,))
    assert entry.protocol_id == 7 and entry.id == first.health_log_id
    dossier = await rig.intelligence.dossier_text(plant)
    assert scripted.plan.standing_instructions in dossier.text  # the digest entered B, fenced
    assert 'label="standing_instructions" source="model"' in dossier.text
    again = await rig.intelligence.rescue_plan(plant, ProtocolId(7), ADMIN)
    assert isinstance(again, RescuePlanResult)
    assert rig.calls("rescue_plan") == 1 and again.from_cache is True
    assert again.health_log_id == first.health_log_id
    assert len(await rig.services.health.plans(plant)) == 1
    rig.fake.script("rescue_plan", ok(scripted))
    await rig.intelligence.rescue_plan(plant, ProtocolId(8), ADMIN)  # another episode
    assert rig.calls("rescue_plan") == 2


async def test_the_standing_digest_is_capped_at_600_characters_in_b(rig: Rig) -> None:
    plant = await rig.plant()
    long_plan = rescue_output().plan.model_copy(
        update={"standing_instructions": "Keep dry. " * 200}
    )
    rig.fake.script("rescue_plan", ok(RescueOutput(summary="s", plan=long_plan)))
    await rig.intelligence.rescue_plan(plant, ProtocolId(1), SYSTEM)
    text = (await rig.intelligence.dossier_text(plant)).text
    standing = text.split("Standing instructions: ", 1)[1].split("</data>", 1)[0]
    assert len(standing.split('">', 1)[1]) <= 600 and standing.endswith("…")


async def test_the_rescue_clamps_are_counted(rig: Rig) -> None:
    plant = await rig.plant()
    stages = tuple(
        PlanStage(day_offset=d, action=DiagnosisAction.observe, wording="w")
        for d in (70, 1, 2, 3, 4, 5, 6, 7, 8)
    )
    plan = StagedPlan(stages=stages, standing_instructions="Keep dry.")
    rig.fake.script("rescue_plan", ok(RescueOutput(summary="s", plan=plan)))
    result = await rig.intelligence.rescue_plan(plant, ProtocolId(1), SYSTEM)
    assert isinstance(result, RescuePlanResult)
    assert len(result.plan.stages) == 8 and max(s.day_offset for s in result.plan.stages) <= 60
    from tests.ai.conftest import call_rows

    (row,) = [r for r in await call_rows(rig.db) if r.route.value == "rescue_plan"]
    assert "stages" in row.clamped_fields and "stages.day_offset" in row.clamped_fields
    assert row.requested_model == "claude-opus-5-5" and row.cache_write_5m_tokens == 0


@pytest.mark.parametrize("answer", [refusal("cyber"), max_tokens("{"), invalid("no")])
async def test_a_failed_rescue_is_unavailable_and_stores_nothing(rig: Rig, answer: Any) -> None:
    plant = await rig.plant()
    rig.fake.script("rescue_plan", answer)
    result = await rig.intelligence.rescue_plan(plant, ProtocolId(1), SYSTEM)
    assert isinstance(result, RescueUnavailable)
    assert await rig.services.health.plans(plant) == ()
    assert await rig.analysis_count() == 0  # a failed call stores nothing
    rig.fake.script("rescue_plan", ok(rescue_output()))
    again = await rig.intelligence.rescue_plan(
        plant, ProtocolId(1), SYSTEM
    )  # a later call calls again
    assert isinstance(again, RescuePlanResult) and again.from_cache is False


async def test_rescue_is_for_the_admin_and_the_system_only(rig: Rig) -> None:
    plant = await rig.plant()
    for who in (HELPER, STRANGER):
        with pytest.raises(PermissionDenied):
            await rig.intelligence.rescue_plan(plant, ProtocolId(1), who)
        with pytest.raises(PermissionDenied):
            await rig.intelligence.second_opinion(plant, SecondOpinionReason.admin_request, who)
    with pytest.raises(NotFound):
        await rig.intelligence.rescue_plan(PlantId(999_999), ProtocolId(1), SYSTEM)
    assert rig.calls("rescue_plan") == 0


async def test_a_second_opinion_uses_the_same_route_with_the_history_input(rig: Rig) -> None:
    plant = await rig.plant()
    rig.fake.script("rescue_plan", ok(rescue_output()))
    await rig.intelligence.rescue_plan(plant, ProtocolId(1), SYSTEM)
    await rig.reading(
        plant, __import__("plantnurse.domain.enums", fromlist=["x"]).ReadingMeaning.veto
    )
    rig.fake.script("rescue_plan", ok(second_opinion_output(True)))
    result = await rig.intelligence.second_opinion(
        plant, SecondOpinionReason.stalled_recovery, SYSTEM
    )
    assert isinstance(result, SecondOpinionResult)
    request = rig.fake.requests[-1]
    assert request.route == "rescue_plan" and request.body["model"] == "claude-opus-5-5"
    user = request.body["messages"][0]["content"]
    assert [b["type"] for b in user] == ["text", "text"]  # no images
    text = user[-1]["text"]
    assert text.startswith("INPUT KIND: second_opinion\nReason: stalled_recovery")
    assert "Plans:" in text and 'label="stalled_plan" source="model"' in text
    assert markers(request.body) == 0 and [m["role"] for m in request.body["messages"]] == [
        "user",
        "system",
    ]
    (entry,) = await rig.services.health.plans(plant, kinds=(PlanKind.second_opinion,))
    assert entry.id == result.health_log_id


async def test_a_second_opinion_is_for_the_admin_and_the_system_and_keyed_on_the_history(
    rig: Rig,
) -> None:
    plant = await rig.plant()
    rig.fake.script("rescue_plan", ok(second_opinion_output(True)), repeat=True)
    for who in (ADMIN, SYSTEM):
        result = await rig.intelligence.second_opinion(
            plant, SecondOpinionReason.admin_request, who
        )
        assert isinstance(result, SecondOpinionResult)
    # the first opinion is part of the history the second one reads, so the key moved: two calls, two entries
    assert rig.calls("rescue_plan") == 2
    assert len(await rig.services.health.plans(plant, kinds=(PlanKind.second_opinion,))) == 2


async def test_a_revised_plan_replaces_the_standing_instructions(rig: Rig) -> None:
    plant = await rig.plant()
    revised = StagedPlan(stages=(), standing_instructions="Repot into fresh, drier mix.")
    output = SecondOpinionOutput(
        opinion=SecondOpinion(
            diagnosis_holds=False,
            revised_cause=DiagnosisCause(
                issue=IssueKey.root_bound, label="Roots", evidence="Circling"
            ),
            revised_plan=revised,
            notes="Look at the roots.",
        )
    )
    rig.fake.script("rescue_plan", ok(output))
    await rig.intelligence.second_opinion(plant, SecondOpinionReason.admin_request, ADMIN)
    assert "Repot into fresh, drier mix." in (await rig.intelligence.dossier_text(plant)).text


async def test_a_denial_without_a_cause_is_invalid_output(rig: Rig) -> None:
    plant = await rig.plant()
    bad = SecondOpinionOutput(
        opinion=SecondOpinion(
            diagnosis_holds=False, revised_cause=None, revised_plan=None, notes="?"
        )
    )
    rig.fake.script("rescue_plan", ok(bad))
    result = await rig.intelligence.second_opinion(plant, SecondOpinionReason.admin_request, ADMIN)
    assert isinstance(result, RescueUnavailable) and result.reason == "invalid_output"
    assert await rig.services.health.plans(plant) == ()


async def test_a_healthy_plant_has_no_open_episode_so_the_plan_is_superseded(rig: Rig) -> None:
    plant = await rig.plant(status=PlantStatus.healthy)
    rig.fake.script("rescue_plan", ok(rescue_output()))
    before = await rig.intelligence.dossier_text(plant)
    result = await rig.intelligence.rescue_plan(plant, ProtocolId(1), SYSTEM)
    assert isinstance(result, RescuePlanResult)
    assert result.superseded is True and result.health_log_id is None
    assert await rig.services.health.plans(plant) == ()
    assert (await rig.intelligence.dossier_text(plant)).text == before.text


async def test_a_second_call_for_the_episode_after_a_new_photo_makes_no_call_and_records_nothing(
    rig: Rig,
) -> None:
    plant = await rig.plant()
    await rig.photo(plant, (10, 90, 30))
    scripted = rescue_output()
    rig.fake.script("rescue_plan", ok(scripted))
    first = await rig.intelligence.rescue_plan(plant, ProtocolId(7), ADMIN)
    assert isinstance(first, RescuePlanResult)
    standing = (await rig.dossiers.ensure(plant)).standing_instructions
    await rig.photo(plant, (60, 20, 80))  # a new photo: the old key would have moved
    again = await rig.intelligence.rescue_plan(plant, ProtocolId(7), ADMIN)
    assert isinstance(again, RescuePlanResult)
    assert rig.calls("rescue_plan") == 1 and again.from_cache is True
    assert again.health_log_id == first.health_log_id and again.summary == first.summary
    assert len(await rig.services.health.plans(plant, kinds=(PlanKind.rescue,))) == 1
    assert (await rig.dossiers.ensure(plant)).standing_instructions == standing


async def test_a_fallback_served_plan_is_used_once_and_never_recorded_twice(rig: Rig) -> None:
    plant = await rig.plant()
    rig.fake.script("rescue_plan", fallback("claude-opus-5", ok(rescue_output())), repeat=True)
    first = await rig.intelligence.rescue_plan(plant, ProtocolId(7), SYSTEM)
    assert isinstance(first, RescuePlanResult) and first.served_model == "claude-opus-5"
    assert await rig.analysis_count() == 0  # not stored
    again = await rig.intelligence.rescue_plan(plant, ProtocolId(7), SYSTEM)
    assert isinstance(again, RescuePlanResult)
    assert again.health_log_id == first.health_log_id and again.from_cache is True
    assert rig.calls("rescue_plan") == 1
    assert len(await rig.services.health.plans(plant, kinds=(PlanKind.rescue,))) == 1


async def test_a_stored_rescue_plan_with_no_health_record_is_repaired_without_a_call(
    rig: Rig,
) -> None:
    plant = await rig.plant()
    rig.fake.script("rescue_plan", ok(rescue_output()))
    first = await rig.intelligence.rescue_plan(plant, ProtocolId(3), SYSTEM)
    assert isinstance(first, RescuePlanResult)
    # the process died between the store and the record: drop the Health entry, keep the analyses row
    log = rig.services.health.s.health_log
    log[:] = [e for e in log if e.plan_kind is not PlanKind.rescue]
    assert await rig.services.health.plans(plant) == ()
    again = await rig.intelligence.rescue_plan(plant, ProtocolId(3), SYSTEM)
    assert isinstance(again, RescuePlanResult) and again.from_cache is True
    assert again.health_log_id is not None and rig.calls("rescue_plan") == 1
    assert len(await rig.services.health.plans(plant, kinds=(PlanKind.rescue,))) == 1


async def test_a_stored_second_opinion_with_no_health_record_is_repaired_without_a_call(
    rig: Rig,
) -> None:
    plant = await rig.plant()
    rig.fake.script("rescue_plan", ok(second_opinion_output(True)))
    first = await rig.intelligence.second_opinion(plant, SecondOpinionReason.admin_request, ADMIN)
    assert isinstance(first, SecondOpinionResult)
    log = rig.services.health.s.health_log
    log[:] = [e for e in log if e.plan_kind is not PlanKind.second_opinion]
    again = await rig.intelligence.second_opinion(plant, SecondOpinionReason.admin_request, ADMIN)
    assert isinstance(again, SecondOpinionResult) and again.from_cache is True
    assert again.health_log_id is not None and rig.calls("rescue_plan") == 1
    assert len(await rig.services.health.plans(plant, kinds=(PlanKind.second_opinion,))) == 1


async def test_a_closed_diagnosis_is_prompt_context_but_not_the_plans_diagnosis_id(
    rig: Rig,
) -> None:
    plant = await rig.plant()
    rig.fake.script("diagnose", ok(diagnose_output(IssueKey.overwatering_or_root_rot)))
    diagnosed = await rig.intelligence.diagnose(DiagnosisRequest(plant_id=plant), HELPER)
    assert isinstance(diagnosed, DiagnosisResult) and diagnosed.diagnosis_id is not None
    open_plan = await _rescue_entry(rig, plant, ProtocolId(1))
    assert open_plan.diagnosis_id == diagnosed.diagnosis_id  # an open diagnosis is linked
    await rig.services.health.close_diagnosis(rig.admin, diagnosed.diagnosis_id)
    rig.fake.script("rescue_plan", ok(rescue_output()))
    other = await _rescue_entry(rig, plant, ProtocolId(2))
    assert other.diagnosis_id is None
    text = rig.fake.requests[-1].body["messages"][0]["content"][-1]["text"]
    assert 'label="latest_diagnosis" source="model"' in text  # the closed one is still context


async def _rescue_entry(rig: Rig, plant: PlantId, episode: ProtocolId) -> HealthLogEntry:
    rig.fake.script("rescue_plan", ok(rescue_output()))
    result = await rig.intelligence.rescue_plan(plant, episode, SYSTEM)
    assert isinstance(result, RescuePlanResult)
    entries = await rig.services.health.plans(plant, kinds=(PlanKind.rescue,))
    return next(e for e in entries if e.id == result.health_log_id)

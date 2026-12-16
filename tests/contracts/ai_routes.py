"""Conformance suites for the AI protocols (ai-routes.md section 7 and 13): PlantIntelligence,
SpeciesKnowledge, DecisionAdvisor, PhotoComparison, Chat, Router, LedgerQueries.

Each subject's `arrange` is an `AIArrange` (below): the same hooks for a fake and for the real
implementation wired with `FakeClaudeClient`. Scripts use the answers of `tests.fakes.claude_client`
and the route outputs of `plantnurse.domain.ai`. Checks go through the protocols and the arrange
hooks only. Hooks beyond ai-routes.md 13 rule 4: `actor("helper2")` (a second helper) and `ledger()`.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any, Protocol

import pytest

from plantnurse.clock import ManualClock
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import (
    AdvisorFailure,
    AiCallRecord,
    AttemptUsage,
    Chat,
    ChatEvent,
    ChatTurnRequest,
    DecisionAdvisor,
    DecisionProposal,
    DiagnosisRequest,
    DiagnosisResult,
    DiagnosisUnavailable,
    FallbackNotice,
    GuardCheckOutput,
    LedgerQueries,
    LocalDateRange,
    MappedReply,
    MonthRef,
    PhotoComparison,
    Pick,
    PlantIntelligence,
    RescuePlanResult,
    RescueUnavailable,
    Resolved,
    Router,
    RouteRequest,
    RouterOutput,
    SpeciesKnowledge,
    SpeciesProfile,
    TextDelta,
    Translations,
    TurnFinal,
    TurnRefused,
    TurnUnavailable,
    UnmappedReply,
)
from plantnurse.domain.engine import EvaluationState
from plantnurse.domain.enums import (
    ComparisonOutcome,
    DecisionAction,
    Effort,
    GrowingMedium,
    IssueKey,
    Language,
    LightClass,
    PlantStatus,
    ReadingMeaning,
    Route,
    RouterStage,
    SecondOpinionReason,
    SuggestionState,
    SunTolerance,
    ViewType,
    WateringSensitivity,
)
from plantnurse.domain.errors import NotFound, PermissionDenied, ValidationFailed
from plantnurse.domain.ids import (
    AttachmentId,
    ChatMessageId,
    ComparisonId,
    DiagnosisId,
    HealthLogId,
    MemberId,
    PlantId,
    ProtocolId,
)
from tests.contracts.subject import Subject
from tests.fakes.claude_client import Answer, fallback, invalid, max_tokens, ok, refusal
from tests.fakes.factories_edges import (
    compare_output,
    decision_output,
    diagnose_output,
    generic_species_profile,
    identify_output,
    pot_fact_suggestion,
    rescue_output,
    second_opinion_output,
    species_output,
    summarise_output,
)

ZONE = "Europe/Berlin"


class AIArrange(Protocol):
    def actor(self, name: str) -> Actor: ...
    async def plant(
        self, nickname: str, species_key: str | None = None, room: str | None = None
    ) -> PlantId: ...
    async def photo(
        self, plant_id: PlantId, view_type: ViewType = ViewType.unknown
    ) -> AttachmentId: ...
    async def reading(self, plant_id: PlantId, meaning: ReadingMeaning) -> None: ...
    async def hold(self, plant_id: PlantId, kind: str) -> None: ...
    async def status(self, plant_id: PlantId, status: PlantStatus) -> None: ...
    def script(
        self,
        route: Route | str,
        answer: Answer,
        *,
        repeat: bool = False,
        match: Callable[[dict[str, Any]], bool] | None = None,
    ) -> None: ...
    def unavailable(self, on: bool = True) -> None: ...
    def api_calls(self, route: Route | str) -> int: ...
    async def diagnoses(self, plant_id: PlantId) -> tuple[DiagnosisId, ...]: ...
    async def plans(self, plant_id: PlantId) -> tuple[HealthLogId, ...]: ...
    async def comparisons(self, plant_id: PlantId) -> tuple[ComparisonId, ...]: ...
    def events(self, event_type: str) -> tuple[dict[str, Any], ...]: ...
    async def end_session(self, member_id: MemberId, plant_id: PlantId | None) -> None: ...
    async def record_call(self, record: AiCallRecord) -> None: ...
    async def record_router_stage(self, stage: RouterStage, at: datetime) -> None: ...
    async def evaluation_state(self, plant_id: PlantId) -> EvaluationState: ...
    def ledger(self) -> LedgerQueries: ...
    async def store_translation(self, lang: Language, english: str, text: str) -> None: ...
    async def queued_translations(self, lang: Language) -> tuple[str, ...]: ...


def _arrange(subject: Subject[Any]) -> AIArrange:
    arrange: AIArrange = subject.arrange
    return arrange


def _member(actor: Actor) -> MemberId:
    assert actor.member_id is not None
    return actor.member_id


# =================================================================================================
class PlantIntelligenceConformance:
    async def _identify(self, subject: Subject[PlantIntelligence], answer: Answer) -> Any:
        arrange = _arrange(subject)
        photo = await arrange.photo(await arrange.plant("Fern"))
        arrange.script(Route.identify, answer)
        return await subject.impl.identify((photo,), arrange.actor("helper"))

    async def test_identified_candidates_are_ordered_by_confidence(
        self, subject: Subject[PlantIntelligence]
    ) -> None:
        result = await self._identify(subject, ok(identify_output(0.4, 0.9, 0.6)))
        assert result.outcome == "identified"
        assert [c.confidence for c in result.candidates] == [0.9, 0.6, 0.4]

    async def test_unknown_answer(self, subject: Subject[PlantIntelligence]) -> None:
        result = await self._identify(subject, ok(identify_output()))
        assert result.outcome == "unknown"
        assert result.candidates == ()
        assert result.unknown_reason == "not_identifiable"

    @pytest.mark.parametrize(
        ("answer", "reason"),
        [
            (refusal(), "refused"),
            (max_tokens("{"), "truncated"),
            (invalid("not json"), "invalid_output"),
        ],
    )
    async def test_non_model_outcomes_return_unknown(
        self, subject: Subject[PlantIntelligence], answer: Answer, reason: str
    ) -> None:
        result = await self._identify(subject, answer)
        assert result.outcome == "unknown"
        assert result.unknown_reason == reason

    async def test_unavailable_client_raises(self, subject: Subject[PlantIntelligence]) -> None:
        from plantnurse.domain.errors import AIUnavailable

        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        photo = await arrange.photo(plant)
        arrange.unavailable()
        with pytest.raises(AIUnavailable):
            await subject.impl.identify((photo,), arrange.actor("helper"))
        with pytest.raises(AIUnavailable):
            await subject.impl.diagnose(DiagnosisRequest(plant_id=plant), arrange.actor("helper"))

    async def test_identify_is_cached_by_ordered_attachments_and_caption(
        self, subject: Subject[PlantIntelligence]
    ) -> None:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        a, b = await arrange.photo(plant), await arrange.photo(plant)
        arrange.script(Route.identify, ok(identify_output(0.9)), repeat=True)
        helper = arrange.actor("helper")
        first = await subject.impl.identify((a, b), helper, "a fern")
        second = await subject.impl.identify((a, b), helper, "a fern")
        assert arrange.api_calls(Route.identify) == 1
        assert first.from_cache is False
        assert second.from_cache is True
        await subject.impl.identify((b, a), helper, "a fern")
        assert arrange.api_calls(Route.identify) == 2

    async def test_identify_validates_count_and_actor(
        self, subject: Subject[PlantIntelligence]
    ) -> None:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        photos = tuple([await arrange.photo(plant) for _ in range(4)])
        with pytest.raises(ValidationFailed):
            await subject.impl.identify((), arrange.actor("helper"))
        with pytest.raises(ValidationFailed):
            await subject.impl.identify(photos, arrange.actor("helper"))
        with pytest.raises(PermissionDenied):
            await subject.impl.identify(photos[:1], arrange.actor("stranger"))

    async def test_diagnosis_is_recorded_once(self, subject: Subject[PlantIntelligence]) -> None:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        scripted = diagnose_output(IssueKey.low_light)
        arrange.script(Route.diagnose, ok(scripted))
        result = await subject.impl.diagnose(
            DiagnosisRequest(plant_id=plant), arrange.actor("helper")
        )
        assert isinstance(result, DiagnosisResult)
        assert result.diagnosis_id is not None
        assert result.content.issue_key == scripted.content.issue_key
        assert result.content.actions == scripted.content.actions
        assert len(await arrange.diagnoses(plant)) == 1

    async def test_diagnosis_cache_follows_the_plant_facts(
        self, subject: Subject[PlantIntelligence]
    ) -> None:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        arrange.script(Route.diagnose, ok(diagnose_output()), repeat=True)
        request = DiagnosisRequest(plant_id=plant)
        helper = arrange.actor("helper")
        await subject.impl.diagnose(request, helper)
        again = await subject.impl.diagnose(request, helper)
        assert isinstance(again, DiagnosisResult)
        assert arrange.api_calls(Route.diagnose) == 1
        assert len(await arrange.diagnoses(plant)) == 1
        await arrange.reading(plant, ReadingMeaning.not_ready)
        await subject.impl.diagnose(request, helper)
        assert arrange.api_calls(Route.diagnose) == 2

    async def test_refused_diagnosis_asks_for_a_soil_check(
        self, subject: Subject[PlantIntelligence]
    ) -> None:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        arrange.script(Route.diagnose, refusal())
        result = await subject.impl.diagnose(
            DiagnosisRequest(plant_id=plant), arrange.actor("helper")
        )
        assert isinstance(result, DiagnosisUnavailable)
        assert result.ask_soil_check is True
        assert await arrange.diagnoses(plant) == ()

    async def test_rescue_plan_is_cached_per_episode_and_admin_only(
        self, subject: Subject[PlantIntelligence]
    ) -> None:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        scripted = rescue_output()
        arrange.script(Route.rescue_plan, ok(scripted))
        episode = ProtocolId(1)
        first = await subject.impl.rescue_plan(plant, episode, arrange.actor("system"))
        assert isinstance(first, RescuePlanResult)
        assert first.plan.stages == scripted.plan.stages
        assert len(await arrange.plans(plant)) == 1
        calls = arrange.api_calls(Route.rescue_plan)
        second = await subject.impl.rescue_plan(plant, episode, arrange.actor("system"))
        assert isinstance(second, RescuePlanResult)
        assert arrange.api_calls(Route.rescue_plan) == calls
        assert second.health_log_id == first.health_log_id
        with pytest.raises(PermissionDenied):
            await subject.impl.rescue_plan(plant, episode, arrange.actor("helper"))
        other = await arrange.plant("Basil")
        arrange.script(Route.rescue_plan, refusal())
        refused = await subject.impl.rescue_plan(other, ProtocolId(2), arrange.actor("system"))
        assert isinstance(refused, RescueUnavailable)
        assert await arrange.plans(other) == ()

    async def test_second_opinion_roles(self, subject: Subject[PlantIntelligence]) -> None:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        arrange.script(Route.rescue_plan, ok(second_opinion_output()), repeat=True)
        with pytest.raises(PermissionDenied):
            await subject.impl.second_opinion(
                plant, SecondOpinionReason.admin_request, arrange.actor("helper")
            )
        for who in ("admin", "system"):
            result = await subject.impl.second_opinion(
                plant, SecondOpinionReason.admin_request, arrange.actor(who)
            )
            assert not isinstance(result, RescueUnavailable)

    async def test_dossier_text_is_stable(self, subject: Subject[PlantIntelligence]) -> None:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        a = await subject.impl.dossier_text(plant)
        b = await subject.impl.dossier_text(plant)
        assert (a.text, a.text_hash) == (b.text, b.text_hash)
        with pytest.raises(NotFound):
            await subject.impl.dossier_text(PlantId(999_999))


# =================================================================================================
class SpeciesKnowledgeConformance:
    async def test_get_of_an_unknown_key_is_none_and_free(
        self, subject: Subject[SpeciesKnowledge]
    ) -> None:
        key = await subject.impl.resolve("Ficus lyrata")
        assert key is not None
        assert await subject.impl.get(key) is None
        assert _arrange(subject).api_calls(Route.species_profile) == 0

    async def test_get_or_create_stores_the_generated_profile(
        self, subject: Subject[SpeciesKnowledge]
    ) -> None:
        arrange = _arrange(subject)
        arrange.script(
            Route.species_profile,
            ok(
                species_output(
                    light_class=LightClass.some_direct_sun,
                    sun_tolerance=SunTolerance.medium,
                    watering_sensitivity=WateringSensitivity.drought_tolerant,
                )
            ),
        )
        profile = await subject.impl.get_or_create("Monstera deliciosa")
        assert profile.light_class is LightClass.some_direct_sun
        assert profile.sun_tolerance is SunTolerance.medium
        assert profile.watering_sensitivity is WateringSensitivity.drought_tolerant
        key = await subject.impl.resolve("Monstera deliciosa")
        assert key is not None
        stored = await subject.impl.get(key)
        assert stored is not None
        assert stored.version == profile.version
        assert arrange.api_calls(Route.species_profile) == 1

    async def test_synonyms_share_one_profile(self, subject: Subject[SpeciesKnowledge]) -> None:
        arrange = _arrange(subject)
        arrange.script(Route.species_profile, ok(species_output()))
        a = await subject.impl.get_or_create("Sansevieria trifasciata")
        b = await subject.impl.get_or_create("Dracaena trifasciata")
        assert a.species_key == b.species_key
        assert arrange.api_calls(Route.species_profile) == 1

    async def test_generic_profile_matches_the_contract(
        self, subject: Subject[SpeciesKnowledge]
    ) -> None:
        g = subject.impl.generic_profile()
        expected = generic_species_profile()
        for name in (
            "species_key",
            "version",
            "level",
            "source",
            "reviewed",
            "flags",
            "light_class",
            "sun_tolerance",
            "watering_sensitivity",
            "base_intervals",
            "watering_method",
            "humidity_need",
            "misting_helps",
            "min_temperature_c",
            "max_temperature_c",
            "frost_tender",
            "feeding_months",
            "feeding_interval_days",
            "repot_interval_months",
            "dormancy_months",
            "pests",
            "toxicity",
            "crown_rot_prone",
            "water_quality_sensitive",
        ):
            assert getattr(g, name) == getattr(expected, name), name

    async def test_refusal_falls_back_without_raising(
        self, subject: Subject[SpeciesKnowledge]
    ) -> None:
        _arrange(subject).script(Route.species_profile, refusal())
        profile = await subject.impl.get_or_create("Hoya carnosa")
        assert profile.reviewed is False
        assert profile.source.value in ("seed", "generic")
        assert any(f.code == "generation_refused" for f in profile.flags)

    async def test_regenerate_with_note(self, subject: Subject[SpeciesKnowledge]) -> None:
        arrange = _arrange(subject)
        arrange.script(Route.species_profile, ok(species_output()), repeat=True)
        first: SpeciesProfile = await subject.impl.get_or_create("Monstera deliciosa")
        with pytest.raises(PermissionDenied):
            await subject.impl.regenerate_with_note(
                "Monstera deliciosa", "needs more light", arrange.actor("helper")
            )
        with pytest.raises(ValidationFailed):
            await subject.impl.regenerate_with_note(
                "Monstera deliciosa", "x" * 501, arrange.actor("admin")
            )
        again = await subject.impl.regenerate_with_note(
            "Monstera deliciosa", "needs more light", arrange.actor("admin")
        )
        assert again.version == first.version + 1
        key = await subject.impl.resolve("Monstera deliciosa")
        assert key is not None
        current = await subject.impl.get(key)
        assert current is not None
        assert current.version == again.version
        regenerated = [
            e for e in arrange.events("species_profile_changed") if e["reason"] == "regenerated"
        ]
        assert len(regenerated) == 1

    async def test_blank_names(self, subject: Subject[SpeciesKnowledge]) -> None:
        assert await subject.impl.resolve("  ") is None
        with pytest.raises(ValidationFailed):
            await subject.impl.get_or_create("  ")


# =================================================================================================
class DecisionAdvisorConformance:
    async def test_in_range_decision_is_returned_unclamped(
        self, subject: Subject[DecisionAdvisor]
    ) -> None:
        arrange = _arrange(subject)
        state = await arrange.evaluation_state(await arrange.plant("Fern"))
        scripted = decision_output(
            action=DecisionAction.check_first, due_in_days=2, review_in_days=4, confidence=0.6
        )
        arrange.script(Route.daily_decision, ok(scripted))
        result = await subject.impl.advise(state)
        assert isinstance(result, DecisionProposal)
        assert result.action is scripted.action
        assert (result.due_in_days, result.review_in_days) == (2, 4)
        assert result.urgency is scripted.urgency
        assert result.reason == scripted.reason
        assert result.confidence == scripted.confidence
        assert result.plant_id == state.plant_id
        assert result.local_date == state.local_date
        assert result.plant_revision == state.plant_revision
        assert result.care_state_revision == state.care_state_revision
        assert result.clamped_fields == ()

    @pytest.mark.parametrize(
        ("answer", "reason"),
        [
            (refusal(), "refused"),
            (max_tokens("{"), "truncated"),
            (invalid("nope"), "invalid_output"),
        ],
    )
    async def test_failures_do_not_raise(
        self, subject: Subject[DecisionAdvisor], answer: Answer, reason: str
    ) -> None:
        arrange = _arrange(subject)
        state = await arrange.evaluation_state(await arrange.plant("Fern"))
        arrange.script(Route.daily_decision, answer)
        result = await subject.impl.advise(state)
        assert isinstance(result, AdvisorFailure)
        assert result.reason == reason

    async def test_unavailable_client_is_a_failure(self, subject: Subject[DecisionAdvisor]) -> None:
        arrange = _arrange(subject)
        state = await arrange.evaluation_state(await arrange.plant("Fern"))
        arrange.unavailable()
        result = await subject.impl.advise(state)
        assert isinstance(result, AdvisorFailure)
        assert result.reason == "unavailable"

    async def test_two_calls_make_two_requests(self, subject: Subject[DecisionAdvisor]) -> None:
        arrange = _arrange(subject)
        state = await arrange.evaluation_state(await arrange.plant("Fern"))
        arrange.script(Route.daily_decision, ok(decision_output()), repeat=True)
        await subject.impl.advise(state)
        await subject.impl.advise(state)
        assert arrange.api_calls(Route.daily_decision) == 2


# =================================================================================================
class PhotoComparisonConformance:
    async def _pair(
        self, subject: Subject[PhotoComparison]
    ) -> tuple[PlantId, AttachmentId, AttachmentId]:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        earlier = await arrange.photo(plant, ViewType.whole_plant)
        subject.clock.advance(timedelta(minutes=5))
        later = await arrange.photo(plant, ViewType.whole_plant)
        return plant, earlier, later

    async def test_better_is_recorded_once(self, subject: Subject[PhotoComparison]) -> None:
        arrange = _arrange(subject)
        plant, earlier, later = await self._pair(subject)
        arrange.script(Route.photo_compare, ok(compare_output(ComparisonOutcome.better)))
        result = await subject.impl.compare(plant, later, earlier)
        assert result.outcome is ComparisonOutcome.better
        assert result.comparison_id is not None
        assert len(await arrange.comparisons(plant)) == 1

    async def test_inconclusive_is_recorded_nowhere(
        self, subject: Subject[PhotoComparison]
    ) -> None:
        arrange = _arrange(subject)
        plant, earlier, later = await self._pair(subject)
        arrange.script(Route.photo_compare, ok(compare_output(ComparisonOutcome.inconclusive)))
        result = await subject.impl.compare(plant, later, earlier)
        assert result.outcome is ComparisonOutcome.inconclusive
        assert result.comparison_id is None
        assert result.inconclusive_reason is not None
        assert await arrange.comparisons(plant) == ()

    async def test_refusal_and_outage_are_inconclusive(
        self, subject: Subject[PhotoComparison]
    ) -> None:
        arrange = _arrange(subject)
        plant, earlier, later = await self._pair(subject)
        arrange.script(Route.photo_compare, refusal())
        refused = await subject.impl.compare(plant, later, earlier)
        assert (refused.outcome, refused.inconclusive_reason) == (
            ComparisonOutcome.inconclusive,
            "refused",
        )
        arrange.unavailable()
        down = await subject.impl.compare(plant, later, earlier)
        assert (down.outcome, down.inconclusive_reason) == (
            ComparisonOutcome.inconclusive,
            "unavailable",
        )
        assert await arrange.comparisons(plant) == ()

    async def test_same_pair_twice_is_one_call(self, subject: Subject[PhotoComparison]) -> None:
        arrange = _arrange(subject)
        plant, earlier, later = await self._pair(subject)
        arrange.script(Route.photo_compare, ok(compare_output(ComparisonOutcome.same)), repeat=True)
        await subject.impl.compare(plant, later, earlier)
        again = await subject.impl.compare(plant, later, earlier)
        assert again.from_cache is True
        assert arrange.api_calls(Route.photo_compare) == 1
        assert len(await arrange.comparisons(plant)) == 1

    async def test_no_earlier_photo(self, subject: Subject[PhotoComparison]) -> None:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        only = await arrange.photo(plant)
        result = await subject.impl.compare(plant, only)
        assert result.outcome is ComparisonOutcome.inconclusive
        assert result.inconclusive_reason == "no_earlier_photo"
        assert arrange.api_calls(Route.photo_compare) == 0

    async def test_the_earlier_photo_has_the_same_view(
        self, subject: Subject[PhotoComparison]
    ) -> None:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        whole = await arrange.photo(plant, ViewType.whole_plant)
        subject.clock.advance(timedelta(minutes=5))
        await arrange.photo(plant, ViewType.close_up)
        subject.clock.advance(timedelta(minutes=5))
        later = await arrange.photo(plant, ViewType.whole_plant)
        arrange.script(Route.photo_compare, ok(compare_output(ComparisonOutcome.better)))
        result = await subject.impl.compare(plant, later)
        assert result.earlier_attachment_id == whole

    async def test_an_attachment_of_another_plant_is_refused(
        self, subject: Subject[PhotoComparison]
    ) -> None:
        arrange = _arrange(subject)
        plant, earlier, _ = await self._pair(subject)
        other = await arrange.plant("Basil")
        foreign = await arrange.photo(other)
        with pytest.raises(ValidationFailed):
            await subject.impl.compare(plant, foreign, earlier)


# =================================================================================================
async def _run(
    chat: Chat, actor: Actor, plant: PlantId | None, text: str = "How is it doing?"
) -> list[ChatEvent]:
    return [e async for e in chat.turn(ChatTurnRequest(plant_id=plant, text=text), actor)]


class ChatConformance:
    async def test_deltas_concatenate_to_the_final_text(self, subject: Subject[Chat]) -> None:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        arrange.script(
            Route.chat,
            ok("It looks healthy. Keep the soil lightly moist and give it bright light."),
        )
        events = await _run(subject.impl, arrange.actor("helper"), plant)
        finals = [e for e in events if isinstance(e, TurnFinal)]
        assert len(finals) == 1
        assert isinstance(events[-1], TurnFinal)
        assert "".join(e.text for e in events if isinstance(e, TextDelta)) == finals[0].text

    async def test_a_water_hold_appends_the_correction(self, subject: Subject[Chat]) -> None:
        arrange = _arrange(subject)
        held, free = await arrange.plant("Fern"), await arrange.plant("Basil")
        await arrange.hold(held, "water")
        arrange.script(Route.chat, ok("Water it today."), repeat=True)
        arrange.script(
            Route.guard_check,
            ok(GuardCheckOutput(contradicts_water_hold=True, contradicts_feed_hold=False)),
        )
        final = (await _run(subject.impl, arrange.actor("helper"), held))[-1]
        assert isinstance(final, TurnFinal)
        assert final.correction_appended is True
        assert final.text.endswith("Note: the soil check says not to water yet.")
        checks = arrange.api_calls(Route.guard_check)
        final2 = (await _run(subject.impl, arrange.actor("helper"), free))[-1]
        assert isinstance(final2, TurnFinal)
        assert final2.correction_appended is False
        assert arrange.api_calls(Route.guard_check) == checks

    async def test_a_mid_stream_refusal_ends_the_turn(self, subject: Subject[Chat]) -> None:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        arrange.script(Route.chat, refusal(partial_text="Part of an answer"))
        events = await _run(subject.impl, arrange.actor("helper"), plant)
        assert isinstance(events[-1], TurnRefused)
        assert sum(isinstance(e, TurnRefused) for e in events) == 1

    async def test_an_outage_is_a_terminal_event(self, subject: Subject[Chat]) -> None:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        arrange.unavailable()
        events = await _run(subject.impl, arrange.actor("helper"), plant)
        assert isinstance(events[-1], TurnUnavailable)
        assert events[-1].reason == "unavailable"

    async def test_a_fallback_served_turn_ends_the_session(self, subject: Subject[Chat]) -> None:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        arrange.script(
            Route.chat, fallback("claude-sonnet-5", ok("A calm answer from the fallback model."))
        )
        arrange.script(Route.summarise, ok(summarise_output()), repeat=True)
        events = await _run(subject.impl, arrange.actor("helper"), plant)
        final = events[-1]
        assert isinstance(final, TurnFinal)
        assert final.session_ended is True
        assert final.fallback_served is True
        assert any(isinstance(e, FallbackNotice) for e in events)

    async def test_a_stranger_is_refused_before_any_event(self, subject: Subject[Chat]) -> None:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        with pytest.raises(PermissionDenied):
            async for _ in subject.impl.turn(
                ChatTurnRequest(plant_id=plant, text="hi"), arrange.actor("stranger")
            ):
                pytest.fail("no event may come first")

    async def test_suggestions_are_resolved_once_and_never_return(
        self, subject: Subject[Chat]
    ) -> None:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        helper, other = arrange.actor("helper"), arrange.actor("helper2")
        member = _member(helper)
        arrange.script(Route.chat, ok("Noted, a bigger pot."), repeat=True)
        arrange.script(Route.summarise, ok(summarise_output(pot_fact_suggestion())), repeat=True)
        await _run(subject.impl, helper, plant, "I moved it to a bigger pot")
        await arrange.end_session(member, plant)
        pending = await subject.impl.pending_suggestions(member)
        assert len(pending) == 1
        suggestion = pending[0]
        dismissed = await subject.impl.resolve_suggestion(suggestion.suggestion_id, False, helper)
        assert dismissed.state is SuggestionState.dismissed
        again = await subject.impl.resolve_suggestion(suggestion.suggestion_id, True, helper)
        assert again.state is SuggestionState.dismissed
        assert await subject.impl.pending_suggestions(member) == ()
        with pytest.raises(PermissionDenied):
            await subject.impl.resolve_suggestion(suggestion.suggestion_id, True, other)
        await _run(subject.impl, helper, plant, "It is in a bigger pot")
        await arrange.end_session(member, plant)
        assert await subject.impl.pending_suggestions(member) == ()

    async def test_purging_one_member_leaves_the_other(self, subject: Subject[Chat]) -> None:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        a, b = arrange.actor("helper"), arrange.actor("helper2")
        arrange.script(Route.chat, ok("A plain answer."), repeat=True)
        arrange.script(Route.summarise, ok(summarise_output(pot_fact_suggestion())), repeat=True)
        final_a = (await _run(subject.impl, a, plant))[-1]
        final_b = (await _run(subject.impl, b, plant))[-1]
        assert isinstance(final_a, TurnFinal) and isinstance(final_b, TurnFinal)
        result = await subject.impl.end_member_sessions(_member(a), purge=True)
        assert result.sessions_summarised >= 1
        with pytest.raises(NotFound):
            await subject.impl.answer_text(final_a.message_id, a)
        assert await subject.impl.pending_suggestions(_member(a)) == ()
        assert await subject.impl.answer_text(final_b.message_id, b) == "A plain answer."
        again = await subject.impl.end_member_sessions(_member(a), purge=True)
        assert (again.sessions_summarised, again.conversations_deleted) == (0, 0)

    async def test_ending_without_purge_deletes_nothing(self, subject: Subject[Chat]) -> None:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        a = arrange.actor("helper")
        arrange.script(Route.chat, ok("Still here."), repeat=True)
        arrange.script(Route.summarise, ok(summarise_output()), repeat=True)
        final = (await _run(subject.impl, a, plant))[-1]
        assert isinstance(final, TurnFinal)
        result = await subject.impl.end_member_sessions(_member(a), purge=False)
        assert result.sessions_summarised == 1
        assert result.conversations_deleted == 0
        assert await subject.impl.answer_text(final.message_id, a) == "Still here."

    async def test_answer_text_is_for_the_asker_and_the_admin(self, subject: Subject[Chat]) -> None:
        arrange = _arrange(subject)
        plant = await arrange.plant("Fern")
        a, b = arrange.actor("helper"), arrange.actor("helper2")
        arrange.script(Route.chat, ok("A plain answer."))
        final = (await _run(subject.impl, a, plant))[-1]
        assert isinstance(final, TurnFinal)
        assert await subject.impl.answer_text(final.message_id, a) == "A plain answer."
        assert (
            await subject.impl.answer_text(final.message_id, arrange.actor("admin"))
            == "A plain answer."
        )
        with pytest.raises(PermissionDenied):
            await subject.impl.answer_text(final.message_id, b)
        with pytest.raises(NotFound):
            await subject.impl.answer_text(ChatMessageId(999_999), a)


# =================================================================================================
class RouterConformance:
    @staticmethod
    def _req(
        member: Actor, text: str, active: PlantId | None = None, reply: Any = None
    ) -> RouteRequest:
        return RouteRequest(
            member_id=_member(member), text=text, active_plant_id=active, reply=reply
        )

    async def test_a_mapped_reply_wins_for_this_message(self, subject: Subject[Router]) -> None:
        arrange = _arrange(subject)
        basil, fern = await arrange.plant("Basil"), await arrange.plant("Fern")
        who = arrange.actor("helper")
        over = await subject.impl.route(
            self._req(who, "water it", basil, MappedReply(kind="mapped", plant_id=fern))
        )
        assert isinstance(over, Resolved)
        assert (over.plant_id, over.stage, over.reply_override) == (
            fern,
            RouterStage.reply_mapped,
            True,
        )
        same = await subject.impl.route(
            self._req(who, "water it", fern, MappedReply(kind="mapped", plant_id=fern))
        )
        assert isinstance(same, Resolved)
        assert same.reply_override is False

    async def test_the_active_plant_answers_without_a_reply(self, subject: Subject[Router]) -> None:
        arrange = _arrange(subject)
        basil = await arrange.plant("Basil")
        await arrange.plant("Fern")
        out = await subject.impl.route(self._req(arrange.actor("helper"), "anything at all", basil))
        assert isinstance(out, Resolved)
        assert (out.plant_id, out.stage) == (basil, RouterStage.active_plant)

    async def test_a_typo_of_a_unique_nickname_resolves_lexically(
        self, subject: Subject[Router]
    ) -> None:
        arrange = _arrange(subject)
        basil = await arrange.plant("Basil")
        await arrange.plant("Fern")
        out = await subject.impl.route(self._req(arrange.actor("helper"), "water basl please"))
        assert isinstance(out, Resolved)
        assert (out.plant_id, out.stage) == (basil, RouterStage.lexical)
        assert arrange.api_calls(Route.router) == 0

    async def test_two_matches_make_a_pick(self, subject: Subject[Router]) -> None:
        arrange = _arrange(subject)
        f1, f2 = await arrange.plant("Fern 1"), await arrange.plant("Fern 2")
        await arrange.plant("Basil")
        out = await subject.impl.route(self._req(arrange.actor("helper"), "the fern"))
        assert isinstance(out, Pick)
        assert out.reason == "lexical"
        assert set(out.candidates) == {f1, f2}
        assert arrange.api_calls(Route.router) == 0

    async def test_an_unmapped_reply_offers_what_it_showed(self, subject: Subject[Router]) -> None:
        arrange = _arrange(subject)
        a, b = await arrange.plant("Basil"), await arrange.plant("Fern")
        who = arrange.actor("helper")
        shown = await subject.impl.route(
            self._req(
                who, "tell me more", a, UnmappedReply(kind="unmapped", shown_plant_ids=(a, b))
            )
        )
        assert isinstance(shown, Pick)
        assert (shown.candidates, shown.reason) == ((a, b), "shown")
        none = await subject.impl.route(
            self._req(who, "tell me more", a, UnmappedReply(kind="unmapped", shown_plant_ids=()))
        )
        assert none.kind == "ask"

    async def test_the_model_picks_from_the_roster(self, subject: Subject[Router]) -> None:
        arrange = _arrange(subject)
        await arrange.plant("Basil")
        fern = await arrange.plant("Fern")
        who = arrange.actor("helper")
        arrange.script(Route.router, ok(RouterOutput(choice="plant", plant_number=2)))
        out = await subject.impl.route(self._req(who, "that one by the window"))
        assert isinstance(out, Resolved)
        assert (out.plant_id, out.stage) == (fern, RouterStage.model)
        arrange.script(Route.router, refusal())
        assert (await subject.impl.route(self._req(who, "that one by the window"))).kind == "ask"

    async def test_stage_counts_follow_the_outcomes(self, subject: Subject[Router]) -> None:
        arrange = _arrange(subject)
        basil, fern = await arrange.plant("Basil"), await arrange.plant("Fern")
        who = arrange.actor("helper")
        await subject.impl.route(
            self._req(who, "x", None, MappedReply(kind="mapped", plant_id=fern))
        )  # 1
        await subject.impl.route(self._req(who, "x", basil))  # 2
        await subject.impl.route(self._req(who, "water basl"))  # 3
        await subject.impl.route(
            self._req(
                who, "x", basil, UnmappedReply(kind="unmapped", shown_plant_ids=(basil, fern))
            )
        )  # 4
        await subject.impl.route(
            self._req(who, "x", basil, UnmappedReply(kind="unmapped", shown_plant_ids=()))
        )  # 4 (ask)
        arrange.script(Route.router, ok(RouterOutput(choice="plant", plant_number=1)))
        await subject.impl.route(self._req(who, "that one by the window"))  # 5
        arrange.script(Route.router, refusal())
        await subject.impl.route(self._req(who, "that one by the window"))  # 5 (ask)
        arrange.script(Route.router, ok(RouterOutput(choice="general", plant_number=None)))
        await subject.impl.route(self._req(who, "that one by the window"))  # 6
        local = subject.clock.now().astimezone(__import__("zoneinfo").ZoneInfo(ZONE))
        counts = await arrange.ledger().router_stage_counts(
            MonthRef(year=local.year, month=local.month, time_zone=ZONE)
        )
        assert [c.count for c in counts] == [1, 1, 1, 2, 2, 1]


# =================================================================================================
SONNET, OPUS = "claude-sonnet-5-5", "claude-opus-5-5"


def _usage(model: str) -> AttemptUsage:
    return AttemptUsage(
        model=model,
        input_tokens=1000,
        cache_write_5m_tokens=2000,
        cache_write_1h_tokens=3000,
        cache_read_tokens=4000,
        output_tokens=500,
    )


def _record(
    route: Route,
    at: datetime,
    *,
    model: str = SONNET,
    attempts: tuple[AttemptUsage, ...] | None = None,
    batch: bool = False,
    plant: PlantId | None = None,
    clamped: tuple[str, ...] = (),
    stop_reason: str | None = None,
    refusal_category: str | None = None,
    fallback_served: bool = False,
) -> AiCallRecord:
    return AiCallRecord(
        route=route,
        requested_model=model,
        served_model=model,
        fallback_served=fallback_served,
        effort=Effort.medium,
        is_batch=batch,
        prompt_version_shared="shared_v1",
        prompt_version_route=f"{route.value}_v1",
        attempts=attempts if attempts is not None else (_usage(model),),
        stop_reason=stop_reason,
        refusal_category=refusal_category,
        clamped_fields=clamped,
        plant_id=plant,
        started_at=at,
    )


def _month(at: datetime, zone: str = ZONE) -> MonthRef:
    return MonthRef(year=at.year, month=at.month, time_zone=zone)


class LedgerQueriesConformance:
    AT = datetime(2026, 5, 12, 10, 0, tzinfo=UTC)

    async def test_the_pricing_examples(self, subject: Subject[LedgerQueries]) -> None:
        arrange = _arrange(subject)
        at = self.AT
        await arrange.record_call(_record(Route.diagnose, at))
        await arrange.record_call(_record(Route.rescue_plan, at, model=OPUS))
        await arrange.record_call(_record(Route.weekly_review, at, batch=True))
        await arrange.record_call(
            _record(Route.identify, at, model=OPUS, attempts=(_usage(SONNET), _usage(OPUS)))
        )
        rows = {
            r.route: r.totals.cost_micros
            for r in await subject.impl.spend_by_route_model(_month(at))
        }
        assert rows == {
            Route.identify: 73_200,
            Route.diagnose: 24_400,
            Route.rescue_plan: 48_800,
            Route.weekly_review: 12_200,
        }

    async def test_a_call_belongs_to_the_household_month(
        self, subject: Subject[LedgerQueries]
    ) -> None:
        arrange = _arrange(subject)
        at = datetime(2026, 3, 31, 23, 30, tzinfo=UTC)
        await arrange.record_call(_record(Route.diagnose, at))
        april = await subject.impl.spend_by_route_model(
            MonthRef(year=2026, month=4, time_zone="Europe/Berlin")
        )
        march_utc = await subject.impl.spend_by_route_model(
            MonthRef(year=2026, month=3, time_zone="UTC")
        )
        march_berlin = await subject.impl.spend_by_route_model(
            MonthRef(year=2026, month=3, time_zone="Europe/Berlin")
        )
        assert [r.totals.calls for r in april] == [1]
        assert [r.totals.calls for r in march_utc] == [1]
        assert march_berlin == ()

    async def test_monthly_totals_include_empty_months(
        self, subject: Subject[LedgerQueries]
    ) -> None:
        arrange = _arrange(subject)
        await arrange.record_call(_record(Route.diagnose, datetime(2026, 2, 10, 12, 0, tzinfo=UTC)))
        rows = await subject.impl.monthly_totals(
            MonthRef(year=2026, month=1, time_zone=ZONE),
            MonthRef(year=2026, month=3, time_zone=ZONE),
        )
        assert [(r.year, r.month, r.totals.calls) for r in rows] == [
            (2026, 1, 0),
            (2026, 2, 1),
            (2026, 3, 0),
        ]
        with pytest.raises(ValidationFailed):
            await subject.impl.monthly_totals(
                MonthRef(year=2026, month=3, time_zone=ZONE),
                MonthRef(year=2026, month=1, time_zone=ZONE),
            )

    async def test_cache_warnings_flag_low_readers_with_enough_calls(
        self, subject: Subject[LedgerQueries]
    ) -> None:
        arrange = _arrange(subject)
        low = AttemptUsage(model=SONNET, input_tokens=700, cache_read_tokens=300)
        april, may = (
            datetime(2026, 4, 10, 9, 0, tzinfo=UTC),
            datetime(2026, 5, 10, 9, 0, tzinfo=UTC),
        )
        for _ in range(25):
            await arrange.record_call(_record(Route.chat, april, attempts=(low,)))
        for _ in range(10):
            await arrange.record_call(_record(Route.chat, may, attempts=(low,)))
            await arrange.record_call(_record(Route.router, may, attempts=(low,)))
        warn_april = {w.route: w for w in await subject.impl.cache_warnings(_month(april))}
        warn_may = {w.route: w for w in await subject.impl.cache_warnings(_month(may))}
        assert warn_april[Route.chat].flagged is True
        assert warn_april[Route.chat].measured_ratio == pytest.approx(0.3)
        assert warn_may[Route.chat].flagged is False
        assert Route.router not in warn_april
        assert Route.router not in warn_may

    async def test_router_stage_counts_cover_all_stages(
        self, subject: Subject[LedgerQueries]
    ) -> None:
        arrange = _arrange(subject)
        at = self.AT
        for stage in (RouterStage.reply_mapped, RouterStage.reply_mapped, RouterStage.model):
            await arrange.record_router_stage(stage, at)
        rows = await subject.impl.router_stage_counts(_month(at))
        assert [r.stage for r in rows] == list(RouterStage)
        assert [r.count for r in rows] == [2, 0, 0, 0, 1, 0]

    async def test_rankings_break_ties_and_respect_limits(
        self, subject: Subject[LedgerQueries]
    ) -> None:
        arrange = _arrange(subject)
        at = self.AT
        p1, p2 = await arrange.plant("A"), await arrange.plant("B")
        for plant in (p2, p1):
            await arrange.record_call(_record(Route.diagnose, at, plant=plant))
        costs = await subject.impl.cost_per_plant(_month(at))
        assert [c.plant_id for c in costs] == sorted([p1, p2])
        await arrange.record_call(_record(Route.rescue_plan, at, model=OPUS, plant=p1))
        top = await subject.impl.most_expensive_calls(
            LocalDateRange(start=date(2026, 5, 1), end=date(2026, 5, 31), time_zone=ZONE), limit=2
        )
        assert len(top) == 2
        assert top[0].cost_micros >= top[1].cost_micros
        with pytest.raises(ValidationFailed):
            await subject.impl.most_expensive_calls(
                LocalDateRange(start=date(2026, 5, 1), end=date(2026, 5, 31), time_zone=ZONE),
                limit=0,
            )

    async def test_an_unknown_model_is_counted_not_dropped(
        self, subject: Subject[LedgerQueries]
    ) -> None:
        arrange = _arrange(subject)
        at = self.AT
        await arrange.record_call(_record(Route.diagnose, at, model="claude-unknown-9"))
        (row,) = await subject.impl.spend_by_route_model(_month(at))
        assert row.totals.calls == 1
        assert row.totals.cost_unknown_calls == 1

    async def test_clamp_counts_are_ordered(self, subject: Subject[LedgerQueries]) -> None:
        arrange = _arrange(subject)
        at = self.AT
        await arrange.record_call(_record(Route.daily_decision, at, clamped=("reason",)))
        await arrange.record_call(_record(Route.daily_decision, at, clamped=("reason", "reason")))
        await arrange.record_call(_record(Route.daily_decision, at, clamped=("confidence",)))
        rows = await subject.impl.clamp_counts(_month(at))
        assert [(r.route, r.field, r.count) for r in rows] == [
            (Route.daily_decision, "confidence", 1),
            (Route.daily_decision, "reason", 2),
        ]

    async def test_month_validation(self, subject: Subject[LedgerQueries]) -> None:
        with pytest.raises(ValidationFailed):
            await subject.impl.cache_reads(MonthRef(year=2026, month=13, time_zone=ZONE))
        with pytest.raises(ValidationFailed):
            await subject.impl.cache_reads(MonthRef(year=2026, month=1, time_zone="Mars/Olympus"))


_unused = (GrowingMedium, ManualClock)


# =================================================================================================
class TranslationsConformance:
    """i18n.md section 5: show never calls a model, falls back to English and queues what is missing."""

    async def test_english_is_returned_unchanged_and_queues_nothing(
        self, subject: Subject[Translations]
    ) -> None:
        texts = ("Water it today.", "", "Keep it apart.")
        assert await subject.impl.show(Language.en, texts) == texts
        assert await _arrange(subject).queued_translations(Language.uk) == ()

    async def test_a_missing_translation_shows_english_and_is_queued_once(
        self, subject: Subject[Translations]
    ) -> None:
        arrange = _arrange(subject)
        assert await subject.impl.show(Language.uk, ("Water it today.",)) == ("Water it today.",)
        await subject.impl.show(Language.uk, ("Water it today.",))
        await subject.impl.request(Language.uk, ("Water it today.",))
        assert await arrange.queued_translations(Language.uk) == ("Water it today.",)
        assert arrange.api_calls(Route.translate) == 0

    async def test_a_stored_translation_is_shown_in_order(
        self, subject: Subject[Translations]
    ) -> None:
        arrange = _arrange(subject)
        await arrange.store_translation(Language.uk, "Keep it apart.", "Тримайте окремо.")
        shown = await subject.impl.show(Language.uk, ("Water it today.", "Keep it apart."))
        assert shown == ("Water it today.", "Тримайте окремо.")
        assert await arrange.queued_translations(Language.uk) == ("Water it today.",)

    async def test_request_skips_stored_texts(self, subject: Subject[Translations]) -> None:
        arrange = _arrange(subject)
        await arrange.store_translation(Language.uk, "Keep it apart.", "Тримайте окремо.")
        await subject.impl.request(Language.uk, ("Keep it apart.", "Mist it."))
        assert await arrange.queued_translations(Language.uk) == ("Mist it.",)

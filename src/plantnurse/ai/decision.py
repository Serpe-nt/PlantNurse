"""Route `daily_decision`: the `DecisionAdvisor` (ai-routes.md DecisionAdvisor).

One call to `advise` makes exactly one API call. The engine passes the compact `EvaluationState`; the advisor
sends the dossier B and the state as canonical JSON (every value a person or a model wrote inside a data
fence, `guards` left out), then G (today's facts and `state.guards`) as a system message after it. It never
calls the Engine. The answer is clamped in code (ledger-counted); a refusal, truncation, invalid answer or
outage is a typed `AdvisorFailure` and the engine falls back to its estimator.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any, Literal

from plantnurse.ai.dossier import Dossiers, allow_list
from plantnurse.ai.errors import DateGuardViolation, LayoutError
from plantnurse.ai.fence import fence
from plantnurse.ai.gateway import Binding, CallContext, Gateway
from plantnurse.ai.guard_context import WEEKDAYS, render_advice
from plantnurse.ai.layout import Parts, latest_prompt, load_prompt
from plantnurse.ai.routes import FENCE_CAPS, PROMPT_SHARED, ROUTES
from plantnurse.ai.schemas import decisions as schema
from plantnurse.domain.ai import (
    AdvisorFailure,
    DecisionOutput,
    DecisionProposal,
    RouteSpec,
)
from plantnurse.domain.canonical import canonical_json
from plantnurse.domain.engine import EvaluationState, ExtraTask
from plantnurse.domain.enums import GrowthSeason, PotSize, Route
from plantnurse.domain.errors import AIRequestRejected, AIUnavailable
from plantnurse.domain.ids import AiCallId

logger = logging.getLogger(__name__)

STATE_NOTE_CAP = FENCE_CAPS["dossier_note"]  # starting value 500: each of the 5 notes in the state
MODEL_TEXT_CAP = FENCE_CAPS[
    "digest"
]  # starting value 600: the profile's technique text (model-written)
type Reason = Literal["refused", "truncated", "invalid_output", "unavailable", "rejected"]
NO_LEDGER_ROW = AiCallId(
    0
)  # only when the ledger write failed (logged by the gateway); never a real ID


def state_text(state: EvaluationState) -> str:
    """The state as canonical JSON without `guards` and `humidity_need` (ai-routes.md daily_decision rule 2); person-written and model-written values are fenced."""
    data: dict[str, Any] = state.model_dump(mode="json", exclude={"guards", "humidity_need"})
    if state.species_name is not None:
        data["species_name"] = fence(
            "species_name", "user", state.species_name, FENCE_CAPS["species_name"]
        )
    if state.species_key is not None:
        data["species_key"] = fence(
            "species_key", "user", str(state.species_key), FENCE_CAPS["species_name"]
        )
    if state.technique_method is not None:
        data["technique_method"] = fence(
            "technique_method", "model", state.technique_method, MODEL_TEXT_CAP
        )
    data["notes"] = [fence("note", "user", n, STATE_NOTE_CAP) for n in state.notes]
    return "Plant state (canonical JSON):\n" + canonical_json(data).decode("utf-8")


def guard_text(state: EvaluationState) -> str:
    """G for a decision: today's facts from the state, then the guarded advice the engine carried in it."""
    today = state.local_date
    season = GrowthSeason.rest if state.dormant_now else GrowthSeason.growing
    heating = (
        "unknown" if state.heating_season is None else ("on" if state.heating_season else "off")
    )
    lines = [
        f"Today: {today.isoformat()} ({WEEKDAYS[today.weekday()]})",
        f"Growth season for this plant: {season.value}",
        f"Heating season: {heating}",
    ]
    weather = state.outdoor_weather
    if weather is not None:
        kind = "forecast" if weather.is_forecast else "measured weather"
        lines.append(
            f"Weather today ({kind}): {weather.condition.value}, "
            f"{weather.min_temperature_c:.0f} to {weather.max_temperature_c:.0f} C, "
            f"{weather.precipitation_mm:.1f} mm precipitation, "
            f"{weather.mean_daytime_cloud_cover:.0f} percent cloud"
        )
    # the state carries the pot size only: a range with no size preset rests on the assumed pot
    lines.extend(render_advice(state.guards, range_is_estimate=state.pot_size is PotSize.unknown))
    return "\n".join(lines)


class SqlDecisionAdvisor:
    def __init__(
        self,
        *,
        gateway: Gateway,
        dossiers: Dossiers,
        routes: Mapping[Route, RouteSpec] = ROUTES,
        binding: Binding | None = None,
    ) -> None:
        self._gateway = gateway
        self._dossiers = dossiers
        self._spec = routes[Route.daily_decision]
        self._binding = binding or Binding(
            load_prompt(PROMPT_SHARED),
            latest_prompt(self._spec.prompt_name),
            DecisionOutput,
        )

    async def advise(self, state: EvaluationState) -> DecisionProposal | AdvisorFailure:
        try:
            dossier = await self._dossiers.ensure(state.plant_id)
        except DateGuardViolation:  # a volatile value reached the dossier: the non-model path
            logger.error("daily_decision dossier refused", extra={"plant_id": int(state.plant_id)})
            return self._failure(state, "invalid_output")
        parts = Parts(
            dossier=dossier.text,
            input_text=state_text(state),
            guard=guard_text(state),
            allow=allow_list(dossier.text),
        )
        try:
            result = await self._gateway.run(
                Route.daily_decision,
                parts,
                binding=self._binding,
                postprocess=schema.clamp_decision(),
                ctx=CallContext(plant_id=state.plant_id),
            )
        except AIUnavailable:
            return self._failure(state, "unavailable")
        except AIRequestRejected:  # logged at error level by the gateway
            return self._failure(state, "rejected")
        except (
            DateGuardViolation,
            LayoutError,
        ):  # a bug in a prompt or the dossier: the non-model path
            logger.error(
                "daily_decision request not built", extra={"plant_id": int(state.plant_id)}
            )
            return self._failure(state, "invalid_output")
        output = result.output
        if not result.ok or not isinstance(output, DecisionOutput):
            reason: Reason = (
                "refused"
                if result.outcome == "refused"
                else "truncated"
                if result.outcome == "truncated"
                else "invalid_output"
            )
            return self._failure(state, reason, result.refusal_category, result.ai_call_id)
        if result.ai_call_id is None:
            logger.error("daily_decision answered without a ledger row")
        return DecisionProposal(
            kind="proposal",
            plant_id=state.plant_id,
            local_date=state.local_date,
            plant_revision=state.plant_revision,
            care_state_revision=state.care_state_revision,
            action=output.action,
            due_in_days=output.due_in_days,
            urgency=output.urgency,
            amount_ml=output.amount_ml,
            technique_hint=output.technique_hint,
            reason=output.reason,
            confidence=output.confidence,
            review_in_days=output.review_in_days,
            extra_tasks=tuple(
                ExtraTask(kind=t.kind, due_in_days=t.due_in_days, note=t.note)
                for t in output.extra_tasks
            ),
            status_suggestion=output.status_suggestion,
            question=output.question,
            clamped_fields=result.clamped_fields,
            served_model=result.served_model or self._spec.model,
            fallback_served=result.fallback_served,
            ai_call_id=result.ai_call_id if result.ai_call_id is not None else NO_LEDGER_ROW,
        )

    @staticmethod
    def _failure(
        state: EvaluationState,
        reason: Reason,
        category: str | None = None,
        call_id: AiCallId | None = None,
    ) -> AdvisorFailure:
        return AdvisorFailure(
            kind="failure",
            plant_id=state.plant_id,
            local_date=state.local_date,
            reason=reason,
            refusal_category=category,
            ai_call_id=call_id,
        )

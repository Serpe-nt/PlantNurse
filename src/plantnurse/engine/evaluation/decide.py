"""Turning a proposal (the advisor's or the estimator's) into a guarded, clamped decision."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from plantnurse.domain.engine import (
    Decision,
    EvaluationState,
    ExtraTask,
    GuardedAdvice,
    GuardOverride,
    guard_action,
)
from plantnurse.domain.enums import (
    DecisionAction,
    DecisionSource,
    GrowingMedium,
    PlantStatus,
    Urgency,
)
from plantnurse.domain.ids import DecisionId, PlantId
from plantnurse.engine import constants as k
from plantnurse.engine.guards.rules import G_REVIEW_CAP, WaterVerdict, review_cap

ELLIPSIS = "…"


@dataclass(frozen=True)
class Proposal:
    """What the advisor or the estimator proposes, before guards and clamps."""

    source: DecisionSource
    action: DecisionAction
    due_in_days: int
    urgency: Urgency
    amount_ml: int | None
    technique_hint: str | None
    reason: str
    confidence: float | None
    review_in_days: int
    extra_tasks: tuple[ExtraTask, ...] = ()
    status_suggestion: PlantStatus | None = None
    question: str | None = None
    advisor_clamps: tuple[str, ...] = ()  # clamps the advisor already made and counted


def cut(text: str, limit: int) -> str:
    """At most `limit` characters, cut at a word with an ellipsis."""
    if len(text) <= limit:
        return text
    head = text[: limit - 1]
    space = head.rfind(" ")
    if space > 0:
        head = head[:space]
    return head.rstrip(" ,;:.") + ELLIPSIS


def fallback_proposal(state: EvaluationState) -> Proposal:
    """The estimator's proposal: water on or after the estimated day, a check for a plant with no
    cycle and nothing to count from. Labelled as an estimate."""
    today = state.local_date
    ready = state.estimate.ready_on
    since = state.days_since_watering
    if state.medium is GrowingMedium.water_culture:
        interval = state.estimate.interval_days
        due_now = since is None or since >= interval
        action = DecisionAction.water if due_now else DecisionAction.skip
        days = 0 if due_now else max(0, round(interval - (since or 0)))
        reason = (
            "A water change is due on its interval (estimate)."
            if due_now
            else "Water change not due yet (estimate)."
        )
    elif ready is None:
        action, days = DecisionAction.check_first, 0
        reason = "No watering to count from yet: check first (estimate)."
    elif ready <= today:
        action, days = DecisionAction.water, 0
        reason = "Probably ready for water by now (estimate)."
    else:
        action, days = DecisionAction.skip, (ready - today).days
        reason = f"Probably ready by {ready:%a} {ready.day} {ready:%b} (estimate)."
    return Proposal(
        source=DecisionSource.fallback,
        action=action,
        due_in_days=days,
        urgency=Urgency.routine,
        amount_ml=None,
        technique_hint=None,
        reason=reason,
        confidence=None,
        review_in_days=days if action is DecisionAction.skip and days else k.FALLBACK_REVIEW_DAYS,
    )


def _clamp(value: int, bounds: tuple[int, int]) -> int:
    return min(bounds[1], max(bounds[0], value))


def build_decision(
    *,
    proposal: Proposal,
    advice: GuardedAdvice,
    verdict: WaterVerdict,
    status: PlantStatus,
    today: date,
    now: datetime,
    input_hash: str,
) -> tuple[Decision, tuple[str, ...]]:
    """Apply the guards to the facts as they are now, build reason and amount from the guarded
    outcome, clamp and count. Returns the decision (ID 0) and the clamps the engine made."""
    clamps: list[str] = []

    def counted(name: str, value: int, bounds: tuple[int, int]) -> int:
        clamped = _clamp(value, bounds)
        if clamped != value:
            clamps.append(name)
        return clamped

    action = guard_action(proposal.action, advice)
    overrides: list[GuardOverride] = []
    if action is not proposal.action:
        hold = next((h for h in advice.holds if h.kind == "water"), None)
        why = hold.reason if hold else (verdict.reason or "Held by a care guard.")
        overrides.append(
            GuardOverride(
                guard=verdict.guard or "guard",
                from_action=proposal.action,
                to_action=action,
                reason=why,
            )
        )
        reason = cut(why, k.REASON_MAX)
        if reason != why:
            clamps.append("reason")
        due_on = advice.next_on or today
    else:
        reason = cut(proposal.reason, k.REASON_MAX)
        if reason != proposal.reason:
            clamps.append("reason")
        due_on = today + timedelta(days=counted("due_in_days", proposal.due_in_days, k.DUE_DAYS))
    review = counted("review_in_days", proposal.review_in_days, k.REVIEW_DAYS)
    cap = review_cap(status)
    if cap is not None and review > cap:
        review = cap
        clamps.append("review_in_days")
        overrides.append(
            GuardOverride(
                guard=G_REVIEW_CAP,
                from_action=action,
                to_action=action,
                reason=f"A {status.value} plant is reviewed within {cap} day(s).",
            )
        )
    confidence = proposal.confidence
    if confidence is not None:
        low, high = k.CONFIDENCE_RANGE
        if not low <= confidence <= high:
            clamps.append("confidence")
            confidence = min(high, max(low, confidence))
    question = proposal.question
    if question is not None and len(question) > k.QUESTION_MAX:
        question = cut(question, k.QUESTION_MAX)
        clamps.append("question")
    extra = proposal.extra_tasks
    if len(extra) > k.EXTRA_TASKS_MAX:
        extra = extra[: k.EXTRA_TASKS_MAX]
        clamps.append("extra_tasks")
    amount = proposal.amount_ml if action is DecisionAction.water else None
    if amount is not None:
        if advice.amount_range_ml is None:
            # bark, reservoir and water culture give a method with no amount (care-advisor.md rules
            # 6-8): a model-proposed amount has no range to be clamped to, so it is dropped
            amount = None
            clamps.append("amount_ml")
        else:
            low_ml, high_ml = advice.amount_range_ml
            lo = round(k.AMOUNT_RANGE_SHARE[0] * low_ml)
            hi = round(k.AMOUNT_RANGE_SHARE[1] * high_ml)
            if not lo <= amount <= hi:
                amount = min(hi, max(lo, amount))
                clamps.append("amount_ml")
    decision = Decision(
        id=DecisionId(0),
        plant_id=advice.plant_id,
        local_date=today,
        made_at=now,
        source=proposal.source,
        action=action,
        proposed_action=proposal.action,
        due_on=due_on,
        urgency=proposal.urgency,
        amount_ml=amount,
        technique_hint=advice.technique if action is DecisionAction.water else None,
        reason=reason,
        confidence=confidence,
        review_on=today + timedelta(days=review),
        extra_tasks=extra,
        status_suggestion=proposal.status_suggestion,
        question=question,
        input_hash=input_hash,
        plant_revision=advice.plant_revision,
        care_state_revision=advice.care_state_revision,
        guard_overrides=tuple(overrides),
        clamped_fields=(*proposal.advisor_clamps, *clamps),
        failure_kind=None,
        superseded_at=None,
    )
    return decision, tuple(clamps)


def failure_default(
    *,
    plant_id: PlantId,
    medium: GrowingMedium | None,
    kind: str,
    today: date,
    now: datetime,
    plant_revision: int,
    care_state_revision: int,
) -> Decision:
    """A guarded default for a plant whose evaluation failed: check first (skip for water culture,
    which is never checked), tried again tomorrow."""
    culture = medium is GrowingMedium.water_culture
    return Decision(
        id=DecisionId(0),
        plant_id=plant_id,
        local_date=today,
        made_at=now,
        source=DecisionSource.failure_default,
        action=DecisionAction.skip if culture else DecisionAction.check_first,
        proposed_action=None,
        due_on=today,
        urgency=Urgency.routine,
        amount_ml=None,
        technique_hint=None,
        reason="Could not evaluate this plant today."
        if culture
        else "Could not evaluate this plant today: check it first.",
        confidence=None,
        review_on=today + timedelta(days=k.FAILURE_REVIEW_DAYS),
        extra_tasks=(),
        status_suggestion=None,
        question=None,
        input_hash="",
        plant_revision=plant_revision,
        care_state_revision=care_state_revision,
        guard_overrides=(),
        clamped_fields=(),
        failure_kind=kind,
        superseded_at=None,
    )

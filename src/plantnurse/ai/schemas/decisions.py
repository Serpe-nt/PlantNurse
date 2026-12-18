"""Routes `daily_decision`, `photo_compare` and `weekly_review`: output models, wire schemas and clamps
(ai-routes.md 3.4, 10 and DecisionAdvisor rule 4). Limits live here in code, never in a schema.
"""

from __future__ import annotations

from functools import cache
from typing import Any, Final

from pydantic import BaseModel

from plantnurse.ai.clamp import CONFIDENCE, HEALTH_DIGEST_CHARS, Clamps
from plantnurse.ai.gateway import Postprocess
from plantnurse.ai.structured import check_schema, schema_hash, wire_schema
from plantnurse.domain.ai import CompareOutput, DecisionOutput, ExtraTaskOut, WeeklyReviewOutput
from plantnurse.domain.enums import CHORE_KINDS, ComparisonOutcome

# --- starting values (DecisionAdvisor rule 4); every one is listed in the T36 report ---------------
REASON_CHARS: Final = 140  # starting value: decision reason, cut at a word with an ellipsis
QUESTION_CHARS: Final = 200  # starting value: decision question, same way
DUE_IN_DAYS: Final = (0, 30)  # starting value: decision due_in_days (0 is today)
REVIEW_IN_DAYS: Final = (1, 14)  # starting value: days to the next review
AMOUNT_ML: Final = (0, 5_000)  # starting value: water amount
MAX_EXTRA_TASKS: Final = 3  # starting value (the contract's 3; the brief said five)
EXTRA_DUE_IN_DAYS: Final = (0, 30)  # starting value: each extra task's due_in_days
TECHNIQUE_HINT_CHARS: Final = (
    300  # starting value: decision technique_hint, cut at a word (QA round 8)
)
EXTRA_NOTE_CHARS: Final = 300  # starting value: each extra task's note, same way (QA round 8)
COMPARE_TEXT_CHARS: Final = (
    600  # starting value: photo_compare evidence and retake_hint (both reach one Telegram page)
)
# -------------------------------------------------------------------------------------------------


@cache
def wire(model: type[BaseModel]) -> tuple[dict[str, Any], str]:
    """The wire schema of a route output model (checked: no limits, no recursion) and its hash."""
    schema = wire_schema(model)
    check_schema(schema)
    return schema, schema_hash(schema)


def clamp_decision() -> Postprocess:
    """The gateway `postprocess` of one daily_decision call; field names as in DecisionAdvisor rule 4."""

    def run(parsed: BaseModel) -> tuple[BaseModel, tuple[str, ...]]:
        assert isinstance(parsed, DecisionOutput)
        clamps = Clamps()
        reason = clamps.text("reason", parsed.reason, REASON_CHARS)
        question = (
            None
            if parsed.question is None or not parsed.question.strip()  # a blank question is none
            else clamps.text("question", parsed.question, QUESTION_CHARS)
        )
        due = clamps.number("due_in_days", parsed.due_in_days, *DUE_IN_DAYS)
        review = clamps.number("review_in_days", parsed.review_in_days, *REVIEW_IN_DAYS)
        amount = (
            None
            if parsed.amount_ml is None
            else clamps.number("amount_ml", parsed.amount_ml, *AMOUNT_ML)
        )
        confidence = clamps.number("confidence", parsed.confidence, *CONFIDENCE)
        hint = (
            None
            if parsed.technique_hint is None
            else clamps.text("technique_hint", parsed.technique_hint, TECHNIQUE_HINT_CHARS)
        )
        chores = tuple(t for t in parsed.extra_tasks if t.kind in CHORE_KINDS)
        if len(chores) != len(parsed.extra_tasks):
            clamps.note("extra_tasks.kind")
        kept = clamps.keep("extra_tasks", chores, MAX_EXTRA_TASKS)
        tasks = tuple(
            ExtraTaskOut(
                kind=t.kind,
                due_in_days=clamps.number(
                    "extra_tasks.due_in_days", t.due_in_days, *EXTRA_DUE_IN_DAYS
                ),
                note=clamps.text("extra_tasks.note", t.note, EXTRA_NOTE_CHARS),
            )
            for t in kept
        )
        return parsed.model_copy(
            update={
                "reason": reason,
                "question": question,
                "due_in_days": due,
                "review_in_days": review,
                "amount_ml": amount,
                "confidence": confidence,
                "technique_hint": hint,
                "extra_tasks": tasks,
            }
        ), clamps.result()

    return run


def clamp_compare() -> Postprocess:
    """`inconclusive_reason` is `other` when the outcome is inconclusive and none is given, else None;
    `evidence` and `retake_hint` to 600 characters, cut at a word with an ellipsis."""

    def run(parsed: BaseModel) -> tuple[BaseModel, tuple[str, ...]]:
        assert isinstance(parsed, CompareOutput)
        clamps = Clamps()
        inconclusive = parsed.outcome is ComparisonOutcome.inconclusive
        reason = (parsed.inconclusive_reason or "other") if inconclusive else None
        if reason != parsed.inconclusive_reason:
            clamps.note("inconclusive_reason")
        evidence = clamps.text("evidence", parsed.evidence, COMPARE_TEXT_CHARS)
        hint = parsed.retake_hint
        if hint is not None:
            hint = clamps.text("retake_hint", hint, COMPARE_TEXT_CHARS)
        fields = clamps.result()
        if not fields:
            return parsed, ()
        update = {"inconclusive_reason": reason, "evidence": evidence, "retake_hint": hint}
        return parsed.model_copy(update=update), fields

    return run


def clamp_review() -> Postprocess:
    """`health_digest` to 600 characters, cut at a word with an ellipsis."""

    def run(parsed: BaseModel) -> tuple[BaseModel, tuple[str, ...]]:
        assert isinstance(parsed, WeeklyReviewOutput)
        clamps = Clamps()
        digest = clamps.text("health_digest", parsed.health_digest, HEALTH_DIGEST_CHARS)
        return parsed.model_copy(update={"health_digest": digest}), clamps.result()

    return run

"""Route `diagnose`: the output model, its wire schema and its clamps (ai-routes.md 3.4 and 10).

The plan clamp is shared with `rescue_plan` (src/plantnurse/ai/schemas/rescue.py).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from plantnurse.ai.clamp import (
    CONFIDENCE,
    FOLLOW_UP_DAYS,
    MAX_DIAGNOSE_CAUSES,
    MAX_STAGES,
    STAGE_DAY_OFFSET,
    Clamps,
)
from plantnurse.ai.gateway import Postprocess
from plantnurse.ai.structured import check_schema, schema_hash, wire_schema
from plantnurse.domain.ai import DiagnoseOutput
from plantnurse.domain.enums import IssueKey
from plantnurse.domain.services import DiagnosisContent, PlanStage, StagedPlan

OUTPUT_MODEL = DiagnoseOutput


def wire() -> tuple[dict[str, Any], str]:
    """The wire schema of the route (checked: no limits, no recursion) and its hash."""
    schema = wire_schema(OUTPUT_MODEL)
    check_schema(schema)
    return schema, schema_hash(schema)


def clamp_plan(clamps: Clamps, plan: StagedPlan | None) -> StagedPlan | None:
    """At most 8 stages, each day offset 0 to 60, sorted by day offset (stable)."""
    if plan is None:
        return None
    kept = clamps.keep("stages", plan.stages, MAX_STAGES)
    fixed: list[PlanStage] = [
        s.model_copy(
            update={
                "day_offset": clamps.number("stages.day_offset", s.day_offset, *STAGE_DAY_OFFSET)
            }
        )
        for s in kept
    ]
    ordered = sorted(fixed, key=lambda s: s.day_offset)  # stable: ties keep the model's order
    if ordered != fixed:
        clamps.note("stages")
    return plan.model_copy(update={"stages": tuple(ordered)})


def clamp_content(clamps: Clamps, content: DiagnosisContent) -> DiagnosisContent:
    causes = clamps.keep("causes", content.causes, MAX_DIAGNOSE_CAUSES)
    follow_up = content.follow_up
    if follow_up is not None:
        days = clamps.number("follow_up.due_in_days", follow_up.due_in_days, *FOLLOW_UP_DAYS)
        follow_up = follow_up.model_copy(update={"due_in_days": days})
    pest_type = content.pest_type
    pests = content.issue_key is IssueKey.pests or any(c.issue is IssueKey.pests for c in causes)
    if pest_type is not None and not pests:
        clamps.note("pest_type")
        pest_type = None
    return content.model_copy(
        update={
            "causes": causes,
            "follow_up": follow_up,
            "pest_type": pest_type,
            "staged_plan": clamp_plan(clamps, content.staged_plan),
        }
    )


def clamp() -> Postprocess:
    """The gateway `postprocess` of one diagnose call."""

    def run(parsed: BaseModel) -> tuple[BaseModel, tuple[str, ...]]:
        assert isinstance(parsed, DiagnoseOutput)
        clamps = Clamps()
        content = clamp_content(clamps, parsed.content)
        confidence = clamps.number("confidence", parsed.confidence, *CONFIDENCE)
        return parsed.model_copy(
            update={"content": content, "confidence": confidence}
        ), clamps.result()

    return run

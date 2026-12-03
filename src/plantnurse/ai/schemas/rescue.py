"""Route `rescue_plan`: two output models (rescue, second opinion), their wire schemas and clamps."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from plantnurse.ai.clamp import Clamps
from plantnurse.ai.gateway import Postprocess
from plantnurse.ai.schemas.diagnose import clamp_plan
from plantnurse.ai.structured import check_schema, schema_hash, wire_schema
from plantnurse.domain.ai import RescueOutput, SecondOpinionOutput

RESCUE_MODEL = RescueOutput
OPINION_MODEL = SecondOpinionOutput


def _wire(model: type[BaseModel]) -> tuple[dict[str, Any], str]:
    schema = wire_schema(model)
    check_schema(schema)
    return schema, schema_hash(schema)


def wire_rescue() -> tuple[dict[str, Any], str]:
    return _wire(RESCUE_MODEL)


def wire_opinion() -> tuple[dict[str, Any], str]:
    return _wire(OPINION_MODEL)


def clamp_rescue() -> Postprocess:
    def run(parsed: BaseModel) -> tuple[BaseModel, tuple[str, ...]]:
        assert isinstance(parsed, RescueOutput)
        clamps = Clamps()
        plan = clamp_plan(clamps, parsed.plan)
        assert plan is not None
        return parsed.model_copy(update={"plan": plan}), clamps.result()

    return run


def clamp_opinion() -> Postprocess:
    """Clamps the revised plan. `diagnosis_holds = False` with no revised cause is invalid output
    (ai-routes.md 9): raising here makes the gateway report `invalid_output`."""

    def run(parsed: BaseModel) -> tuple[BaseModel, tuple[str, ...]]:
        assert isinstance(parsed, SecondOpinionOutput)
        opinion = parsed.opinion
        if not opinion.diagnosis_holds and opinion.revised_cause is None:
            raise ValueError("a revised cause is required when the diagnosis does not hold")
        clamps = Clamps()
        plan = clamp_plan(clamps, opinion.revised_plan)
        return (
            parsed.model_copy(
                update={"opinion": opinion.model_copy(update={"revised_plan": plan})}
            ),
            clamps.result(),
        )

    return run

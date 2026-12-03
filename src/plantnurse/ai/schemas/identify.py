"""Route `identify`: the output model, its wire schema and its clamps (ai-routes.md 3.4 and 10)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from plantnurse.ai.clamp import MAX_IDENTIFY_CANDIDATES, Clamps
from plantnurse.ai.gateway import Postprocess
from plantnurse.ai.species import normalise
from plantnurse.ai.structured import check_schema, schema_hash, wire_schema
from plantnurse.domain.ai import IdentifyOutput
from plantnurse.domain.enums import ViewType

OUTPUT_MODEL = IdentifyOutput


def wire() -> tuple[dict[str, Any], str]:
    """The wire schema of the route (checked: no limits, no recursion) and its hash."""
    schema = wire_schema(OUTPUT_MODEL)
    check_schema(schema)
    return schema, schema_hash(schema)


def clamp(photo_count: int) -> Postprocess:
    """The gateway `postprocess` of one call: candidates (nameless dropped, sorted by confidence, at most
    3), confidence 0 to 1, `view_types` cut or padded with unknown to the number of photos."""

    def run(parsed: BaseModel) -> tuple[BaseModel, tuple[str, ...]]:
        assert isinstance(parsed, IdentifyOutput)
        clamps = Clamps()
        named = []
        for c in parsed.candidates:
            if not normalise(c.scientific_name):
                clamps.note("candidates")  # a candidate with no usable name
                continue
            named.append(
                c.model_copy(
                    update={"confidence": clamps.number("confidence", c.confidence, 0.0, 1.0)}
                )
            )
        ordered = sorted(named, key=lambda c: -c.confidence)  # stable: ties keep the model's order
        if ordered != named:
            clamps.note("candidates")
        kept = clamps.keep("candidates", tuple(ordered), MAX_IDENTIFY_CANDIDATES)
        views = parsed.view_types
        if len(views) != photo_count:
            clamps.note("view_types")
            views = (*views, *([ViewType.unknown] * photo_count))[:photo_count]
        return parsed.model_copy(update={"candidates": kept, "view_types": views}), clamps.result()

    return run

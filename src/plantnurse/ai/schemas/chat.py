"""Routes `guard_check`, `router` and `summarise`: wire schemas and the summarise clamps (ai-routes.md 3.4, 9, 10).

The schemas carry no limits; the summary length, the suggestion count and the validity of each proposed
update are enforced here, after parsing, and every change is counted on the ledger row.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from plantnurse.ai.clamp import MAX_SUGGESTIONS, SUMMARY_CHARS, Clamps
from plantnurse.ai.conversations import NewSuggestion, Payload
from plantnurse.ai.gateway import Postprocess
from plantnurse.ai.structured import check_schema, schema_hash, wire_schema
from plantnurse.domain.ai import GuardCheckOutput, RouterOutput, SuggestedUpdate, SummariseOutput
from plantnurse.domain.enums import SuggestionKind

OUTPUT_MODELS: dict[str, type[BaseModel]] = {
    "guard_check": GuardCheckOutput,
    "router": RouterOutput,
    "summarise": SummariseOutput,
}


def wire(route: str) -> tuple[dict[str, Any], str]:
    """The wire schema of the route (checked: no limits, no recursion) and its hash."""
    schema = wire_schema(OUTPUT_MODELS[route])
    check_schema(schema)
    return schema, schema_hash(schema)


def payload_of(update: SuggestedUpdate) -> Payload | None:
    """The payload matching the update's kind, or None when the update is not valid: the field of its kind
    must be set and the other three must not, and a plant fact sets exactly one of its fields."""
    fields: dict[SuggestionKind, Payload | None] = {
        SuggestionKind.plant_fact: update.plant_fact,
        SuggestionKind.care_entry: update.care_entry,
        SuggestionKind.symptom: update.symptom,
        SuggestionKind.status: update.status,
    }
    payload = fields[update.kind]
    if payload is None or sum(v is not None for v in fields.values()) != 1:
        return None
    if (
        update.plant_fact is not None
        and sum(v is not None for v in update.plant_fact.model_dump().values()) != 1
    ):
        return None
    return payload


def clamp() -> Postprocess:
    """The gateway `postprocess` of one summarise call: the summary cut at a word, invalid proposals
    dropped (each counted), at most five kept."""

    def run(parsed: BaseModel) -> tuple[BaseModel, tuple[str, ...]]:
        assert isinstance(parsed, SummariseOutput)
        clamps = Clamps()
        valid: list[SuggestedUpdate] = []
        for update in parsed.suggestions:
            if payload_of(update) is None:
                clamps.note("suggestions")
            else:
                valid.append(update)
        kept = clamps.keep("suggestions", tuple(valid), MAX_SUGGESTIONS)
        summary = clamps.text("summary", parsed.summary, SUMMARY_CHARS)
        return parsed.model_copy(update={"summary": summary, "suggestions": kept}), clamps.result()

    return run


def new_suggestions(output: SummariseOutput) -> list[NewSuggestion]:
    out: list[NewSuggestion] = []
    for update in output.suggestions:
        payload = payload_of(update)
        if payload is not None:
            out.append(NewSuggestion(update.kind, payload))
    return out

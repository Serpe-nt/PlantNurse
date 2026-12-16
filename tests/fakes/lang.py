"""Fakes answer in English; asked for another language they mark every display text with its
language ("[uk] ..."), so a test can see the caller passed the reader's language (i18n.md section 4).
Ukrainian wording itself is tested against the real implementations."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from plantnurse.domain.enums import Language

# The display texts of the engine and care DTOs; names, keys and codes are not marked.
TEXT_FIELDS = frozenset(
    {
        "text",
        "summary",
        "reason",
        "label",
        "question",
        "note",
        "headline",
        "line",
        "wording",
        "words",
        "held_reason",
        "standing_instructions",
        "short",
        "method_hint",
        "technique",
        "technique_method",
        "technique_hint",
        "scorch_warning",
        "not_yet_label",
        "fix",
        "explanation",
        "amount_note",
    }
)


def mark[T](lang: Language, value: T) -> T:
    """The value with every display-text field prefixed "[<lang>] "; English is returned unchanged."""
    if lang is Language.en:
        return value
    return _walk(f"[{lang}] ", value)  # type: ignore[no-any-return]


def _walk(prefix: str, value: Any) -> Any:
    if isinstance(value, BaseModel):
        update = {}
        for name in type(value).model_fields:
            field = getattr(value, name)
            if isinstance(field, str) and name in TEXT_FIELDS:
                update[name] = prefix + field
            elif isinstance(field, (BaseModel, tuple, list)):
                update[name] = _walk(prefix, field)
        return value.model_copy(update=update)
    if isinstance(value, (tuple, list)):
        return type(value)(_walk(prefix, v) for v in value)
    if isinstance(value, dict):
        return {k: _walk(prefix, v) for k, v in value.items()}
    return value

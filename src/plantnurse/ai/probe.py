"""Model probe for scripts/doctor.py (ai-routes.md 14): is each model ID served to this key?"""

from __future__ import annotations

import anthropic
from anthropic import AsyncAnthropic
from pydantic import BaseModel


class ModelCheck(BaseModel):
    model: str
    ok: bool
    detail: str  # "found", or the SDK error type name; never a key or a body


async def check_models(
    client: AsyncAnthropic, models: tuple[str, ...] = ("claude-sonnet-5-5", "claude-opus-5-5")
) -> tuple[ModelCheck, ...]:
    """`models.retrieve` costs no tokens."""
    out: list[ModelCheck] = []
    for model in models:
        try:
            await client.models.retrieve(model)
        except anthropic.APIError as exc:
            out.append(ModelCheck(model=model, ok=False, detail=type(exc).__name__))
        else:
            out.append(ModelCheck(model=model, ok=True, detail="found"))
    return tuple(out)

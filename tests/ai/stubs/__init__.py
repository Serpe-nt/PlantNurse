"""Stub prompts, schemas and canned inputs for every route (the feature tasks add the real ones).

`binding(route)` pairs block A (the real shared_v1) with a one-line stub R and a stub output model;
`parts(route)` is a canned input of the shape the route's table row names.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from plantnurse.ai import fence
from plantnurse.ai.gateway import CHAT_ROUTES, Binding
from plantnurse.ai.layout import Image, Parts, PromptText, load_prompt
from plantnurse.ai.routes import PROMPT_SHARED, ROUTES
from plantnurse.domain.enums import Route

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(32))  # not a real picture: the gateway never decodes it
GUARDED = {
    Route.diagnose,
    Route.rescue_plan,
    Route.daily_decision,
    Route.chat,
    Route.general_chat,
    Route.weekly_review,
}
WITH_DOSSIER = set(Route) - {
    Route.identify,
    Route.species_profile,
    Route.general_chat,
    Route.guard_check,
    Route.router,
    Route.summarise,
}


class StubOut(BaseModel):
    answer: str
    score: float
    tags: tuple[str, ...]


def stub_out(**changes: Any) -> StubOut:
    return StubOut(**{"answer": "stub answer", "score": 0.5, "tags": ("a", "b"), **changes})


def r_prompt(route: Route) -> PromptText:
    return PromptText(
        f"stub_{route.value}_v1",
        f"# route: {route.value}\n\nStub route prompt for {route.value}. Answer with the stub schema.",
    )


def binding(route: Route) -> Binding:
    model = StubOut if ROUTES[route].output == "structured" else None
    return Binding(load_prompt(PROMPT_SHARED), r_prompt(route), model)


def parts(route: Route, **changes: Any) -> Parts:
    spec = ROUTES[route]
    base: dict[str, Any] = {
        "input_text": fence.fence("note", "user", f"stub input for {route.value}", 500),
        "dossier": "Dossier stub: a fern in a bright room." if route in WITH_DOSSIER else None,
        "images": (Image("image/jpeg", PNG),) if spec.image_cap is not None else (),
        "guard": "Today: stub facts. Guarded advice: check the soil first."
        if route in GUARDED
        else None,
    }
    return Parts(**{**base, **changes})


def reply(body: dict[str, Any]) -> str:
    """The wire fake's answer: valid stub JSON for a structured request, plain text otherwise."""
    if "format" in body.get("output_config", {}):
        return stub_out().model_dump_json()
    return "Hello from the stub."


__all__ = ["CHAT_ROUTES", "GUARDED", "PNG", "StubOut", "binding", "parts", "reply", "stub_out"]

"""Acceptance 1: the route table, every row and cell."""

from __future__ import annotations

import pytest

from plantnurse.ai.routes import (
    DAILY_DECISION_EFFORT,
    GATEWAY_CONCURRENCY,
    ROUTES,
    with_overrides,
)
from plantnurse.domain.enums import CachePolicy, Effort, PhotoSize, Route

S, OP, HK = "claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"
N, M5, M1 = CachePolicy.none, CachePolicy.system_5m, CachePolicy.system_1h_tail_1h
# route: (model, effort, output, streamed, max_tokens, timeout_s, cache, image_cap, prompt_name, outputs)
EXPECTED = {
    Route.identify: (S, Effort.high, "structured", False, 16_000, 120, M5, PhotoSize.px1568, "identify", ("IdentifyOutput",)),
    Route.species_profile: (S, Effort.high, "structured", True, 32_000, 300, M5, None, "species", ("SpeciesProfileOutput",)),
    Route.diagnose: (S, Effort.high, "structured", False, 16_000, 120, M5, PhotoSize.px2576, "diagnose", ("DiagnoseOutput",)),
    Route.rescue_plan: (OP, Effort.high, "structured", True, 32_000, 300, N, PhotoSize.px2576, "rescue", ("RescueOutput", "SecondOpinionOutput")),
    Route.daily_decision: (S, Effort.low, "structured", False, 16_000, 90, M5, None, "decision", ("DecisionOutput",)),
    Route.chat: (S, Effort.low, "text", True, 16_000, 180, M1, PhotoSize.px1568, "chat", ()),
    Route.general_chat: (S, Effort.low, "text", True, 16_000, 180, M1, PhotoSize.px1568, "general_chat", ()),
    Route.guard_check: (S, Effort.low, "structured", False, 16_000, 60, M5, None, "guard_check", ("GuardCheckOutput",)),
    Route.router: (S, Effort.low, "structured", False, 16_000, 30, N, None, "router", ("RouterOutput",)),
    Route.summarise: (S, Effort.low, "structured", False, 16_000, 60, N, None, "summarise", ("SummariseOutput",)),
    Route.photo_compare: (S, Effort.medium, "structured", False, 16_000, 120, M5, PhotoSize.px1568, "compare", ("CompareOutput",)),
    Route.weekly_review: (S, Effort.medium, "structured", False, 16_000, 120, M5, None, "review", ("WeeklyReviewOutput",)),
    Route.translate: (HK, Effort.low, "structured", False, 16_000, 60, N, None, "translate", ("TranslateOutput",)),
}  # fmt: skip


def test_every_route_has_one_entry() -> None:
    assert set(ROUTES) == set(Route) == set(EXPECTED)


@pytest.mark.parametrize("route", list(Route))
def test_every_cell(route: Route) -> None:
    spec = ROUTES[route]
    model, effort, output, streamed, max_tokens, timeout, cache, cap, prompt, outputs = EXPECTED[
        route
    ]
    assert (spec.route, spec.model, spec.effort, spec.output, spec.streamed) == (
        route,
        model,
        effort,
        output,
        streamed,
    )
    assert (spec.max_tokens, spec.timeout_s, spec.cache_policy, spec.image_cap) == (
        max_tokens,
        timeout,
        cache,
        cap,
    )
    assert (spec.prompt_name, spec.output_models) == (prompt, outputs)


def test_no_date_suffixed_model_ids() -> None:
    assert {spec.model for spec in ROUTES.values()} == {S, OP, HK}


def test_the_daily_decision_effort_is_the_one_movable_cell() -> None:
    assert ROUTES[Route.daily_decision].effort == DAILY_DECISION_EFFORT == Effort.low


def test_concurrency_limit_is_four() -> None:
    assert GATEWAY_CONCURRENCY == 4


def test_overrides_copy_the_table() -> None:
    table = with_overrides(
        ROUTES, models={Route.chat: OP}, efforts={Route.daily_decision: Effort.medium}
    )
    assert table[Route.chat].model == OP and ROUTES[Route.chat].model == S
    assert table[Route.daily_decision].effort == Effort.medium
    assert table[Route.router] == ROUTES[Route.router]

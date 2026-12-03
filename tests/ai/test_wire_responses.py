"""Scripted API answers through the real SDK parser into the gateway (round 1, items 3 and 5).

The surface-level fake hands the gateway objects built by hand. These tests script the HTTP body instead
(ai/fake_client.Scripted), so the SDK's own models, discriminated unions and stream accumulator produce what
the gateway reads: a refusal with its category, a fallback-served answer with two attempts, a mid-stream
fallback, an iteration with no model. Each asserts the typed result and the ledger row.
"""

from __future__ import annotations

from typing import Any

import pytest

from plantnurse.ai.fake_client import (
    Scripted,
    WireLog,
    fallback_block,
    iteration,
    text_block,
    wire_client,
)
from plantnurse.ai.gateway import Discard, Gateway, RouteResult
from plantnurse.ai.ledger import Ledger
from plantnurse.clock import ManualClock
from plantnurse.container import Database
from plantnurse.domain.ai import FallbackNotice, TextDelta
from plantnurse.domain.enums import Route
from tests.ai import stubs
from tests.ai.conftest import call_rows

S, S_FALLBACK = "claude-sonnet-5-5", "claude-sonnet-5"
JSON_OK = stubs.stub_out().model_dump_json()


def wired(ledger: Ledger, clock: ManualClock, answer: Scripted) -> tuple[Gateway, WireLog]:
    client, log = wire_client(stubs.reply, lambda body: answer)
    return Gateway(client, ledger, clock), log


async def stream_all(gateway: Gateway, route: Route) -> list[Any]:
    items = gateway.stream(route, stubs.parts(route), binding=stubs.binding(route))
    return [item async for item in items]


async def test_a_refusal_with_a_category_is_a_typed_result_and_a_row(
    ledger: Ledger, manual_clock: ManualClock, db: Database
) -> None:
    answer = Scripted(
        (),
        stop_reason="refusal",
        stop_details={"type": "refusal", "category": "bio", "explanation": "text is never stored"},
        input_tokens=100,
        output_tokens=5,
    )
    gateway, _ = wired(ledger, manual_clock, answer)
    result = await gateway.run(
        Route.diagnose, stubs.parts(Route.diagnose), binding=stubs.binding(Route.diagnose)
    )
    assert (result.outcome, result.output, result.stop_reason) == ("refused", None, "refusal")
    assert result.ai_call_id is not None
    assert result.refusal_category == "bio" and not result.fallback_served
    assert result.served_model == S and not result.discard_partial
    (row,) = await call_rows(db)
    assert (row.stop_reason, row.refusal_category, row.error_kind) == ("refusal", "bio", "refused")
    assert (row.served_model, row.fallback_served) == (S, False)
    assert row.cost_micros == 100 * 2 + 5 * 10 and not row.cost_unknown


async def test_a_fallback_served_answer_sums_both_attempts_at_their_own_prices(
    ledger: Ledger, manual_clock: ManualClock, db: Database
) -> None:
    answer = Scripted(
        (fallback_block(S, S_FALLBACK, "bio"), text_block(JSON_OK)),
        model=S_FALLBACK,
        iterations=(
            iteration("message", S, input_tokens=100, output_tokens=5),
            iteration(
                "fallback_message", S_FALLBACK, input_tokens=100, output_tokens=50, read=1000
            ),
        ),
    )
    gateway, _ = wired(ledger, manual_clock, answer)
    result = await gateway.run(
        Route.diagnose, stubs.parts(Route.diagnose), binding=stubs.binding(Route.diagnose)
    )
    assert result.ok and result.output == stubs.stub_out()
    assert result.fallback_served and result.served_model == S_FALLBACK
    (row,) = await call_rows(db)
    assert (row.requested_model, row.served_model, row.fallback_served) == (S, S_FALLBACK, True)
    assert (row.input_tokens, row.output_tokens, row.cache_read_tokens) == (200, 55, 1000)
    # sonnet-5-5: 100*2 + 5*10; sonnet-5: 100*2 + 50*10 + 1000*0.20
    assert row.cost_micros == 250 + 900 and not row.cost_unknown


async def test_a_refusal_after_a_fallback_is_refused_not_fallback_served(
    ledger: Ledger, manual_clock: ManualClock, db: Database
) -> None:
    answer = Scripted(
        (fallback_block(S, S_FALLBACK, "cyber"),),
        model=S_FALLBACK,
        stop_reason="refusal",
        stop_details={"type": "refusal", "category": "cyber"},
        iterations=(
            iteration("message", S, input_tokens=100, output_tokens=5),
            iteration("fallback_message", S_FALLBACK, input_tokens=100, output_tokens=5),
        ),
    )
    gateway, _ = wired(ledger, manual_clock, answer)
    result = await gateway.run(
        Route.diagnose, stubs.parts(Route.diagnose), binding=stubs.binding(Route.diagnose)
    )
    assert result.outcome == "refused" and not result.fallback_served
    assert result.refusal_category == "cyber" and result.served_model == S_FALLBACK
    (row,) = await call_rows(db)
    assert (row.refusal_category, row.fallback_served, row.served_model) == (
        "cyber",
        False,
        S_FALLBACK,
    )
    assert row.cost_micros == 250 + (100 * 2 + 5 * 10)


async def test_a_mid_stream_fallback_is_announced_and_recorded(
    ledger: Ledger, manual_clock: ManualClock, db: Database
) -> None:
    answer = Scripted(
        (
            text_block("Partial words from the first model. "),
            fallback_block(S, S_FALLBACK, "general_harms"),
            text_block("The rest of the answer."),
        ),
        iterations=(
            iteration("message", S, input_tokens=100, output_tokens=8),
            iteration("fallback_message", S_FALLBACK, input_tokens=100, output_tokens=20),
        ),
    )
    gateway, log = wired(ledger, manual_clock, answer)
    items = await stream_all(gateway, Route.chat)
    assert log.requests[0].json()["stream"] is True
    kinds = [type(item).__name__ for item in items]
    assert kinds.index("FallbackNotice") > kinds.index("TextDelta")  # the notice is mid-stream
    assert [i.served_model for i in items if isinstance(i, FallbackNotice)] == [S_FALLBACK]
    shown = "".join(i.text for i in items if isinstance(i, TextDelta))
    assert shown == "Partial words from the first model. The rest of the answer."
    assert not any(isinstance(i, Discard) for i in items)
    final = items[-1]
    assert isinstance(final, RouteResult) and final.ok
    assert final.fallback_served and final.served_model == S_FALLBACK
    (row,) = await call_rows(db)
    assert (row.served_model, row.fallback_served, row.stop_reason) == (
        S_FALLBACK,
        True,
        "end_turn",
    )
    assert row.ttft_ms is not None and row.error_kind is None
    assert (row.input_tokens, row.output_tokens) == (200, 28)
    assert row.cost_micros == (100 * 2 + 8 * 10) + (100 * 2 + 20 * 10)  # each at its own price


async def test_a_streamed_refusal_after_text_discards_the_draft(
    ledger: Ledger, manual_clock: ManualClock, db: Database
) -> None:
    answer = Scripted(
        (text_block("A draft that the policy then withdrew."),),
        stop_reason="refusal",
        stop_details={"type": "refusal", "category": "general_harms"},
    )
    gateway, _ = wired(ledger, manual_clock, answer)
    items = await stream_all(gateway, Route.chat)
    assert isinstance(items[-2], Discard)
    final = items[-1]
    assert isinstance(final, RouteResult) and final.outcome == "refused"
    assert final.discard_partial and final.output is None
    (row,) = await call_rows(db)
    assert (row.refusal_category, row.stop_reason) == ("general_harms", "refusal")


async def test_an_iteration_without_a_model_is_priced_at_the_message_model(
    ledger: Ledger, manual_clock: ManualClock, db: Database
) -> None:
    answer = Scripted(
        (text_block(JSON_OK),),
        iterations=(iteration("message", None, input_tokens=100, output_tokens=5),),
    )
    gateway, _ = wired(ledger, manual_clock, answer)
    result = await gateway.run(
        Route.diagnose, stubs.parts(Route.diagnose), binding=stubs.binding(Route.diagnose)
    )
    assert result.ok
    (row,) = await call_rows(db)
    assert row.cost_micros == 100 * 2 + 5 * 10 and not row.cost_unknown


@pytest.mark.parametrize("streamed", [False, True])
async def test_the_sdk_parser_reads_the_scripted_answer_on_both_paths(
    ledger: Ledger, manual_clock: ManualClock, streamed: bool
) -> None:
    route = Route.rescue_plan if streamed else Route.diagnose
    gateway, log = wired(ledger, manual_clock, Scripted((text_block(JSON_OK),)))
    result = await gateway.run(route, stubs.parts(route), binding=stubs.binding(route))
    assert result.ok and log.requests[0].json().get("stream", False) is streamed

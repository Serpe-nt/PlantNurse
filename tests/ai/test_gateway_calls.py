"""Acceptance 8, 9, 15 (ledger half), 18 and the call rules of ai-routes.md 3.5, on the shared fake client."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from pydantic import BaseModel

from plantnurse.ai.clamp import Clamps
from plantnurse.ai.errors import DateGuardViolation
from plantnurse.ai.fence import drain_truncations, fence
from plantnurse.ai.gateway import (
    DIAGNOSTICS_BETA,
    FALLBACK_BETA,
    NO_CONTEXT,
    CallContext,
    Discard,
    Gateway,
    RouteResult,
)
from plantnurse.ai.ledger import Ledger
from plantnurse.ai.ledger_queries import SqlLedgerQueries
from plantnurse.ai.structured import schema_hash, wire_schema
from plantnurse.clock import ManualClock
from plantnurse.container import Database
from plantnurse.domain.ai import FallbackNotice, MonthRef, TextDelta
from plantnurse.domain.enums import Route
from plantnurse.domain.errors import AIError, AIRequestRejected, AIUnavailable
from plantnurse.state import StateHandle
from tests.ai import stubs
from tests.ai.conftest import call_rows, seed_plants
from tests.fakes import claude_client as cc
from tests.fakes.claude_client import FakeClaudeClient, Usage

S, OP = "claude-sonnet-5-5", "claude-opus-5-5"
USAGE = Usage(
    input_tokens=1000,
    cache_write_5m_tokens=2000,
    cache_write_1h_tokens=3000,
    cache_read_tokens=4000,
    output_tokens=500,
)


async def run(
    gateway: Gateway, route: Route, ctx: CallContext = NO_CONTEXT, **parts: Any
) -> RouteResult:
    return await gateway.run(
        route, stubs.parts(route, **parts), binding=stubs.binding(route), ctx=ctx
    )


async def stream_all(gateway: Gateway, route: Route, **parts: Any) -> list[Any]:
    items = gateway.stream(route, stubs.parts(route, **parts), binding=stubs.binding(route))
    return [item async for item in items]


async def test_ok_structured_writes_one_row_with_everything(
    gateway: Gateway, fake: FakeClaudeClient, db: Database
) -> None:
    (plant,) = await seed_plants(db, ["Fern"])
    fake.script("diagnose", cc.ok(stubs.stub_out(), USAGE))
    result = await run(gateway, Route.diagnose, CallContext(plant_id=plant, session_id="s1"))
    assert result.ok and result.output == stubs.stub_out()
    assert result.served_model == S and not result.fallback_served and result.ai_call_id
    (row,) = await call_rows(db)
    assert (row.route, row.requested_model, row.served_model) == (Route.diagnose, S, S)
    assert (row.input_tokens, row.output_tokens) == (1000, 500)
    assert (row.cache_write_5m_tokens, row.cache_write_1h_tokens, row.cache_read_tokens) == (
        2000,
        3000,
        4000,
    )
    assert row.cost_micros == 24_400 and not row.cost_unknown
    assert (row.stop_reason, row.error_kind, row.refusal_category) == ("end_turn", None, None)
    assert row.schema_hash == schema_hash(wire_schema(stubs.StubOut))
    assert (row.prompt_version_shared, row.prompt_version_route) == (
        "shared_v1",
        "stub_diagnose_v1",
    )
    assert (row.plant_id, row.session_id, row.effort.value) == (plant, "s1", "high")
    assert row.latency_ms is not None and row.response_id == result.response_id
    assert row.started_at == await_clock(gateway)


def await_clock(gateway: Gateway) -> Any:
    return gateway._clock.now()


async def test_request_carries_betas_fallbacks_and_the_route_timeout(
    gateway: Gateway, fake: FakeClaudeClient
) -> None:
    fake.script("identify", cc.ok(stubs.stub_out()))
    await run(gateway, Route.identify)
    (req,) = fake.requests
    assert req.surface == "beta.messages.create"
    assert req.betas == (FALLBACK_BETA,) and req.body["fallbacks"] == "default"
    assert req.options == {"timeout": 120.0, "max_retries": 2}
    assert req.body["model"] == S and req.body["output_config"]["effort"] == "high"


async def test_streamed_structured_route_reads_the_final_message(
    gateway: Gateway, fake: FakeClaudeClient, db: Database
) -> None:
    fake.script("rescue_plan", cc.ok(stubs.stub_out(), USAGE))
    result = await run(gateway, Route.rescue_plan)
    assert result.ok and result.output == stubs.stub_out()
    (req,) = fake.requests
    assert req.surface == "beta.messages.stream" and req.options["timeout"] == 300.0
    (row,) = await call_rows(db)
    assert row.requested_model == OP and row.cost_micros == 48_800 and row.ttft_ms is not None


async def test_text_route_streams_deltas_then_the_result(
    gateway: Gateway, fake: FakeClaudeClient, db: Database
) -> None:
    text = "Hello, this is a rather long stub answer for the fern."
    fake.script("chat", cc.ok(text, USAGE))
    items = await stream_all(gateway, Route.chat)
    *deltas, final = items
    assert all(isinstance(d, TextDelta) for d in deltas)
    assert "".join(d.text for d in deltas) == text
    assert isinstance(final, RouteResult) and final.output == text and not final.discard_partial
    (row,) = await call_rows(db)
    assert row.ttft_ms is not None and row.cache_write_1h_tokens == 3000


async def test_chat_requests_carry_diagnostics_and_store_the_answer(
    ledger: Ledger, manual_clock: ManualClock, db: Database
) -> None:
    from plantnurse.ai.fake_client import wire_client

    client, log = wire_client(stubs.reply)
    gateway = Gateway(client, ledger, manual_clock)
    first = await run(gateway, Route.chat)
    second = await run(gateway, Route.chat, CallContext(previous_response_id=first.response_id))
    one, two = (r.json() for r in log.requests)
    assert one["diagnostics"] == {"previous_message_id": None}
    assert two["diagnostics"] == {"previous_message_id": first.response_id}
    assert log.requests[0].betas == (FALLBACK_BETA, DIAGNOSTICS_BETA)
    rows = await call_rows(db)
    assert rows[1].diagnostics == {"cache_miss_reason": {"type": "previous_message_not_found"}}
    assert second.ok


async def test_refusal_before_output(
    gateway: Gateway, fake: FakeClaudeClient, db: Database
) -> None:
    fake.script("identify", cc.refusal("general_harms", usage=Usage(input_tokens=500)))
    result = await run(gateway, Route.identify)
    assert (result.outcome, result.output, result.refusal_category) == (
        "refused",
        None,
        "general_harms",
    )
    (row,) = await call_rows(db)
    assert (row.stop_reason, row.refusal_category, row.error_kind) == (
        "refusal",
        "general_harms",
        "refused",
    )


async def test_refusal_without_a_category(gateway: Gateway, fake: FakeClaudeClient) -> None:
    fake.script("router", cc.refusal(None))
    result = await run(gateway, Route.router)
    assert result.outcome == "refused" and result.refusal_category is None


async def test_refusal_mid_stream_signals_discard(
    gateway: Gateway, fake: FakeClaudeClient, db: Database
) -> None:
    fake.script("chat", cc.refusal("cyber", partial_text="Some partial words before the stop"))
    items = await stream_all(gateway, Route.chat)
    assert any(isinstance(i, TextDelta) for i in items)
    assert isinstance(items[-2], Discard)
    final = items[-1]
    assert isinstance(final, RouteResult) and final.outcome == "refused" and final.discard_partial
    assert final.output is None
    (row,) = await call_rows(db)
    assert (row.stop_reason, row.refusal_category) == ("refusal", "cyber")


async def test_max_tokens_is_truncated_and_never_parsed(
    gateway: Gateway, fake: FakeClaudeClient, db: Database
) -> None:
    fake.script(
        "diagnose", cc.max_tokens(stubs.stub_out().model_dump_json(), Usage(output_tokens=9))
    )
    result = await run(gateway, Route.diagnose)
    assert (result.outcome, result.output, result.stop_reason) == ("truncated", None, "max_tokens")
    (row,) = await call_rows(db)
    assert (row.stop_reason, row.error_kind) == ("max_tokens", "truncated")


@pytest.mark.parametrize("text", ["not json", '{"answer": 1}', "{}", ""])
async def test_invalid_output(
    gateway: Gateway, fake: FakeClaudeClient, db: Database, text: str
) -> None:
    fake.script("diagnose", cc.invalid(text))
    result = await run(gateway, Route.diagnose)
    assert (result.outcome, result.output) == ("invalid_output", None)
    (row,) = await call_rows(db)
    assert (row.stop_reason, row.error_kind) == ("end_turn", "invalid_output")


async def test_empty_text_answer_is_invalid(gateway: Gateway, fake: FakeClaudeClient) -> None:
    fake.script("chat", cc.ok("   "))
    final = (await stream_all(gateway, Route.chat))[-1]
    assert final.outcome == "invalid_output"


async def test_a_fallback_served_answer_records_the_served_model_and_both_attempts(
    gateway: Gateway, fake: FakeClaudeClient, db: Database
) -> None:
    fake.script(
        "diagnose",
        cc.fallback("claude-sonnet-5", cc.ok(stubs.stub_out(), USAGE), declined_usage=USAGE),
    )
    result = await run(gateway, Route.diagnose)
    assert result.ok and result.fallback_served and result.served_model == "claude-sonnet-5"
    (row,) = await call_rows(db)
    assert row.fallback_served and row.served_model == "claude-sonnet-5"
    assert row.requested_model == S and row.input_tokens == 2000  # both attempts
    assert row.cost_micros == 24_400 + (
        2000 + 5000 + 12000 + 800 + 5000
    )  # sonnet, then sonnet-5 at 0.20


async def test_a_refusal_after_a_fallback_is_not_fallback_served(
    gateway: Gateway, fake: FakeClaudeClient
) -> None:
    fake.script("diagnose", cc.fallback("claude-sonnet-5", cc.refusal("bio")))
    result = await run(gateway, Route.diagnose)
    assert result.outcome == "refused" and not result.fallback_served


async def test_a_mid_stream_fallback_passes_text_through_and_records_it(
    gateway: Gateway, fake: FakeClaudeClient, db: Database
) -> None:
    text = "The partial text continues after the switch to the other model."
    fake.script("chat", cc.fallback("claude-sonnet-5", cc.ok(text, USAGE), mid_stream_after=20))
    items = await stream_all(gateway, Route.chat)
    notices = [i for i in items if isinstance(i, FallbackNotice)]
    assert [n.served_model for n in notices] == ["claude-sonnet-5"]
    shown = "".join(i.text for i in items if isinstance(i, TextDelta))
    assert shown == text and not any(isinstance(i, Discard) for i in items)
    final = items[-1]
    assert isinstance(final, RouteResult) and final.output == text and final.fallback_served
    (row,) = await call_rows(db)
    assert row.fallback_served and row.served_model == "claude-sonnet-5"


@pytest.mark.parametrize(
    ("answer", "expected", "kind"),
    [
        (cc.connection_error(), AIUnavailable, "transport"),  # a dropped connection
        (cc.timeout(), AIUnavailable, "unavailable"),
        (cc.rate_limit(), AIUnavailable, "unavailable"),
        (cc.server_error(500), AIUnavailable, "unavailable"),
        (cc.server_error(503), AIUnavailable, "unavailable"),
        (cc.Raises("status", 529), AIUnavailable, "unavailable"),
        *[
            (cc.rejected(code), AIRequestRejected, "rejected")
            for code in (400, 401, 403, 404, 409, 422)
        ],
    ],
)
@pytest.mark.parametrize("route", [Route.diagnose, Route.chat])
async def test_sdk_errors_become_typed_errors_and_a_row(
    gateway: Gateway,
    fake: FakeClaudeClient,
    db: Database,
    route: Route,
    answer: cc.Raises,
    expected: type[AIError],
    kind: str,
) -> None:
    fake.script(route.value, answer)
    with pytest.raises(AIError) as caught:
        await stream_all(gateway, route)
    assert type(caught.value) is expected
    (row,) = await call_rows(db)
    assert (row.error_kind, row.input_tokens, row.served_model) == (kind, 0, None)


async def test_no_client_means_unavailable_without_a_request(
    ledger: Ledger, manual_clock: ManualClock, db: Database
) -> None:
    gateway = Gateway(None, ledger, manual_clock)
    with pytest.raises(AIUnavailable):
        await run(gateway, Route.identify)
    (row,) = await call_rows(db)
    assert row.error_kind == "unavailable"


async def test_date_guard_violation_writes_a_row_and_makes_no_request(
    gateway: Gateway, fake: FakeClaudeClient, db: Database
) -> None:
    with pytest.raises(DateGuardViolation):
        await run(gateway, Route.diagnose, dossier="Watered on 2026-12-01 at 07:55.")
    assert fake.requests == []
    (row,) = await call_rows(db)
    assert row.error_kind == "date_guard" and row.served_model is None


async def test_postprocess_clamps_are_counted_on_the_row(
    gateway: Gateway, fake: FakeClaudeClient, db: Database
) -> None:
    def clamp(out: BaseModel) -> tuple[BaseModel, tuple[str, ...]]:
        assert isinstance(out, stubs.StubOut)
        c = Clamps()
        fixed = out.model_copy(update={"score": c.number("score", out.score, 0.0, 1.0)})
        return fixed, c.result()

    fake.script("diagnose", cc.ok(stubs.stub_out(score=7.5)))
    result = await gateway.run(
        Route.diagnose,
        stubs.parts(Route.diagnose),
        binding=stubs.binding(Route.diagnose),
        postprocess=clamp,
    )
    assert isinstance(result.output, stubs.StubOut) and result.output.score == 1.0
    assert result.clamped_fields == ("score",)
    (row,) = await call_rows(db)
    assert row.clamped_fields == ["score"]


async def test_clamps_reach_the_clamp_counts_by_route_and_field(
    gateway: Gateway, fake: FakeClaudeClient, queries: SqlLedgerQueries
) -> None:
    def clamp(out: BaseModel) -> tuple[BaseModel, tuple[str, ...]]:
        assert isinstance(out, stubs.StubOut)
        c = Clamps()
        c.number("score", out.score, 0.0, 1.0)
        c.text("answer", out.answer, 4)
        return out, c.result()

    for _ in range(2):
        fake.script("diagnose", cc.ok(stubs.stub_out(score=7.5)))
        await gateway.run(
            Route.diagnose,
            stubs.parts(Route.diagnose),
            binding=stubs.binding(Route.diagnose),
            postprocess=clamp,
        )
    rows = await queries.clamp_counts(MonthRef(year=2026, month=12, time_zone="Europe/Berlin"))
    assert [(r.route, r.field, r.count) for r in rows] == [
        (Route.diagnose, "answer", 2),
        (Route.diagnose, "score", 2),
    ]


async def test_a_postprocess_that_rejects_the_value_is_invalid_output(
    gateway: Gateway, fake: FakeClaudeClient
) -> None:
    def refuse(out: BaseModel) -> tuple[BaseModel, tuple[str, ...]]:
        raise ValueError("no")

    fake.script("diagnose", cc.ok(stubs.stub_out()))
    result = await gateway.run(
        Route.diagnose,
        stubs.parts(Route.diagnose),
        binding=stubs.binding(Route.diagnose),
        postprocess=refuse,
    )
    assert result.outcome == "invalid_output"


async def test_concurrency_is_limited(
    fake: FakeClaudeClient, ledger: Ledger, manual_clock: ManualClock
) -> None:
    gateway = Gateway(fake, ledger, manual_clock, concurrency=2)
    gate = fake.hold("diagnose")
    for _ in range(5):
        fake.script("diagnose", cc.ok(stubs.stub_out()))
    tasks = [asyncio.create_task(run(gateway, Route.diagnose)) for _ in range(5)]
    for _ in range(50):
        await asyncio.sleep(0)
    assert gate.waiting == 2 and len(fake.requests) == 2
    gate.release()
    results = await asyncio.gather(*tasks)
    assert all(r.ok for r in results) and len(fake.requests) == 5


async def test_fence_truncations_are_counted_for_the_month(
    gateway: Gateway, fake: FakeClaudeClient, db: Database, state: StateHandle
) -> None:
    drain_truncations()
    fake.script("identify", cc.ok(stubs.stub_out()))
    text = fence("caption", "user", "x" * 400, 300)
    await run(gateway, Route.identify, input_text=text)
    async with db.session() as session:
        assert await state.get(session, "fence_truncations:2026-12") == {"caption": 1}


async def test_count_tokens_uses_the_endpoint(gateway: Gateway, fake: FakeClaudeClient) -> None:
    n = await gateway.count_tokens(
        Route.diagnose, stubs.parts(Route.diagnose), stubs.binding(Route.diagnose)
    )
    assert n > 0 and fake.requests[-1].surface == "messages.count_tokens"
    assert await gateway.count_shared_prompt_tokens(S) > 0
    body = fake.requests[-1].body
    assert len(body["system"]) == 1 and body["model"] == S

"""Criterion 9: whatever the transport or the body does, only AIUnavailable (or AIRequestRejected) comes out.

The real SDK runs over the mock transport (ai/fake_client.py), so these are the exceptions it really
raises: a dropped connection mid-stream, a 200 with a body that is not JSON, malformed event data, a body of
the wrong shape. Each gives AIUnavailable and one error row whose `diagnostics` tells a transport failure
from a malformed response (AiErrorKind has one kind, "unavailable", for both). Cancellation and an early
stop must still propagate untouched.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from typing import Any, cast

import pytest

from plantnurse.ai.fake_client import Raw, Scripted, WireLog, sse_prefix, text_block, wire_client
from plantnurse.ai.gateway import Gateway
from plantnurse.ai.ledger import Ledger
from plantnurse.clock import ManualClock
from plantnurse.container import Database
from plantnurse.domain.ai import TextDelta
from plantnurse.domain.enums import Route
from plantnurse.domain.errors import AIUnavailable
from tests.ai import stubs
from tests.ai.conftest import call_rows

SSE = "text/event-stream"
TEXT = Scripted((text_block("Hello there, this is a streamed answer."),))


def gateway_for(ledger: Ledger, clock: ManualClock, answer: Raw) -> tuple[Gateway, WireLog]:
    client, log = wire_client(stubs.reply, lambda body: answer)
    return Gateway(client, ledger, clock), log


def first_chunks(after: str) -> Raw:
    """Three events (start, block start, first delta), then the connection drops or stalls."""
    body = sse_prefix({"model": "claude-sonnet-5-5"}, TEXT, 3)
    return Raw(body, SSE, after="drop" if after == "drop" else "hang")


CASES: list[tuple[str, Route, Raw, str, str]] = [
    ("drop mid-stream", Route.chat, first_chunks("drop"), "transport", "ReadError"),
    ("not json", Route.diagnose, Raw(b"this is not json"), "malformed", "JSONDecodeError"),
    (
        "bad event data",
        Route.chat,
        Raw(b"event: message_start\ndata: {not json\n\n", SSE),
        "malformed",
        "JSONDecodeError",
    ),
    ("wrong shape streamed", Route.chat, Raw(b'{"foo": 1}'), "malformed", "AssertionError"),
]


@pytest.mark.parametrize(("label", "route", "answer", "failure", "error_type"), CASES)
async def test_a_foreign_failure_is_unavailable_with_one_row(
    ledger: Ledger,
    manual_clock: ManualClock,
    db: Database,
    label: str,
    route: Route,
    answer: Raw,
    failure: str,
    error_type: str,
) -> None:
    gateway, _ = gateway_for(ledger, manual_clock, answer)
    with pytest.raises(AIUnavailable):
        _ = [
            i async for i in gateway.stream(route, stubs.parts(route), binding=stubs.binding(route))
        ]
    (row,) = await call_rows(db)
    assert row.error_kind == "unavailable" and row.served_model is None
    assert row.diagnostics == {"failure": failure, "error_type": error_type}, label


async def test_a_non_streamed_body_of_the_wrong_shape_is_a_typed_result(
    ledger: Ledger, manual_clock: ManualClock, db: Database
) -> None:
    gateway, _ = gateway_for(ledger, manual_clock, Raw(b'{"foo": 1}'))
    route = Route.diagnose
    result = await gateway.run(route, stubs.parts(route), binding=stubs.binding(route))
    # the SDK builds a message with no stop reason: a typed result and a row, never an exception
    assert (result.outcome, result.output, result.stop_reason) == ("invalid_output", None, None)
    (row,) = await call_rows(db)
    assert row.error_kind == "invalid_output" and row.stop_reason is None


async def test_the_other_endpoints_never_raise_a_foreign_exception(
    ledger: Ledger, manual_clock: ManualClock
) -> None:
    for answer in (Raw(b"not json"), Raw(b'{"foo": 1}')):
        gateway, _ = gateway_for(ledger, manual_clock, answer)
        with pytest.raises(AIUnavailable):
            await gateway.count_shared_prompt_tokens("claude-sonnet-5-5")
    gateway, _ = gateway_for(ledger, manual_clock, Raw(b"not json"))
    with pytest.raises(AIUnavailable):
        await gateway.batch_ended("msgbatch_wire_0001")
    with pytest.raises(AIUnavailable):
        await gateway.read_batch(Route.weekly_review, "msgbatch_wire_0001", {})


async def test_cancelling_a_stream_consumer_still_raises_cancelled_error(
    ledger: Ledger, manual_clock: ManualClock, db: Database
) -> None:
    gateway, _ = gateway_for(ledger, manual_clock, first_chunks("hang"))
    seen = asyncio.Event()

    async def consume() -> None:
        route = Route.chat
        async for item in gateway.stream(route, stubs.parts(route), binding=stubs.binding(route)):
            if isinstance(item, TextDelta):
                seen.set()

    task = asyncio.create_task(consume())
    await asyncio.wait_for(seen.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 5)
    assert await call_rows(db) == []  # a cancelled call is not an API failure


async def test_a_consumer_that_stops_early_closes_the_stream_quietly(
    ledger: Ledger, manual_clock: ManualClock, db: Database
) -> None:
    gateway, _ = gateway_for(ledger, manual_clock, first_chunks("hang"))
    route = Route.chat
    items = cast(
        AsyncGenerator[Any],
        gateway.stream(route, stubs.parts(route), binding=stubs.binding(route)),
    )
    assert isinstance(await asyncio.wait_for(anext(items), 5), TextDelta)
    await asyncio.wait_for(items.aclose(), 5)  # GeneratorExit passes through: no error, no row
    assert await call_rows(db) == []

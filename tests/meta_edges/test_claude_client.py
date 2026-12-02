"""FakeClaudeClient: scripted answers, recording, failures and usage, through the SDK-shaped surface."""

from __future__ import annotations

import asyncio

import pytest
from anthropic import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    BadRequestError,
    InternalServerError,
    NotFoundError,
    RateLimitError,
)

from tests.fakes.claude_client import (
    FakeClaudeClient,
    Usage,
    fallback,
    invalid,
    max_tokens,
    ok,
    rate_limit,
    refusal,
    rejected,
    server_error,
    timeout,
    unavailable,
)

SYSTEM = [{"type": "text", "text": "shared"}, {"type": "text", "text": "# route: chat\nrules"}]


def body(route: str = "chat", model: str = "claude-sonnet-5-5") -> dict[str, object]:
    system = [SYSTEM[0], {"type": "text", "text": f"# route: {route}\nrules"}]
    return {
        "model": model,
        "max_tokens": 100,
        "system": system,
        "messages": [{"role": "user", "content": "hi"}],
    }


async def test_a_scripted_answer_is_used_once() -> None:
    client = FakeClaudeClient()
    client.script("chat", ok("Hello", Usage(input_tokens=10, output_tokens=5)))
    message = await client.beta.messages.create(**body())
    assert message.stop_reason == "end_turn"
    assert message.content[0].text == "Hello"
    with pytest.raises(AssertionError, match="unscripted"):
        await client.beta.messages.create(**body())
    assert client.calls("chat") == 2


async def test_match_selects_by_body() -> None:
    client = FakeClaudeClient()
    client.script("chat", ok("B"), match=lambda b: b["model"] == "claude-opus-5-5")
    with pytest.raises(AssertionError):
        await client.beta.messages.create(**body())
    message = await client.beta.messages.create(**body(model="claude-opus-5-5"))
    assert message.content[0].text == "B"


async def test_refusal_and_truncation_stop_reasons() -> None:
    client = FakeClaudeClient()
    client.script("chat", refusal("cyber", partial_text="Part"))
    client.script("chat", max_tokens("Cut"))
    client.script("chat", invalid("not json"))
    refused = await client.beta.messages.create(**body())
    assert refused.stop_reason == "refusal"
    assert refused.stop_details is not None
    assert refused.stop_details.category == "cyber"
    assert (await client.beta.messages.create(**body())).stop_reason == "max_tokens"
    assert (await client.beta.messages.create(**body())).content[0].text == "not json"


async def test_unavailable_raises_the_sdk_error_on_every_surface() -> None:
    client = FakeClaudeClient()
    client.unavailable()
    with pytest.raises(APIConnectionError):
        await client.beta.messages.create(**body())
    with pytest.raises(APIConnectionError):
        async with client.beta.messages.stream(**body()):
            pass
    with pytest.raises(APIConnectionError):
        await client.messages.count_tokens(**body())
    client.available()
    client.script("chat", unavailable())
    with pytest.raises(APIConnectionError):
        await client.beta.messages.create(**body())
    client.script("chat", rate_limit())
    with pytest.raises(RateLimitError):
        await client.beta.messages.create(**body())


async def test_stream_events_come_in_order_and_end_with_the_final_message() -> None:
    client = FakeClaudeClient()
    client.script("chat", ok("A somewhat longer answer that streams in pieces."))
    types = []
    async with client.beta.messages.stream(**body()) as stream:
        async for event in stream:
            types.append(event.type)
        final = await stream.get_final_message()
    assert types[0] == "message_start"
    assert types[-1] == "message_stop"
    assert types.count("content_block_delta") >= 2
    assert final.content[0].text.startswith("A somewhat")


async def test_fallback_adds_a_block_and_iterations() -> None:
    client = FakeClaudeClient()
    client.script("chat", fallback("claude-sonnet-5", ok("Served by the fallback.")))
    message = await client.beta.messages.create(**body())
    assert message.model == "claude-sonnet-5"
    assert [b.type for b in message.content] == ["fallback", "text"]
    assert message.usage.iterations is not None
    assert len(message.usage.iterations) == 2


async def test_usage_totals_add_per_model() -> None:
    client = FakeClaudeClient()
    client.script("chat", ok("a", Usage(input_tokens=100, output_tokens=10)), repeat=True)
    await client.beta.messages.create(**body())
    await client.beta.messages.create(**body())
    totals = client.usage_totals()["claude-sonnet-5-5"]
    assert (totals.input_tokens, totals.output_tokens) == (200, 20)


async def test_requests_are_recorded_in_order() -> None:
    client = FakeClaudeClient()
    client.script("chat", ok("a"), repeat=True)
    client.script("router", ok("b"))
    await client.beta.messages.create(**body("chat"))
    await client.beta.messages.create(**body("router"))
    assert [r.route for r in client.requests] == ["chat", "router"]


async def test_with_options_records_options_and_shares_state() -> None:
    client = FakeClaudeClient()
    client.script("chat", ok("a"), repeat=True)
    view = client.with_options(timeout=5)
    await view.beta.messages.create(**body())
    await client.beta.messages.create(**body())
    deeper = view.with_options(max_retries=0)
    async with deeper.beta.messages.stream(**body()):
        pass
    await view.messages.count_tokens(**body())
    assert [dict(r.options) for r in client.requests] == [
        {"timeout": 5},
        {},
        {"timeout": 5, "max_retries": 0},
        {"timeout": 5},
    ]
    assert view.requests is client.requests
    client.set_available(False)
    with pytest.raises(APIConnectionError):
        await view.beta.messages.create(**body())
    client.set_available(True)
    first = await view.messages.batches.create(requests=[])
    second = await client.messages.batches.create(requests=[])
    assert first.id != second.id


async def test_hold_blocks_until_the_gate_is_released() -> None:
    client = FakeClaudeClient()
    client.script("chat", ok("late"))
    gate = client.hold("chat")
    task = asyncio.create_task(client.beta.messages.create(**body()))
    for _ in range(5):
        await asyncio.sleep(0)
    assert not task.done()
    assert gate.waiting == 1
    gate.release()
    message = await task
    assert message.content[0].text == "late"
    assert gate.waiting == 0
    client.script("chat", ok("after"))
    assert (await client.beta.messages.create(**body())).content[0].text == "after"


async def test_batches_resolve_from_scripted_items() -> None:
    client = FakeClaudeClient()
    client.script_batch("a", ok("A", Usage(input_tokens=5, output_tokens=1)))
    client.script_batch("b", rejected(400))
    batch = await client.messages.batches.create(
        requests=[{"custom_id": "a", "params": body()}, {"custom_id": "b", "params": body()}]
    )
    assert (await client.messages.batches.retrieve(batch.id)).processing_status == "in_progress"
    with pytest.raises(AssertionError, match="finish_batch"):
        await client.messages.batches.results(batch.id)
    client.finish_batch(batch.id)
    assert (await client.messages.batches.retrieve(batch.id)).processing_status == "ended"
    results = [item async for item in await client.messages.batches.results(batch.id)]
    assert [(r.custom_id, r.result.type) for r in results] == [("a", "succeeded"), ("b", "errored")]
    assert results[0].result.message.content[0].text == "A"
    assert isinstance(results[1].result.error, BadRequestError)
    assert client.usage_totals()["claude-sonnet-5-5"].input_tokens == 5
    assert [r.surface for r in client.requests] == [
        "messages.batches.create",
        "messages.batches.retrieve",
        "messages.batches.results",
        "messages.batches.retrieve",
        "messages.batches.results",
    ]
    again = await client.messages.batches.create(requests=[{"custom_id": "zz", "params": body()}])
    with pytest.raises(AssertionError, match="unscripted batch item"):
        client.finish_batch(again.id)


async def test_models_and_count_tokens_answer() -> None:
    client = FakeClaudeClient()
    model = await client.models.retrieve("claude-sonnet-5-5")
    assert model.id == "claude-sonnet-5-5"
    assert model.max_input_tokens > 0
    counted = await client.messages.count_tokens(**body())
    assert counted.input_tokens >= 1
    assert [r.surface for r in client.requests] == ["models.retrieve", "messages.count_tokens"]


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (rejected(400), BadRequestError),
        (rejected(404), NotFoundError),
        (rate_limit(), RateLimitError),
        (server_error(500), InternalServerError),
        (server_error(529), InternalServerError),
        (timeout(), APITimeoutError),
        (rejected(418), APIStatusError),
    ],
)
async def test_scripted_failures_raise_the_sdk_type(
    answer: object, expected: type[Exception]
) -> None:
    client = FakeClaudeClient()
    client.script("chat", answer)  # type: ignore[arg-type]
    with pytest.raises(expected):
        await client.beta.messages.create(**body())


async def test_usage_totals_count_cache_tokens() -> None:
    client = FakeClaudeClient()
    usage = Usage(
        input_tokens=10,
        output_tokens=5,
        cache_write_5m_tokens=100,
        cache_write_1h_tokens=200,
        cache_read_tokens=300,
    )
    client.script("chat", ok("a", usage), repeat=True)
    message = await client.beta.messages.create(**body())
    assert message.usage.cache_creation_input_tokens == 300
    assert message.usage.cache_read_input_tokens == 300
    await client.beta.messages.create(**body())
    totals = client.usage_totals()["claude-sonnet-5-5"]
    assert (totals.calls, totals.input_tokens, totals.output_tokens) == (2, 20, 10)
    assert (
        totals.cache_write_5m_tokens,
        totals.cache_write_1h_tokens,
        totals.cache_read_tokens,
    ) == (200, 400, 600)

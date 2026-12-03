"""A wire-level fake: the real `AsyncAnthropic` SDK over a mock HTTP transport.

The shared `FakeClaudeClient` (tests/fakes/claude_client.py) scripts answers and records the keyword
arguments of each call, which is enough for behaviour tests. It cannot show the bytes the SDK sends, so
this helper adds that: the real SDK serialises the request, a mock transport records the raw body and
headers and answers with a canned message (JSON, or server-sent events when the request streams). A
`Scripted` answer sets the stop reason, the stop details, the content blocks and `usage.iterations`, so
the real SDK parser, not a hand-built object, produces what the gateway reads (refusals, fallbacks).
No network is involved; a unit test never builds a client that can reach one.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

import anthropic
import httpx2
from anthropic import AsyncAnthropic

Reply = Callable[[dict[str, Any]], str]
Script = Callable[[dict[str, Any]], "Scripted | Raw | None"]


@dataclass(frozen=True)
class WireRequest:
    path: str
    headers: dict[str, str]
    body: bytes

    def json(self) -> dict[str, Any]:
        loaded = json.loads(self.body)
        assert isinstance(loaded, dict)
        return loaded

    @property
    def betas(self) -> tuple[str, ...]:
        value = self.headers.get("anthropic-beta", "")
        return tuple(part for part in value.split(",") if part)


def text_block(text: str) -> dict[str, Any]:
    return {"type": "text", "text": text}


def fallback_block(declined: str, served: str, category: str | None) -> dict[str, Any]:
    """The content block that marks where one model's output gives way to the next."""
    return {
        "type": "fallback",
        "from": {"model": declined},
        "to": {"model": served},
        "trigger": {"type": "refusal", "category": category},
    }


def iteration(
    kind: str, model: str | None, *, input_tokens: int = 0, output_tokens: int = 0, read: int = 0
) -> dict[str, Any]:
    """One `usage.iterations` entry: kind is "message" or "fallback_message"; a None model is omitted."""
    entry: dict[str, Any] = {
        "type": kind,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": read,
    }
    if model is not None:
        entry["model"] = model
    return entry


@dataclass(frozen=True)
class Scripted:
    """One scripted answer. `model` is the top-level model of a non-streamed message; a streamed one
    starts on the requested model and a `fallback` block relabels it, as the real API does."""

    content: tuple[dict[str, Any], ...]
    stop_reason: str = "end_turn"
    stop_details: dict[str, Any] | None = None
    model: str | None = None
    input_tokens: int = 100
    output_tokens: int = 10
    iterations: tuple[dict[str, Any], ...] = field(default_factory=tuple)


def _usage(scripted: Scripted, *, final: bool) -> dict[str, Any]:
    usage: dict[str, Any] = {
        "input_tokens": scripted.input_tokens,
        "output_tokens": scripted.output_tokens if final else 1,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
    }
    if final and scripted.iterations:
        usage["iterations"] = list(scripted.iterations)
    return usage


def _message(body: dict[str, Any], scripted: Scripted, *, streaming: bool) -> dict[str, Any]:
    message: dict[str, Any] = {
        "id": "msg_wire_0001",
        "type": "message",
        "role": "assistant",
        "model": body.get("model", "unknown") if streaming else scripted.model or body.get("model"),
        "content": [] if streaming else list(scripted.content),
        "stop_reason": None if streaming else scripted.stop_reason,
        "stop_sequence": None,
        "usage": _usage(scripted, final=not streaming),
    }
    if not streaming and scripted.stop_details is not None:
        message["stop_details"] = scripted.stop_details
    if body.get("diagnostics") is not None:  # a chat request: answer with a diagnostics object
        message["diagnostics"] = {"cache_miss_reason": {"type": "previous_message_not_found"}}
    return message


def _sse(events: list[tuple[str, dict[str, Any]]]) -> bytes:
    return "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events).encode()


def _events(body: dict[str, Any], scripted: Scripted) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = [
        (
            "message_start",
            {"type": "message_start", "message": _message(body, scripted, streaming=True)},
        )
    ]
    for index, block in enumerate(scripted.content):
        if block["type"] == "text":
            half = max(1, len(block["text"]) // 2)  # two deltas, so accumulation is exercised
            pieces = [block["text"][:half], block["text"][half:]]
            start = {"type": "text", "text": ""}
            deltas = [
                (
                    "content_block_delta",
                    {
                        "type": "content_block_delta",
                        "index": index,
                        "delta": {"type": "text_delta", "text": piece},
                    },
                )
                for piece in pieces
                if piece
            ]
        else:  # a block that carries no deltas (the fallback marker)
            start, deltas = block, []
        events.append(
            (
                "content_block_start",
                {"type": "content_block_start", "index": index, "content_block": start},
            )
        )
        events += deltas
        events.append(("content_block_stop", {"type": "content_block_stop", "index": index}))
    delta: dict[str, Any] = {"stop_reason": scripted.stop_reason, "stop_sequence": None}
    if scripted.stop_details is not None:
        delta["stop_details"] = scripted.stop_details
    events.append(
        (
            "message_delta",
            {"type": "message_delta", "delta": delta, "usage": _usage(scripted, final=True)},
        )
    )
    events.append(("message_stop", {"type": "message_stop"}))
    return events


@dataclass(frozen=True)
class Raw:
    """A body sent as is, for answers the API would never send: not JSON, malformed events, or a
    connection that drops or stalls after the last byte (`after`: "drop" raises `httpx2.ReadError`,
    "hang" never ends)."""

    body: bytes
    content_type: str = "application/json"
    status: int = 200
    after: Literal["end", "drop", "hang"] = "end"


def sse_prefix(body: dict[str, Any], scripted: Scripted, events: int) -> bytes:
    """The first `events` server-sent events of a scripted streamed answer."""
    return _sse(_events(body, scripted)[:events])


class _Cut(httpx2.AsyncByteStream):
    def __init__(self, body: bytes, after: Literal["drop", "hang"]) -> None:
        self._body = body
        self._after = after

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield self._body
        if self._after == "hang":
            await asyncio.Event().wait()
        raise httpx2.ReadError("connection dropped")


class WireLog:
    """Records every request. Each is answered by `script(body)` when that returns a `Scripted`, else
    with a canned end_turn message holding `reply(body)`."""

    def __init__(self, reply: Reply, script: Script | None = None) -> None:
        self._reply = reply
        self._script = script
        self.requests: list[WireRequest] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(
            WireRequest(request.url.path, dict(request.headers), bytes(request.content))
        )
        body = json.loads(request.content)
        if request.url.path.endswith("/messages/batches"):
            batch = {
                "id": "msgbatch_wire_0001",
                "type": "message_batch",
                "processing_status": "in_progress",
            }
            return httpx2.Response(200, json=batch)
        scripted = self._script(body) if self._script is not None else None
        if isinstance(scripted, Raw):
            headers = {"content-type": scripted.content_type}
            if scripted.after != "end":
                return httpx2.Response(
                    scripted.status, headers=headers, stream=_Cut(scripted.body, scripted.after)
                )
            return httpx2.Response(scripted.status, headers=headers, content=scripted.body)
        if scripted is None:
            text = self._reply(body)
            scripted = Scripted((text_block(text),), output_tokens=max(1, len(text) // 4))
        if not body.get("stream"):
            return httpx2.Response(200, json=_message(body, scripted, streaming=False))
        return httpx2.Response(
            200,
            content=_sse(_events(body, scripted)),
            headers={"content-type": "text/event-stream"},
        )


def wire_client(reply: Reply, script: Script | None = None) -> tuple[AsyncAnthropic, WireLog]:
    """A real SDK client wired to a mock transport, and the log of what it sent."""
    log = WireLog(reply, script)
    http = anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(log.handle))
    return AsyncAnthropic(api_key="test-key-not-real", http_client=http, max_retries=0), log

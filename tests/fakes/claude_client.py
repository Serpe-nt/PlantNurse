"""FakeClaudeClient: shaped like the `AsyncAnthropic` client the AI package receives (ai-routes.md 13).

Surfaces (ai-routes.md 3.3 rule 7), and only these: `beta.messages.create`, `beta.messages.stream`,
`messages.batches.create / retrieve / results`, `messages.count_tokens`, `models.retrieve` and
`with_options(...)`.

Test controls
-------------
- `script(route, answer, *, repeat=False, match=None)`: queue an answer for a route. Used once unless
  `repeat`; only for a request whose recorded body `match` accepts. The route is read from the first
  line of the R block (`# route: <route>`), the second system block. Answers are built with `ok`,
  `refusal`, `max_tokens`, `invalid`, `unavailable`, `rejected`, `fallback` and the raising helpers
  `connection_error`, `rate_limit`, `server_error`, `timeout`.
- `script_batch(custom_id, answer)` then `finish_batch(batch_id)`: batch results by `custom_id`.
- `set_available(on)`, `unavailable()`, `available()`: while off, every call raises the SDK's
  `APIConnectionError`.
- `hold(route) -> Gate`: calls to that route block until `gate.release()`.
- `requests`: every request as its body plus its betas, in order (`RecordedRequest`).
- `usage_totals()`: scripted usage summed per model, so a ledger can be checked against it.
- An unscripted request raises `AssertionError` showing the request; there is no silent default.
"""

from __future__ import annotations

import asyncio
import copy
import json
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any, Literal

import httpx2
from anthropic import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    ConflictError,
    InternalServerError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    UnprocessableEntityError,
)
from anthropic.types.beta import BetaMessage
from pydantic import BaseModel

Body = dict[str, Any]
StopReason = Literal["end_turn", "refusal", "max_tokens"]
_REQUEST_URL = "https://api.anthropic.com/v1/messages"
_BETA_FALLBACK = "server-side-fallback-2026-07-01"


# --- scripted answers ----------------------------------------------------------------------------
@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_5m_tokens: int = 0
    cache_write_1h_tokens: int = 0
    cache_read_tokens: int = 0


@dataclass(frozen=True)
class Ok:
    output: BaseModel | str
    usage: Usage = Usage()
    model: str | None = None  # the served model; None: the requested one
    diagnostics: Any = None  # the response's cache diagnostics, a mapping; None: null

    def text(self) -> str:
        return self.output if isinstance(self.output, str) else self.output.model_dump_json()


@dataclass(frozen=True)
class Refusal:
    category: str | None = None
    partial_text: str = ""
    usage: Usage = Usage()


@dataclass(frozen=True)
class MaxTokens:
    partial_text: str = ""
    usage: Usage = Usage()


@dataclass(frozen=True)
class Invalid:
    text: str
    usage: Usage = Usage()


@dataclass(frozen=True)
class Raises:
    """Raise the SDK's typed exception: connection, timeout, rate_limit, server or an HTTP status."""

    kind: str
    status: int | None = None


@dataclass(frozen=True)
class Fallback:
    served_model: str
    answer: Ok | Refusal | MaxTokens | Invalid
    mid_stream_after: int | None = None  # characters of the answer text shown before the switch
    declined_usage: Usage = Usage()  # what the declined attempt on the requested model used


Answer = Ok | Refusal | MaxTokens | Invalid | Raises | Fallback


def ok(
    output: BaseModel | str,
    usage: Usage | None = None,
    *,
    model: str | None = None,
    diagnostics: Any = None,
) -> Ok:
    return Ok(output, usage or Usage(), model, diagnostics)


def refusal(
    category: str | None = None, partial_text: str = "", usage: Usage | None = None
) -> Refusal:
    return Refusal(category, partial_text, usage or Usage())


def max_tokens(partial_text: str = "", usage: Usage | None = None) -> MaxTokens:
    return MaxTokens(partial_text, usage or Usage())


def invalid(text: str, usage: Usage | None = None) -> Invalid:
    return Invalid(text, usage or Usage())


def unavailable() -> Raises:
    """The SDK's connection error, as an answer for one scripted call."""
    return Raises("connection")


def connection_error() -> Raises:
    return Raises("connection")


def timeout() -> Raises:
    return Raises("timeout")


def rate_limit() -> Raises:
    return Raises("status", 429)


def server_error(status: int = 500) -> Raises:
    return Raises("status", status)


def rejected(status: int = 400) -> Raises:
    return Raises("status", status)


def fallback(
    served_model: str,
    answer: Ok | Refusal | MaxTokens | Invalid,
    mid_stream_after: int | None = None,
    declined_usage: Usage | None = None,
) -> Fallback:
    return Fallback(served_model, answer, mid_stream_after, declined_usage or Usage())


# --- recording -----------------------------------------------------------------------------------
@dataclass(frozen=True)
class RecordedRequest:
    surface: str  # for example "beta.messages.create"
    body: Body  # the request body verbatim (deep copy), without `betas`
    betas: tuple[str, ...]  # the anthropic-beta values, in order
    route: str | None  # from the R block's first line
    options: Mapping[str, Any]  # what with_options(...) set for this call


@dataclass
class UsageTotals:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_5m_tokens: int = 0
    cache_write_1h_tokens: int = 0
    cache_read_tokens: int = 0

    def add(self, usage: Usage) -> None:
        self.calls += 1
        self.input_tokens += usage.input_tokens
        self.output_tokens += usage.output_tokens
        self.cache_write_5m_tokens += usage.cache_write_5m_tokens
        self.cache_write_1h_tokens += usage.cache_write_1h_tokens
        self.cache_read_tokens += usage.cache_read_tokens


class Gate:
    """Calls to a held route wait here until `release()`."""

    def __init__(self) -> None:
        self._event = asyncio.Event()
        self.waiting = 0

    def release(self) -> None:
        self._event.set()

    async def wait(self) -> None:
        self.waiting += 1
        try:
            await self._event.wait()
        finally:
            self.waiting -= 1


@dataclass
class _Script:
    answer: Answer
    repeat: bool
    match: Callable[[Body], bool] | None


class ScriptBook:
    """Queued answers by route: used once unless `repeat`, only for a body `match` accepts."""

    def __init__(self) -> None:
        self._scripts: dict[str, list[_Script]] = {}

    def script(
        self,
        route: str,
        answer: Answer,
        *,
        repeat: bool = False,
        match: Callable[[Body], bool] | None = None,
    ) -> None:
        self._scripts.setdefault(str(route), []).append(_Script(answer, repeat, match))

    def take(self, route: str | None, body: Body) -> Answer:
        queue = self._scripts.get(route or "", [])
        for i, entry in enumerate(queue):
            if entry.match is None or entry.match(body):
                if not entry.repeat:
                    del queue[i]
                return entry.answer
        shown = json.dumps(body, sort_keys=True, default=str)[:2000]
        raise AssertionError(f"unscripted request for route {route!r}: {shown}")


def route_of(body: Mapping[str, Any]) -> str | None:
    """The route named on the first line of the R block (the second system block)."""
    system = body.get("system")
    if isinstance(system, str):
        text = system
    elif isinstance(system, Sequence) and len(system) >= 2:
        block = system[1]
        text = block.get("text", "") if isinstance(block, Mapping) else ""
    else:
        return None
    first = str(text).split("\n", 1)[0].strip()
    prefix = "# route:"
    return first[len(prefix) :].strip() if first.startswith(prefix) else None


def _http_request() -> httpx2.Request:
    return httpx2.Request("POST", _REQUEST_URL)


_STATUS_ERRORS: dict[int, type[APIStatusError]] = {
    400: BadRequestError,
    401: AuthenticationError,
    403: PermissionDeniedError,
    404: NotFoundError,
    409: ConflictError,
    422: UnprocessableEntityError,
    429: RateLimitError,
}


def _raise(answer: Raises) -> Exception:
    if answer.kind == "connection":
        return APIConnectionError(request=_http_request())
    if answer.kind == "timeout":
        return APITimeoutError(request=_http_request())
    status = answer.status or 500
    response = httpx2.Response(status, request=_http_request())
    cls = _STATUS_ERRORS.get(status, InternalServerError if status >= 500 else APIStatusError)
    return cls(f"scripted {status}", response=response, body=None)


# --- response building ---------------------------------------------------------------------------
def _usage_dict(usage: Usage) -> dict[str, Any]:
    return {
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "cache_creation_input_tokens": usage.cache_write_5m_tokens + usage.cache_write_1h_tokens,
        "cache_read_input_tokens": usage.cache_read_tokens,
        "cache_creation": {
            "ephemeral_5m_input_tokens": usage.cache_write_5m_tokens,
            "ephemeral_1h_input_tokens": usage.cache_write_1h_tokens,
        },
    }


def _iteration(kind: str, model: str, usage: Usage) -> dict[str, Any]:
    d = _usage_dict(usage)
    return {
        "type": kind,
        "model": model,
        "input_tokens": d["input_tokens"],
        "output_tokens": d["output_tokens"],
        "cache_creation_input_tokens": d["cache_creation_input_tokens"],
        "cache_read_input_tokens": d["cache_read_input_tokens"],
        "cache_creation": d["cache_creation"],
    }


@dataclass
class _Resolved:
    message: BetaMessage
    events: list[Any]
    attempts: list[tuple[str, Usage]]  # (model, usage) for totals


def _split(text: str, size: int = 24) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)] or [""]


class FakeClaudeClient:
    """See the module docstring. `client.beta.messages`, `client.messages`, `client.models`."""

    def __init__(self) -> None:
        self.requests: list[RecordedRequest] = []
        self.book = ScriptBook()
        self._batch_scripts: dict[str, Answer] = {}
        self._batches: dict[str, dict[str, Any]] = {}
        self._shared: dict[str, Any] = {
            "available": True,
            "counter": 0,
        }  # shared with with_options views
        self._gates: dict[str, Gate] = {}
        self._totals: dict[str, UsageTotals] = {}
        self._options: dict[str, Any] = {}
        self.beta = SimpleNamespace(messages=_BetaMessages(self))
        self.messages = _Messages(self)
        self.models = _Models(self)

    # -- controls
    def script(
        self,
        route: str,
        answer: Answer,
        *,
        repeat: bool = False,
        match: Callable[[Body], bool] | None = None,
    ) -> None:
        self.book.script(route, answer, repeat=repeat, match=match)

    def script_batch(self, custom_id: str, answer: Answer) -> None:
        self._batch_scripts[custom_id] = answer

    def set_available(self, on: bool) -> None:
        self._shared["available"] = on

    def unavailable(self) -> None:
        self._shared["available"] = False

    def available(self) -> None:
        self._shared["available"] = True

    def hold(self, route: str) -> Gate:
        gate = Gate()
        self._gates[str(route)] = gate
        return gate

    def usage_totals(self) -> dict[str, UsageTotals]:
        return self._totals

    def calls(self, route: str) -> int:
        return sum(1 for r in self.requests if r.route == str(route))

    def with_options(self, **options: Any) -> FakeClaudeClient:
        """Per-request options (`timeout`, `max_retries`): a view that records them on its calls."""
        view = copy.copy(self)  # shares requests, scripts, batches, gates, totals and _shared
        view._options = {**self._options, **options}
        view.beta = SimpleNamespace(messages=_BetaMessages(view))
        view.messages = _Messages(view)
        view.models = _Models(view)
        return view

    # -- internals
    def _next_id(self, prefix: str) -> str:
        self._shared["counter"] += 1
        return f"{prefix}_fake_{self._shared['counter']:06d}"

    def _record(self, surface: str, kwargs: Mapping[str, Any]) -> RecordedRequest:
        body = copy.deepcopy({k: v for k, v in kwargs.items() if k != "betas"})
        betas = tuple(kwargs.get("betas") or ())
        rec = RecordedRequest(surface, body, betas, route_of(body), dict(self._options))
        self.requests.append(rec)
        return rec

    def _check_available(self) -> None:
        if not self._shared["available"]:
            raise APIConnectionError(request=_http_request())

    def _take(self, rec: RecordedRequest) -> Answer:
        return self.book.take(rec.route, rec.body)

    def _count(self, attempts: list[tuple[str, Usage]]) -> None:
        for model, usage in attempts:
            self._totals.setdefault(model, UsageTotals()).add(usage)

    def _resolve(self, rec: RecordedRequest, answer: Answer, *, streamed: bool) -> _Resolved:
        requested = str(rec.body.get("model", "fake-model"))
        if isinstance(answer, Raises):
            raise _raise(answer)
        declined: Usage | None = None
        served = requested
        shown_before: int | None = None
        inner: Ok | Refusal | MaxTokens | Invalid
        if isinstance(answer, Fallback):
            inner, served, declined = answer.answer, answer.served_model, answer.declined_usage
            shown_before = answer.mid_stream_after
        else:
            inner = answer
            if isinstance(inner, Ok) and inner.model:
                served = inner.model
        stop: StopReason = "end_turn"
        text = ""
        category: str | None = None
        if isinstance(inner, Ok):
            text = inner.text()
        elif isinstance(inner, Invalid):
            text = inner.text
        elif isinstance(inner, Refusal):
            stop, text, category = "refusal", inner.partial_text, inner.category
        else:
            stop, text = "max_tokens", inner.partial_text
        usage = inner.usage
        content: list[dict[str, Any]] = []
        iterations: list[dict[str, Any]] | None = None
        attempts: list[tuple[str, Usage]] = []
        if declined is not None:
            iterations = [
                _iteration("message", requested, declined),
                _iteration("fallback_message", served, usage),
            ]
            attempts.append((requested, declined))
            head = text[:shown_before] if shown_before is not None else ""
            if head:
                content.append({"type": "text", "text": head})
            content.append(
                {
                    "type": "fallback",
                    "from": {"model": requested},
                    "to": {"model": served},
                    "trigger": {"type": "refusal", "category": None},
                }
            )
            text_after = text[len(head) :]
            if text_after:
                content.append({"type": "text", "text": text_after})
        elif text:
            content.append({"type": "text", "text": text})
        attempts.append((served, usage))
        usage_payload = _usage_dict(usage)
        usage_payload["iterations"] = iterations
        message = BetaMessage.model_validate(
            {
                "id": self._next_id("msg"),
                "type": "message",
                "role": "assistant",
                "model": served,
                "content": content,
                "stop_reason": stop,
                "stop_sequence": None,
                "stop_details": (
                    {"type": "refusal", "category": category, "explanation": None}
                    if stop == "refusal"
                    else None
                ),
                "usage": usage_payload,
                "diagnostics": inner.diagnostics if isinstance(inner, Ok) else None,
            }
        )
        events = self._events(message, content, usage_payload) if streamed else []
        return _Resolved(message, events, attempts)

    def _events(
        self, message: BetaMessage, content: list[dict[str, Any]], usage: dict[str, Any]
    ) -> list[Any]:
        from anthropic.types.beta import (
            BetaRawContentBlockDeltaEvent,
            BetaRawContentBlockStartEvent,
            BetaRawContentBlockStopEvent,
            BetaRawMessageDeltaEvent,
            BetaRawMessageStartEvent,
            BetaRawMessageStopEvent,
        )

        start = message.model_copy(
            update={"content": [], "stop_reason": None, "stop_details": None}
        )
        events: list[Any] = [BetaRawMessageStartEvent(type="message_start", message=start)]
        for index, block in enumerate(content):
            if block["type"] == "text":
                events.append(
                    BetaRawContentBlockStartEvent.model_validate(
                        {
                            "type": "content_block_start",
                            "index": index,
                            "content_block": {"type": "text", "text": ""},
                        }
                    )
                )
                for piece in _split(block["text"]):
                    events.append(
                        BetaRawContentBlockDeltaEvent.model_validate(
                            {
                                "type": "content_block_delta",
                                "index": index,
                                "delta": {"type": "text_delta", "text": piece},
                            }
                        )
                    )
            else:
                events.append(
                    BetaRawContentBlockStartEvent.model_validate(
                        {"type": "content_block_start", "index": index, "content_block": block}
                    )
                )
            events.append(BetaRawContentBlockStopEvent(type="content_block_stop", index=index))
        events.append(
            BetaRawMessageDeltaEvent.model_validate(
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": message.stop_reason, "stop_sequence": None},
                    "usage": {k: v for k, v in usage.items() if k != "cache_creation"},
                }
            )
        )
        events.append(BetaRawMessageStopEvent(type="message_stop"))
        return events

    def _check_available_after_record(self, surface: str, kwargs: Mapping[str, Any]) -> None:
        self._record(surface, kwargs)
        self._check_available()

    def finish_batch(self, batch_id: str, *, order: Sequence[str] | None = None) -> None:
        """Resolve every request of a batch from `script_batch` answers by `custom_id`.

        Results come back in request order, or in `order` (the exact custom_ids of the batch).
        """
        batch = self._batches[batch_id]
        ids = [r["custom_id"] for r in batch["requests"]]
        if order is not None and (len(order) != len(ids) or set(order) != set(ids)):
            raise ValueError(f"order {list(order)!r} is not the custom_ids of the batch {ids!r}")
        items: list[SimpleNamespace] = []
        for request in batch["requests"]:
            custom_id = request["custom_id"]
            if custom_id not in self._batch_scripts:
                raise AssertionError(f"unscripted batch item {custom_id!r}")
            params = request["params"]
            rec = RecordedRequest(
                "messages.batches.item", copy.deepcopy(params), (), route_of(params), {}
            )
            try:
                resolved = self._resolve(rec, self._batch_scripts[custom_id], streamed=False)
            except (APIStatusError, APIConnectionError, APITimeoutError) as exc:
                items.append(
                    SimpleNamespace(
                        custom_id=custom_id, result=SimpleNamespace(type="errored", error=exc)
                    )
                )
                continue
            self._count(resolved.attempts)
            items.append(
                SimpleNamespace(
                    custom_id=custom_id,
                    result=SimpleNamespace(type="succeeded", message=resolved.message),
                )
            )
        if order is not None:
            position = {cid: i for i, cid in enumerate(order)}
            items.sort(key=lambda item: position[item.custom_id])
        batch["results"] = items

    async def _call(self, surface: str, kwargs: Mapping[str, Any], *, streamed: bool) -> _Resolved:
        rec = self._record(surface, kwargs)
        self._check_available()
        answer = self._take(rec)
        gate = self._gates.get(rec.route or "")
        if gate is not None:
            await gate.wait()
        resolved = self._resolve(rec, answer, streamed=streamed)
        self._count(resolved.attempts)
        return resolved


class _BetaMessages:
    def __init__(self, client: FakeClaudeClient) -> None:
        self._client = client

    async def create(self, **kwargs: Any) -> BetaMessage:
        return (await self._client._call("beta.messages.create", kwargs, streamed=False)).message

    def stream(self, **kwargs: Any) -> _StreamManager:
        return _StreamManager(self._client, kwargs)


class FakeMessageStream:
    """What `async with client.beta.messages.stream(...)` yields: events in order, then the final message."""

    def __init__(self, resolved: _Resolved) -> None:
        self._resolved = resolved

    def __aiter__(self) -> AsyncIterator[Any]:
        return self._iterate()

    async def _iterate(self) -> AsyncIterator[Any]:
        for event in self._resolved.events:
            yield event

    async def until_done(self) -> None:
        return None

    async def get_final_message(self) -> BetaMessage:
        return self._resolved.message

    async def get_final_text(self) -> str:
        return "".join(b.text for b in self._resolved.message.content if b.type == "text")

    @property
    def current_message_snapshot(self) -> BetaMessage:
        return self._resolved.message


class _StreamManager:
    def __init__(self, client: FakeClaudeClient, kwargs: Mapping[str, Any]) -> None:
        self._client = client
        self._kwargs = kwargs

    async def __aenter__(self) -> FakeMessageStream:
        return FakeMessageStream(
            await self._client._call("beta.messages.stream", self._kwargs, streamed=True)
        )

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Batches:
    def __init__(self, client: FakeClaudeClient) -> None:
        self._client = client

    async def create(
        self, *, requests: Sequence[Mapping[str, Any]], **kwargs: Any
    ) -> SimpleNamespace:
        self._client._check_available_after_record(
            "messages.batches.create", {"requests": list(requests), **kwargs}
        )
        batch_id = self._client._next_id("msgbatch")
        self._client._batches[batch_id] = {
            "requests": copy.deepcopy(list(requests)),
            "results": None,
        }
        return SimpleNamespace(id=batch_id, type="message_batch", processing_status="in_progress")

    async def retrieve(self, batch_id: str) -> SimpleNamespace:
        self._client._check_available_after_record(
            "messages.batches.retrieve", {"batch_id": batch_id}
        )
        done = self._client._batches[batch_id]["results"] is not None
        return SimpleNamespace(
            id=batch_id, type="message_batch", processing_status="ended" if done else "in_progress"
        )

    async def results(self, batch_id: str) -> AsyncIterator[SimpleNamespace]:
        self._client._check_available_after_record(
            "messages.batches.results", {"batch_id": batch_id}
        )
        stored = self._client._batches[batch_id]["results"]
        if stored is None:
            raise AssertionError(f"batch {batch_id} is not finished: call finish_batch first")
        return self._iterate(stored)

    @staticmethod
    async def _iterate(stored: list[SimpleNamespace]) -> AsyncIterator[SimpleNamespace]:
        for item in stored:
            yield item


class _Messages:
    def __init__(self, client: FakeClaudeClient) -> None:
        self._client = client
        self.batches = _Batches(client)

    async def count_tokens(self, **kwargs: Any) -> SimpleNamespace:
        self._client._check_available_after_record("messages.count_tokens", kwargs)
        return SimpleNamespace(
            input_tokens=max(1, len(json.dumps(kwargs, sort_keys=True, default=str)) // 4)
        )


class _Models:
    def __init__(self, client: FakeClaudeClient) -> None:
        self._client = client

    async def retrieve(self, model_id: str) -> SimpleNamespace:
        self._client._check_available_after_record("models.retrieve", {"model_id": model_id})
        return SimpleNamespace(
            id=model_id, display_name=model_id, max_input_tokens=1_000_000, max_tokens=128_000
        )

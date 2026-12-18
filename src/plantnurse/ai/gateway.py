"""The gateway: the single door to the Claude API (ai-routes.md 3.3 and 3.5).

`run` is for one-shot calls (and streamed structured routes, read from the final message); `stream`
yields text deltas and ends with the RouteResult. Both check `stop_reason` before reading content, turn a
refusal, a truncation or an invalid answer into a typed result, write one ledger row and never raise
anything but AIUnavailable, AIRequestRejected (or the assembler's DateGuardViolation and LayoutError,
which are AIError too). Batch items (weekly_review) go through submit_batch and read_batch.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import cache
from typing import Any, Literal

import anthropic
import httpx2
from pydantic import BaseModel, ValidationError

from plantnurse.ai import layout
from plantnurse.ai.errors import DateGuardViolation, LayoutError, SchemaError
from plantnurse.ai.fence import drain_truncations
from plantnurse.ai.layout import Body, Parts, PromptText
from plantnurse.ai.ledger import Ledger
from plantnurse.ai.routes import (
    GATEWAY_CONCURRENCY,
    PROMPT_SHARED,
    ROUTES,
    SDK_MAX_RETRIES,
    TIMEOUT_BATCH_RESULTS_S,
    TIMEOUT_BATCH_RETRIEVE_S,
    TIMEOUT_COUNT_TOKENS_S,
)
from plantnurse.ai.structured import check_schema, schema_hash, wire_schema
from plantnurse.clock import Clock
from plantnurse.domain import ai as domain_ai
from plantnurse.domain.ai import (
    AiCallRecord,
    AiErrorKind,
    AttemptUsage,
    FallbackNotice,
    RouteSpec,
    TextDelta,
)
from plantnurse.domain.enums import CachePolicy, Route
from plantnurse.domain.errors import AIError, AIRequestRejected, AIUnavailable
from plantnurse.domain.ids import AiCallId, ConversationId, MemberId, PlantId

logger = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"
DIAGNOSTICS_BETA = "cache-diagnosis-2026-04-07"
CHAT_ROUTES = frozenset({Route.chat, Route.general_chat})
# Routes whose model has no server-side fallback: no `fallbacks` and no beta header (i18n.md 5 rule 3).
NO_FALLBACK_ROUTES = frozenset({Route.translate})
_CUSTOM_ID = re.compile(r"^[a-zA-Z0-9_-]{1,64}\Z")  # \Z: "$" would accept a trailing newline

type Postprocess = Callable[[BaseModel], tuple[BaseModel, tuple[str, ...]]]
type ResultObserver = Callable[["RouteResult"], Awaitable[None]]
type Outcome = Literal["ok", "refused", "truncated", "invalid_output"]


@dataclass(frozen=True)
class Binding:
    """The prompt files and output model of one call. Feature modules pass their own; tests pass stubs."""

    a: PromptText
    r: PromptText
    output_model: type[BaseModel] | None = None


@dataclass(frozen=True)
class CallContext:
    plant_id: PlantId | None = None
    member_id: MemberId | None = None
    conversation_id: ConversationId | None = None
    session_id: str | None = None
    previous_response_id: str | None = (
        None  # chat: diagnostics.previous_message_id (None: first turn)
    )


NO_CONTEXT = CallContext()  # a shared immutable default for calls that belong to no plant or member


@dataclass(frozen=True)
class RouteResult:
    route: Route
    outcome: Outcome
    output: BaseModel | str | None  # set only when outcome is "ok"
    served_model: str | None
    fallback_served: bool
    refusal_category: str | None
    stop_reason: str | None
    response_id: str | None
    ai_call_id: AiCallId | None
    clamped_fields: tuple[str, ...] = ()
    discard_partial: bool = False  # a final refusal after text was shown: discard every delta

    @property
    def ok(self) -> bool:
        return self.outcome == "ok"


@dataclass(frozen=True)
class Discard:
    """Yielded by `stream` before a final refusal result when deltas were already shown."""


@dataclass(frozen=True)
class BatchItem:
    custom_id: str
    parts: Parts
    binding: Binding | None = None
    postprocess: Postprocess | None = None
    ctx: CallContext = NO_CONTEXT


type StreamItem = TextDelta | FallbackNotice | Discard | RouteResult


@cache
def _schema(model: type[BaseModel]) -> tuple[dict[str, Any], str]:
    schema = wire_schema(model)
    check_schema(schema)
    return schema, schema_hash(schema)


def _error_kind(exc: Exception) -> AiErrorKind:
    """The ledger kind of a failed call: "transport" for a dropped or failed connection (a timeout stays
    "unavailable"), "malformed_response" for a body or stream that does not parse, else the SDK's own class."""
    if isinstance(exc, anthropic.APITimeoutError):
        return "unavailable"
    if isinstance(exc, anthropic.APIConnectionError | httpx2.TransportError):
        return "transport"
    if isinstance(exc, anthropic.AnthropicError):
        return "rejected" if _classify(exc) == "rejected" else "unavailable"
    return "malformed_response"


def _classify(exc: anthropic.AnthropicError) -> Literal["unavailable", "rejected"]:
    """Only 4xx other than 429 is a rejection (a bug or a configuration problem); the rest is transient."""
    status = getattr(exc, "status_code", None)
    if isinstance(exc, anthropic.APIStatusError) and isinstance(status, int):
        return "rejected" if 400 <= status < 500 and status != 429 else "unavailable"
    return "unavailable"


def batch_item_rejected(result: Any) -> bool:
    """An errored batch item the caller caused (a 4xx), as the SDK shapes it: `result.error.error.type`
    is `invalid_request_error` on the wire; the shared fake hands over the exception itself."""
    error = getattr(result, "error", None)
    if getattr(getattr(error, "error", None), "type", None) == "invalid_request_error":
        return True
    status = getattr(error, "status_code", None)
    return isinstance(status, int) and 400 <= status < 500 and status != 429


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _attempt(model: str, usage: Any, write_ttl: Literal["5m", "1h"]) -> AttemptUsage:
    created = usage.cache_creation if getattr(usage, "cache_creation", None) else None
    w5 = getattr(created, "ephemeral_5m_input_tokens", None)
    w1 = getattr(created, "ephemeral_1h_input_tokens", None)
    if w5 is None and w1 is None:  # no split: all writes count at the route's marker TTL
        total = _int(getattr(usage, "cache_creation_input_tokens", 0))
        w5, w1 = (total, 0) if write_ttl == "5m" else (0, total)
    return AttemptUsage(
        model=model,
        input_tokens=_int(getattr(usage, "input_tokens", 0)),
        output_tokens=_int(getattr(usage, "output_tokens", 0)),
        cache_write_5m_tokens=_int(w5),
        cache_write_1h_tokens=_int(w1),
        cache_read_tokens=_int(getattr(usage, "cache_read_input_tokens", 0)),
    )


def attempts_of(message: Any, write_ttl: Literal["5m", "1h"]) -> tuple[AttemptUsage, ...]:
    """usage.iterations when present (each attempt with its own model), else the top-level usage."""
    iterations = getattr(message.usage, "iterations", None) or ()
    entries = [
        it for it in iterations if getattr(it, "type", None) in ("message", "fallback_message")
    ]
    if entries:
        # an iteration's model is optional on the wire: the message's own model is the fallback
        return tuple(
            _attempt(str(it.model if it.model is not None else message.model), it, write_ttl)
            for it in entries
        )
    return (_attempt(str(message.model), message.usage, write_ttl),)


def _fallback_served(message: Any) -> bool:
    iterations = getattr(message.usage, "iterations", None) or ()
    ran = any(getattr(it, "type", None) == "fallback_message" for it in iterations)
    return ran and message.stop_reason != "refusal"


def _diagnostics(message: Any) -> Mapping[str, Any] | None:
    value = getattr(message, "diagnostics", None)
    if value is None:
        return None
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return dict(value) if isinstance(value, Mapping) else None


class Gateway:
    def __init__(
        self,
        client: Any | None,
        ledger: Ledger,
        clock: Clock,
        *,
        routes: Mapping[Route, RouteSpec] = ROUTES,
        concurrency: int = GATEWAY_CONCURRENCY,
        max_retries: int = SDK_MAX_RETRIES,
    ) -> None:
        self._client = client
        self._ledger = ledger
        self._clock = clock
        self._routes = routes
        self._sem = asyncio.Semaphore(concurrency)
        self._retries = max_retries
        self._observers: list[ResultObserver] = []

    def add_result_observer(self, observer: ResultObserver) -> None:
        """Called with every ok result after its ledger row is written (the translation queue); an
        observer's failure is logged by type and never reaches the caller."""
        self._observers.append(observer)

    # -- public ----------------------------------------------------------------------------------
    async def run(
        self,
        route: Route,
        parts: Parts,
        *,
        binding: Binding | None = None,
        postprocess: Postprocess | None = None,
        ctx: CallContext = NO_CONTEXT,
    ) -> RouteResult:
        last: RouteResult | None = None
        async for item in self._flow(route, parts, binding, postprocess, ctx):
            if isinstance(item, RouteResult):
                last = item
        if last is None:  # unreachable: _flow always ends with a result or raises
            raise AIUnavailable("no result")
        return last

    def stream(
        self,
        route: Route,
        parts: Parts,
        *,
        binding: Binding | None = None,
        postprocess: Postprocess | None = None,
        ctx: CallContext = NO_CONTEXT,
    ) -> AsyncIterator[StreamItem]:
        return self._flow(route, parts, binding, postprocess, ctx)

    async def count_tokens(self, route: Route, parts: Parts, binding: Binding | None = None) -> int:
        """Tokens of the request this route would send, from the count-tokens endpoint."""
        try:
            spec = self._routes[route]
            req = layout.build_request(spec, *self._prompts(spec, binding), parts)
        except AIError:
            raise
        except Exception as exc:  # an unknown route or parts that cannot be laid out: a caller bug
            raise self._not_built(exc) from exc
        return await self._count(spec.model, spec.timeout_s, req["system"], req["messages"])

    async def count_shared_prompt_tokens(self, model: str) -> int:
        """Tokens of block A alone (it must clear the 512-token cache minimum)."""
        a = layout.load_prompt(PROMPT_SHARED)
        system = [{"type": "text", "text": a.text}]
        return await self._count(
            model, TIMEOUT_COUNT_TOKENS_S, system, [{"role": "user", "content": "Hello"}]
        )

    async def submit_batch(self, route: Route, items: Sequence[BatchItem]) -> str:
        """One `messages.batches.create` for `items`: no fallbacks, no beta header, no stream."""
        requests: list[Body] = []
        try:
            spec = self._routes[route]
            for item in items:
                if not _CUSTOM_ID.match(item.custom_id):
                    raise LayoutError("a batch custom_id is 1 to 64 letters, digits, - or _")
                body, _, _ = self._body(
                    spec, self._bind(spec, item.binding), item.parts, item.ctx, batch=True
                )
                requests.append({"custom_id": item.custom_id, "params": body})
        except AIError:
            raise
        except (
            Exception
        ) as exc:  # an unknown route or an item that cannot be laid out: a caller bug
            raise self._not_built(exc) from exc
        client = self._require_client()
        try:
            batch = await self._with_options(client, spec.timeout_s).messages.batches.create(
                requests=requests
            )
        except Exception as exc:
            raise self._error(route, exc) from exc
        return str(batch.id)

    async def cancel_batch(self, batch_id: str) -> None:
        """Cancel a Message Batch (the weekly review does this for a batch older than 24 hours)."""
        client = self._require_client()
        try:
            await self._with_options(client, TIMEOUT_BATCH_RETRIEVE_S).messages.batches.cancel(
                batch_id
            )
        except Exception as exc:  # the SDK's errors and any foreign one alike
            raise self._error(None, exc) from exc

    async def batch_ended(self, batch_id: str) -> bool:
        client = self._require_client()
        try:
            batch = await self._with_options(
                client, TIMEOUT_BATCH_RETRIEVE_S
            ).messages.batches.retrieve(batch_id)
        except Exception as exc:
            raise self._error(None, exc) from exc
        return bool(batch.processing_status == "ended")

    async def read_batch(
        self, route: Route, batch_id: str, items: Mapping[str, BatchItem]
    ) -> dict[str, RouteResult | AIError]:
        """Results of an ended batch, matched by custom_id (never by position). One ledger row per item;
        an errored, expired or canceled item comes back as an AIError value the caller can retry."""
        spec = self._routes[route]
        client = self._require_client()
        out: dict[str, RouteResult | AIError] = {}
        try:
            entries = await self._with_options(
                client, TIMEOUT_BATCH_RESULTS_S
            ).messages.batches.results(batch_id)
            async for entry in entries:
                item = items.get(entry.custom_id)
                if (
                    item is None
                ):  # billed all the same: the ledger row is written, nothing is returned
                    logger.warning(
                        "ai batch result for an unknown custom_id", extra={"batch": batch_id}
                    )
                    await self._record_unmapped(spec, entry, batch_id)
                    continue
                out[entry.custom_id] = await self._read_entry(spec, item, entry, batch_id)
        except AIError:
            raise
        except Exception as exc:
            raise self._error(route, exc) from exc
        return out

    # -- internals -------------------------------------------------------------------------------
    def _require_client(self) -> Any:
        if self._client is None:
            raise AIUnavailable("no AI client is configured")
        return self._client

    def _with_options(self, client: Any, timeout_s: float) -> Any:
        return client.with_options(timeout=timeout_s, max_retries=self._retries)

    def _error(self, route: Route | None, exc: Exception) -> AIError:
        """The typed error for anything a call can raise; a foreign exception is logged by type only."""
        if not isinstance(exc, anthropic.AnthropicError):
            logger.error(
                "ai call failed",
                extra={
                    "route": None if route is None else route.value,
                    "error_kind": _error_kind(exc),
                    "error_type": type(exc).__name__,
                },
            )
            return AIUnavailable(f"api unavailable ({_error_kind(exc)})")
        if _classify(exc) == "rejected":
            logger.error(
                "ai request rejected",
                extra={
                    "route": None if route is None else route.value,
                    "status": getattr(exc, "status_code", None),
                },
            )
            return AIRequestRejected(f"request rejected ({getattr(exc, 'status_code', '?')})")
        return AIUnavailable(f"api unavailable ({type(exc).__name__})")

    def _not_built(self, exc: Exception) -> LayoutError:
        logger.error("ai call not built", extra={"error_type": type(exc).__name__})
        return LayoutError("the call could not be built")

    def _bind(self, spec: RouteSpec, binding: Binding | None) -> Binding:
        if binding is not None:
            return binding
        model = getattr(domain_ai, spec.output_models[0]) if spec.output_models else None
        return Binding(
            layout.load_prompt(PROMPT_SHARED), layout.latest_prompt(spec.prompt_name), model
        )

    def _prompts(self, spec: RouteSpec, binding: Binding | None) -> tuple[PromptText, PromptText]:
        bound = self._bind(spec, binding)
        return bound.a, bound.r

    def _body(
        self, spec: RouteSpec, binding: Binding, parts: Parts, ctx: CallContext, *, batch: bool
    ) -> tuple[Body, list[str], str | None]:
        """The request body, the beta values and the schema hash."""
        req = layout.build_request(spec, binding.a, binding.r, parts)
        output_config: Body = {"effort": spec.effort.value}
        digest: str | None = None
        if spec.output == "structured":
            if binding.output_model is None:
                raise LayoutError(f"route {spec.route.value} needs an output model")
            try:
                schema, digest = _schema(binding.output_model)
            except (
                SchemaError
            ) as exc:  # a feature module's own output model breaks the rules: a bug
                logger.error("ai output schema rejected", extra={"route": spec.route.value})
                raise LayoutError(f"route {spec.route.value}: {exc}") from exc
            output_config["format"] = {"type": "json_schema", "schema": schema}
        body: Body = {
            "model": spec.model,
            "max_tokens": spec.max_tokens,
            "system": req["system"],
            "messages": req["messages"],
            "thinking": {"type": "adaptive"},
            "output_config": output_config,
        }
        if "cache_control" in req:
            body["cache_control"] = req["cache_control"]
        betas: list[str] = []
        if not batch and spec.route not in NO_FALLBACK_ROUTES:
            body["fallbacks"] = "default"
            betas.append(FALLBACK_BETA)
            if spec.route in CHAT_ROUTES:
                betas.append(DIAGNOSTICS_BETA)
                body["diagnostics"] = {"previous_message_id": ctx.previous_response_id}
        return body, betas, digest

    def _record(
        self,
        spec: RouteSpec,
        binding: Binding,
        digest: str | None,
        ctx: CallContext,
        started_at: datetime,
        **fields: Any,
    ) -> AiCallRecord | None:
        """The ledger record, or None when it does not validate (logged; a ledger fault is never raised)."""
        try:
            return AiCallRecord(
                route=spec.route,
                requested_model=spec.model,
                effort=spec.effort,
                prompt_version_shared=binding.a.version,
                prompt_version_route=binding.r.version,
                schema_hash=digest,
                plant_id=ctx.plant_id,
                member_id=ctx.member_id,
                conversation_id=ctx.conversation_id,
                session_id=ctx.session_id,
                started_at=started_at,
                **{"served_model": None, **fields},
            )
        except ValidationError:
            logger.error("ai ledger record invalid", extra={"route": spec.route.value})
            return None

    async def _write(self, record: AiCallRecord | None) -> AiCallId | None:
        if record is None:
            return None
        try:
            # a re-read of a batch's results adds no second row
            batch_id = (record.diagnostics or {}).get("batch_id") if record.is_batch else None
            if batch_id is not None and record.batch_custom_id is not None:
                known = await self._ledger.batch_call_id(record.batch_custom_id, str(batch_id))
                if known is not None:
                    return known
            return await self._ledger.record_call(record)
        except Exception as exc:  # a ledger fault never turns into a failed call
            logger.error(
                "ai ledger write failed",
                extra={"route": record.route.value, "error_type": type(exc).__name__},
            )
            return None

    def _interpret(
        self, spec: RouteSpec, binding: Binding, message: Any, postprocess: Postprocess | None
    ) -> tuple[Outcome, BaseModel | str | None, tuple[str, ...], str | None]:
        """Outcome, output, clamped fields and refusal category. `stop_reason` is checked first."""
        stop = message.stop_reason
        if stop == "refusal":
            details = getattr(message, "stop_details", None)
            return "refused", None, (), getattr(details, "category", None)
        if stop == "max_tokens":
            return "truncated", None, (), None
        if stop != "end_turn":
            return "invalid_output", None, (), None
        text = "".join(b.text for b in message.content if b.type == "text")
        if spec.output == "text":
            return ("ok", text, (), None) if text.strip() else ("invalid_output", None, (), None)
        assert binding.output_model is not None  # _body checked it
        try:
            parsed = binding.output_model.model_validate_json(text)
            clamped: tuple[str, ...] = ()
            if postprocess is not None:
                parsed, clamped = postprocess(parsed)
        except (
            Exception
        ) as exc:  # a feature's postprocess is foreign code; log the type, never text
            logger.warning(
                "ai output rejected",
                extra={"route": spec.route.value, "error_type": type(exc).__name__},
            )
            return "invalid_output", None, (), None
        return "ok", parsed, clamped, None

    async def _finish(
        self,
        spec: RouteSpec,
        binding: Binding,
        digest: str | None,
        ctx: CallContext,
        started_at: datetime,
        message: Any,
        postprocess: Postprocess | None,
        *,
        latency_ms: int | None,
        ttft_ms: int | None,
        shown: bool,
        batch_custom_id: str | None = None,
        batch_id: str | None = None,
    ) -> RouteResult:
        outcome, output, clamped, category = self._interpret(spec, binding, message, postprocess)
        ttl: Literal["5m", "1h"] = (
            "1h" if spec.cache_policy is CachePolicy.system_1h_tail_1h else "5m"
        )
        fallback = _fallback_served(message)
        call_id = await self._write(
            self._record(
                spec,
                binding,
                digest,
                ctx,
                started_at,
                served_model=str(message.model),
                fallback_served=fallback,
                is_batch=batch_custom_id is not None,
                batch_custom_id=batch_custom_id,
                attempts=attempts_of(message, ttl),
                latency_ms=latency_ms,
                ttft_ms=ttft_ms,
                stop_reason=message.stop_reason,
                refusal_category=category,
                error_kind=None if outcome == "ok" else outcome,
                response_id=message.id,
                clamped_fields=clamped,
                diagnostics=(
                    _diagnostics(message)
                    if batch_id is None
                    else {**(_diagnostics(message) or {}), "batch_id": batch_id}
                ),
            )
        )
        result = RouteResult(
            route=spec.route,
            outcome=outcome,
            output=output,
            served_model=str(message.model),
            fallback_served=fallback,
            refusal_category=category,
            stop_reason=message.stop_reason,
            response_id=message.id,
            ai_call_id=call_id,
            clamped_fields=clamped,
            discard_partial=outcome == "refused" and shown,
        )
        if result.ok:
            for observer in self._observers:
                try:
                    await observer(result)
                except Exception as exc:  # a queue fault never turns into a failed call
                    logger.error(
                        "ai result observer failed",
                        extra={"route": spec.route.value, "error_type": type(exc).__name__},
                    )
        return result

    async def _read_entry(
        self, spec: RouteSpec, item: BatchItem, entry: Any, batch_id: str
    ) -> RouteResult | AIError:
        binding = self._bind(spec, item.binding)
        _, _, digest = self._body(spec, binding, item.parts, item.ctx, batch=True)
        started_at = self._clock.now()
        result = entry.result
        marker = {"batch_id": batch_id}  # tells a re-read of this batch from another batch's item
        if result.type == "succeeded":
            try:
                return await self._finish(
                    spec, binding, digest, item.ctx, started_at, result.message, item.postprocess,
                    latency_ms=None, ttft_ms=None, shown=False, batch_custom_id=entry.custom_id,
                    batch_id=batch_id,
                )  # fmt: skip
            except (
                Exception
            ) as exc:  # a result of an unexpected shape: this item fails, the others read on
                error = self._error(spec.route, exc)
                await self._write(
                    self._record(
                        spec, binding, digest, item.ctx, started_at,
                        is_batch=True, batch_custom_id=entry.custom_id, diagnostics=marker,
                        error_kind=_error_kind(exc),
                    )
                )  # fmt: skip
                return error
        rejected = batch_item_rejected(result)
        await self._write(
            self._record(
                spec, binding, digest, item.ctx, started_at,
                is_batch=True, batch_custom_id=entry.custom_id, diagnostics=marker,
                error_kind="rejected" if rejected else "unavailable",
            )
        )  # fmt: skip
        return (
            AIRequestRejected("batch item rejected")
            if rejected
            else AIUnavailable(f"batch item {result.type}")
        )

    async def _record_unmapped(self, spec: RouteSpec, entry: Any, batch_id: str) -> None:
        """The ledger row of a batch result the caller no longer maps (its plant was purged between submit
        and collect): the API billed it, so spend counts it (ai-routes.md 8.1). No plant, no result."""
        binding = self._bind(spec, None)
        started_at = self._clock.now()
        marker = {"batch_id": batch_id}
        result = entry.result
        try:
            if result.type == "succeeded":
                message = result.message
                ttl: Literal["5m", "1h"] = (
                    "1h" if spec.cache_policy is CachePolicy.system_1h_tail_1h else "5m"
                )
                record = self._record(
                    spec, binding, None, NO_CONTEXT, started_at,
                    served_model=str(message.model),
                    fallback_served=_fallback_served(message),
                    is_batch=True, batch_custom_id=entry.custom_id,
                    attempts=attempts_of(message, ttl),
                    stop_reason=message.stop_reason, response_id=message.id,
                    diagnostics={**(_diagnostics(message) or {}), **marker},
                )  # fmt: skip
            else:
                record = self._record(
                    spec, binding, None, NO_CONTEXT, started_at,
                    is_batch=True, batch_custom_id=entry.custom_id, diagnostics=marker,
                    error_kind="rejected" if batch_item_rejected(result) else "unavailable",
                )  # fmt: skip
        except Exception as exc:  # a result of an unexpected shape: logged, the others read on
            logger.error("ai batch row not built", extra={"error_type": type(exc).__name__})
            return
        await self._write(record)

    async def _count(
        self, model: str, timeout_s: float, system: Sequence[Body], messages: Sequence[Body]
    ) -> int:
        client = self._require_client()
        try:
            counted = await self._with_options(client, timeout_s).messages.count_tokens(
                model=model, system=list(system), messages=list(messages)
            )
        except Exception as exc:
            raise self._error(None, exc) from exc
        if not isinstance(counted.input_tokens, int):  # a body of the wrong shape counts nothing
            raise AIUnavailable("api unavailable (malformed)")
        return counted.input_tokens

    async def _flow(
        self,
        route: Route,
        parts: Parts,
        binding: Binding | None,
        postprocess: Postprocess | None,
        ctx: CallContext,
    ) -> AsyncIterator[StreamItem]:
        try:
            spec = self._routes[route]
            bound = self._bind(spec, binding)
        except AIError:
            raise
        except Exception as exc:  # an unknown route or a binding that cannot be built: a caller bug
            raise self._not_built(exc) from exc
        started_at = self._clock.now()
        began = time.monotonic()  # durations only; instants come from the clock

        def elapsed_ms() -> int:
            return int((time.monotonic() - began) * 1000)

        await self._flush_fences()
        digest: str | None = None
        try:
            body, betas, digest = self._body(spec, bound, parts, ctx, batch=False)
        except DateGuardViolation:
            await self._write(
                self._record(spec, bound, digest, ctx, started_at, error_kind="date_guard")
            )
            raise
        except AIError:
            raise
        except Exception as exc:  # the assembler met a value it cannot lay out: a caller bug
            logger.error("ai request not built", extra={"error_type": type(exc).__name__})
            raise LayoutError("the request could not be built") from exc
        if self._client is None:
            await self._write(
                self._record(spec, bound, digest, ctx, started_at, error_kind="unavailable")
            )
            raise AIUnavailable("no AI client is configured")

        shown = False
        ttft_ms: int | None = None
        message: Any = None
        async with self._sem:
            try:
                api = self._with_options(self._client, spec.timeout_s).beta.messages
                if spec.streamed:
                    async with (
                        api.stream(**body, betas=betas) if betas else api.stream(**body)
                    ) as live:
                        async for event in live:
                            if (
                                event.type == "content_block_delta"
                                and event.delta.type == "text_delta"
                            ):
                                if ttft_ms is None:
                                    ttft_ms = elapsed_ms()
                                shown = True
                                yield TextDelta(kind="delta", text=event.delta.text)
                            elif (
                                event.type == "content_block_start"
                                and event.content_block.type == "fallback"
                            ):
                                yield FallbackNotice(
                                    kind="fallback", served_model=str(event.content_block.to.model)
                                )
                        message = await live.get_final_message()
                else:
                    message = await (
                        api.create(**body, betas=betas) if betas else api.create(**body)
                    )
            except Exception as exc:  # SDK and foreign errors alike; never BaseException
                error = await self._fail(
                    spec, bound, digest, ctx, started_at, exc,
                    latency_ms=elapsed_ms(), ttft_ms=ttft_ms,
                )  # fmt: skip
                raise error from exc
        try:
            result = await self._finish(
                spec, bound, digest, ctx, started_at, message, postprocess,
                latency_ms=elapsed_ms(), ttft_ms=ttft_ms, shown=shown,
            )  # fmt: skip
        except Exception as exc:  # a response of an unexpected shape
            error = await self._fail(
                spec, bound, digest, ctx, started_at, exc,
                latency_ms=elapsed_ms(), ttft_ms=ttft_ms,
            )  # fmt: skip
            raise error from exc
        if result.discard_partial:
            yield Discard()
        yield result

    async def _fail(
        self,
        spec: RouteSpec,
        bound: Binding,
        digest: str | None,
        ctx: CallContext,
        started_at: datetime,
        exc: Exception,
        *,
        latency_ms: int | None,
        ttft_ms: int | None,
    ) -> AIError:
        """Write the error row of a failed call and return the typed error to raise."""
        error = self._error(spec.route, exc)
        await self._write(
            self._record(
                spec, bound, digest, ctx, started_at,
                latency_ms=latency_ms, ttft_ms=ttft_ms, error_kind=_error_kind(exc),
            )
        )  # fmt: skip
        return error

    async def _flush_fences(self) -> None:
        counts = drain_truncations()
        try:
            await self._ledger.add_fence_truncations(counts)
        except Exception as exc:
            logger.error("ai fence counters write failed", extra={"error_type": type(exc).__name__})

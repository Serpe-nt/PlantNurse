"""The recording side of the ledger: one `ai_calls` row per API request (ai-routes.md 8).

Only the gateway (and the router, for stage counts) writes here. Stage counts and fence truncations are
monthly counters in the `package_state` store; everything else is the `ai_calls` table, which ai owns.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Protocol
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.ai.pricing import call_cost
from plantnurse.clock import Clock
from plantnurse.db.models.ai import AiCallRow
from plantnurse.domain.ai import PRICES, AiCallRecord, ModelPrice
from plantnurse.domain.enums import RouterStage
from plantnurse.domain.ids import AiCallId
from plantnurse.state import JsonValue, StateHandle

logger = logging.getLogger(__name__)

STAGES_KEY = "router_stages:{month}"  # {"1": n, ..., "6": n}
FENCE_KEY = "fence_truncations:{month}"  # {"<label>": n}


type Observer = Callable[[AiCallRecord, AiCallId], Awaitable[None]]


class Transactions(Protocol):
    def transaction(self) -> AbstractAsyncContextManager[AsyncSession]: ...


def _counts(value: JsonValue | None) -> dict[str, int]:
    """A stored counter object as {name: count}; anything else counts as empty."""
    if not isinstance(value, dict):
        return {}
    return {k: v for k, v in value.items() if isinstance(v, int) and not isinstance(v, bool)}


def month_key(at: datetime, zone: str) -> str:
    local = at.astimezone(ZoneInfo(zone))
    return f"{local.year:04d}-{local.month:02d}"


class Ledger:
    def __init__(
        self,
        db: Transactions,
        state: StateHandle,
        clock: Clock,
        zone: Callable[[], Awaitable[str]],
        prices: Mapping[str, ModelPrice] = PRICES,
    ) -> None:
        self._db = db
        self._state = state
        self._clock = clock
        self._zone = zone
        self._prices = prices
        self._observers: list[Observer] = []

    def add_observer(self, observer: Observer) -> None:
        """Called after each committed row (the cache and spend checks); an observer's failure is logged
        and never reaches the caller of the call that was recorded."""
        self._observers.append(observer)

    async def record_call(self, record: AiCallRecord) -> AiCallId:
        """One row, in its own transaction, so it survives a later failure of the caller's work."""
        usage = record.attempts
        cost_micros, cost_unknown = call_cost(usage, batch=record.is_batch, prices=self._prices)
        row = AiCallRow(
            route=record.route,
            requested_model=record.requested_model,
            served_model=record.served_model,
            fallback_served=record.fallback_served,
            effort=record.effort,
            is_batch=record.is_batch,
            batch_custom_id=record.batch_custom_id,
            prompt_version_shared=record.prompt_version_shared,
            prompt_version_route=record.prompt_version_route,
            schema_hash=record.schema_hash,
            input_tokens=sum(a.input_tokens for a in usage),
            output_tokens=sum(a.output_tokens for a in usage),
            cache_write_5m_tokens=sum(a.cache_write_5m_tokens for a in usage),
            cache_write_1h_tokens=sum(a.cache_write_1h_tokens for a in usage),
            cache_read_tokens=sum(a.cache_read_tokens for a in usage),
            cost_micros=cost_micros,
            cost_unknown=cost_unknown,
            latency_ms=record.latency_ms,
            ttft_ms=record.ttft_ms,
            stop_reason=record.stop_reason,
            refusal_category=record.refusal_category,
            error_kind=record.error_kind,
            response_id=record.response_id,
            clamped_fields=list(record.clamped_fields),
            diagnostics=None if record.diagnostics is None else dict(record.diagnostics),
            plant_id=record.plant_id,
            member_id=record.member_id,
            conversation_id=record.conversation_id,
            session_id=record.session_id,
            started_at=record.started_at,
        )
        async with self._db.transaction() as session:
            session.add(row)
            await session.flush()
            call_id = AiCallId(row.id)
        logger.info(
            "ai call recorded",
            extra={
                "route": record.route.value,
                "model": record.served_model or record.requested_model,
                "ai_call_id": int(call_id),
                "stop_reason": record.stop_reason,
                "error_kind": record.error_kind,
                "cost_micros": cost_micros,
            },
        )
        for observer in self._observers:
            try:
                await observer(record, call_id)
            except Exception as exc:  # a check is advice about the ledger, never part of the call
                logger.error(
                    "ai ledger observer failed",
                    extra={
                        "observer": getattr(observer, "__name__", "?"),
                        "error_type": type(exc).__name__,
                    },
                )
        return call_id

    async def batch_call_id(self, custom_id: str, batch_id: str) -> AiCallId | None:
        """The row already written for this item of this batch, so a re-read of its results adds none (cost
        is counted once). The batch id rides in the row's `diagnostics` (no column for it); a custom_id
        repeats across batches of one week, so it alone would drop a later batch's row."""
        async with self._db.transaction() as session:
            rows = (
                await session.execute(
                    select(AiCallRow.id, AiCallRow.diagnostics).where(
                        AiCallRow.is_batch, AiCallRow.batch_custom_id == custom_id
                    )
                )
            ).all()
        for row_id, diagnostics in rows:
            if isinstance(diagnostics, dict) and diagnostics.get("batch_id") == batch_id:
                return AiCallId(row_id)
        return None

    async def record_router_stage(self, stage: RouterStage, at: datetime) -> None:
        """Add one to the stage's count in `router_stages:<YYYY-MM>` (the household month of `at`)."""
        key = STAGES_KEY.format(month=month_key(at, await self._zone()))
        async with (
            self._db.transaction() as session
        ):  # the write lock is taken at once: no lost update
            counts = _counts(await self._state.get(session, key))
            name = str(int(stage))
            counts[name] = counts.get(name, 0) + 1
            payload: dict[str, JsonValue] = dict(counts)
            await self._state.set(session, key, payload)

    async def add_fence_truncations(self, counts: Mapping[str, int]) -> None:
        """Add truncation counts (by fence label) to `fence_truncations:<YYYY-MM>` for the current month."""
        if not counts:
            return
        key = FENCE_KEY.format(month=month_key(self._clock.now(), await self._zone()))
        async with self._db.transaction() as session:
            merged = _counts(await self._state.get(session, key))
            for label, n in counts.items():
                merged[label] = merged.get(label, 0) + n
            payload: dict[str, JsonValue] = dict(merged)
            await self._state.set(session, key, payload)

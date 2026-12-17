"""The ledger-query protocol over `ai_calls` (ai-routes.md 7, LedgerQueries).

Months and dates are household-local; storage stays UTC, so each query turns its local range into a UTC
range, reads only the columns it needs and aggregates in Python (a synthetic year of 15,000 rows is well
inside the 0.5 s bound). Orders are stated per method; ties break by name or ID.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Final, Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.clock import Clock
from plantnurse.db.models.ai import AiCallRow
from plantnurse.domain.ai import (
    CacheWarning,
    CallSummary,
    ClampCount,
    LocalDateRange,
    MonthRef,
    MonthSpend,
    MonthTotal,
    PlantCost,
    RefusalCount,
    RouteCacheReads,
    RouteModelSpend,
    StageCount,
    TokenTotals,
)
from plantnurse.domain.enums import Route, RouterStage
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import AiCallId, PlantId
from plantnurse.state import StateHandle

# Expected minimum cache-read ratios (starting values): a route with enough calls below its ratio is
# flagged. Routes with no cache policy, or no entry here, are never flagged.
EXPECTED_MIN_READ_RATIO: Final[Mapping[Route, float]] = {
    Route.chat: 0.6,  # starting value
    Route.general_chat: 0.6,  # starting value
    Route.daily_decision: 0.3,  # starting value
    Route.weekly_review: 0.2,  # starting value
    Route.photo_compare: 0.2,  # starting value
}
WARNING_MIN_CALLS: Final = 20  # starting value: fewer calls in the month are never flagged
MAX_MONTHS: Final = 36  # monthly_totals range limit (contract)
MAX_TOP_CALLS: Final = 100  # most_expensive_calls limit upper bound (contract)

_ROUTE_ORDER = {route: i for i, route in enumerate(Route)}


class Reads(Protocol):
    def session(self) -> AbstractAsyncContextManager[AsyncSession]: ...


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ValidationFailed("time_zone", "unknown_zone") from None


def _check_month(month: MonthRef) -> ZoneInfo:
    if not 1 <= month.month <= 12 or not 1 <= month.year <= 9998:
        raise ValidationFailed("month", "out_of_range")
    return _zone(month.time_zone)


def _month_start(year: int, month: int, zone: ZoneInfo) -> datetime:
    return datetime(year, month, 1, tzinfo=zone).astimezone(UTC)


def _next(year: int, month: int) -> tuple[int, int]:
    return (year + 1, 1) if month == 12 else (year, month + 1)


def _zero() -> TokenTotals:
    return TokenTotals(
        calls=0,
        input_tokens=0,
        output_tokens=0,
        cache_write_5m_tokens=0,
        cache_write_1h_tokens=0,
        cache_read_tokens=0,
        cost_micros=0,
        cost_unknown_calls=0,
    )


class _Acc:
    """Running token totals."""

    def __init__(self) -> None:
        self.calls = self.inp = self.out = self.w5 = self.w1 = self.read = 0
        self.cost = self.unknown = 0

    def add(self, row: Any) -> None:
        self.calls += 1
        self.inp += row.input_tokens
        self.out += row.output_tokens
        self.w5 += row.cache_write_5m_tokens
        self.w1 += row.cache_write_1h_tokens
        self.read += row.cache_read_tokens
        self.cost += row.cost_micros
        self.unknown += int(row.cost_unknown)

    def totals(self) -> TokenTotals:
        return TokenTotals(
            calls=self.calls,
            input_tokens=self.inp,
            output_tokens=self.out,
            cache_write_5m_tokens=self.w5,
            cache_write_1h_tokens=self.w1,
            cache_read_tokens=self.read,
            cost_micros=self.cost,
            cost_unknown_calls=self.unknown,
        )


class SqlLedgerQueries:
    def __init__(self, db: Reads, state: StateHandle, clock: Clock) -> None:
        self._db = db
        self._state = state
        self._clock = clock

    async def _rows(self, start: datetime, end: datetime) -> list[Any]:
        """Rows with `start <= started_at < end` (UTC), oldest first; only the columns queries use."""
        c = AiCallRow
        stmt = (
            select(
                c.id,
                c.route,
                c.requested_model,
                c.served_model,
                c.fallback_served,
                c.input_tokens,
                c.output_tokens,
                c.cache_write_5m_tokens,
                c.cache_write_1h_tokens,
                c.cache_read_tokens,
                c.cost_micros,
                c.cost_unknown,
                c.stop_reason,
                c.error_kind,
                c.refusal_category,
                c.clamped_fields,
                c.plant_id,
                c.started_at,
            )
            .where(c.started_at >= start, c.started_at < end)
            .order_by(c.started_at, c.id)
        )
        async with self._db.session() as session:
            return list((await session.execute(stmt)).all())

    async def _month_rows(self, month: MonthRef) -> list[Any]:
        zone = _check_month(month)
        ny, nm = _next(month.year, month.month)
        return await self._rows(
            _month_start(month.year, month.month, zone), _month_start(ny, nm, zone)
        )

    async def spend_by_route_model(self, month: MonthRef) -> tuple[RouteModelSpend, ...]:
        groups: dict[tuple[Route, str], _Acc] = defaultdict(_Acc)
        for row in await self._month_rows(month):
            groups[(row.route, row.served_model or row.requested_model)].add(row)
        return tuple(
            RouteModelSpend(route=route, served_model=model, totals=acc.totals())
            for (route, model), acc in sorted(
                groups.items(), key=lambda kv: (_ROUTE_ORDER[kv[0][0]], kv[0][1])
            )
        )

    async def monthly_totals(self, first: MonthRef, last: MonthRef) -> tuple[MonthTotal, ...]:
        zone = _check_month(first)
        _check_month(last)
        if first.time_zone != last.time_zone:
            raise ValidationFailed("time_zone", "differs")
        span = (last.year - first.year) * 12 + (last.month - first.month) + 1
        if span < 1 or span > MAX_MONTHS:
            raise ValidationFailed("range", "out_of_range")
        months: list[tuple[int, int]] = []
        y, m = first.year, first.month
        for _ in range(span):
            months.append((y, m))
            y, m = _next(y, m)
        rows = await self._rows(_month_start(*months[0], zone), _month_start(y, m, zone))
        buckets: dict[tuple[int, int], _Acc] = {ym: _Acc() for ym in months}
        for row in rows:
            local = row.started_at.astimezone(zone)
            buckets[(local.year, local.month)].add(row)
        return tuple(
            MonthTotal(year=ym[0], month=ym[1], totals=buckets[ym].totals()) for ym in months
        )

    async def cache_reads(self, month: MonthRef) -> tuple[RouteCacheReads, ...]:
        groups: dict[Route, _Acc] = defaultdict(_Acc)
        for row in await self._month_rows(month):
            if row.error_kind is not None and not (
                row.input_tokens
                + row.cache_write_5m_tokens
                + row.cache_write_1h_tokens
                + row.cache_read_tokens
            ):
                continue  # never reached the model (outage, date guard, rejected): not a cache call
            groups[row.route].add(row)
        out: list[RouteCacheReads] = []
        for route in sorted(groups, key=_ROUTE_ORDER.__getitem__):
            acc = groups[route]
            prompt = acc.inp + acc.w5 + acc.w1 + acc.read
            out.append(
                RouteCacheReads(
                    route=route,
                    calls=acc.calls,
                    cache_read_tokens=acc.read,
                    prompt_tokens=prompt,
                    read_ratio=acc.read / prompt if prompt else 0.0,
                    cache_write_5m_tokens=acc.w5,
                    cache_write_1h_tokens=acc.w1,
                )
            )
        return tuple(out)

    async def router_stage_counts(self, month: MonthRef) -> tuple[StageCount, ...]:
        _check_month(month)
        stored = await self._state_value(f"router_stages:{month.year:04d}-{month.month:02d}")
        return tuple(
            StageCount(stage=stage, count=_int(stored.get(str(int(stage)))))
            for stage in RouterStage
        )

    async def _state_value(self, key: str) -> Mapping[str, object]:
        async with self._db.session() as session:
            value = await self._state.get(session, key)
        return value if isinstance(value, dict) else {}

    async def clamp_counts(self, month: MonthRef) -> tuple[ClampCount, ...]:
        counts: dict[tuple[Route, str], int] = defaultdict(int)
        for row in await self._month_rows(month):
            fields = row.clamped_fields
            if isinstance(fields, list):
                for name in set(fields):  # a field named twice in one row counts once
                    counts[(row.route, str(name))] += 1
        return tuple(
            ClampCount(route=route, field=name, count=n)
            for (route, name), n in sorted(
                counts.items(), key=lambda kv: (_ROUTE_ORDER[kv[0][0]], kv[0][1])
            )
        )

    async def refusals(self, month: MonthRef) -> tuple[RefusalCount, ...]:
        refused: dict[tuple[Route, str | None], int] = defaultdict(int)
        served: dict[tuple[Route, str | None], int] = defaultdict(int)
        for row in await self._month_rows(month):
            if row.stop_reason == "refusal":
                refused[(row.route, row.refusal_category)] += 1
            if row.fallback_served:
                served[(row.route, None)] += 1  # a fallback-served call has no final refusal
        keys = set(refused) | set(served)
        return tuple(
            RefusalCount(
                route=route,
                category=category,
                refused=refused.get((route, category), 0),
                fallback_served=served.get((route, category), 0),
            )
            for route, category in sorted(
                keys, key=lambda k: (_ROUTE_ORDER[k[0]], k[1] is not None, k[1] or "")
            )
        )

    async def cost_per_plant(self, month: MonthRef) -> tuple[PlantCost, ...]:
        groups: dict[int, _Acc] = defaultdict(_Acc)
        for row in await self._month_rows(month):
            if row.plant_id is not None:
                groups[row.plant_id].add(row)
        ranked = sorted(groups.items(), key=lambda kv: (-kv[1].cost, kv[0]))
        return tuple(
            PlantCost(plant_id=PlantId(pid), calls=acc.calls, cost_micros=acc.cost)
            for pid, acc in ranked
        )

    async def month_to_date_spend(self, time_zone: str) -> MonthSpend:
        zone = _zone(time_zone)
        now = self._clock.now()
        local = now.astimezone(zone)
        rows = await self._rows(
            _month_start(local.year, local.month, zone), now + timedelta(microseconds=1)
        )
        acc = _Acc()
        for row in rows:
            acc.add(row)
        return MonthSpend(
            year=local.year, month=local.month, cost_micros=acc.cost, cost_unknown_calls=acc.unknown
        )

    async def most_expensive_calls(
        self, period: LocalDateRange, limit: int = 10
    ) -> tuple[CallSummary, ...]:
        zone = _zone(period.time_zone)
        if not 1 <= limit <= MAX_TOP_CALLS:
            raise ValidationFailed("limit", "out_of_range")
        if period.end < period.start:
            raise ValidationFailed("period", "end_before_start")
        start = _local_midnight(period.start, zone)
        end = _local_midnight(period.end + timedelta(days=1), zone)
        rows = sorted(
            await self._rows(start, end), key=lambda r: (-r.cost_micros, r.started_at, r.id)
        )[:limit]
        return tuple(
            CallSummary(
                ai_call_id=AiCallId(r.id),
                route=r.route,
                served_model=r.served_model or r.requested_model,
                started_at=r.started_at,
                plant_id=None if r.plant_id is None else PlantId(r.plant_id),
                input_tokens=r.input_tokens,
                output_tokens=r.output_tokens,
                cost_micros=r.cost_micros,
            )
            for r in rows
        )

    async def cache_warnings(self, month: MonthRef) -> tuple[CacheWarning, ...]:
        by_route = {r.route: r for r in await self.cache_reads(month)}
        out: list[CacheWarning] = []
        for route in Route:
            expected = EXPECTED_MIN_READ_RATIO.get(route)
            if expected is None:
                continue
            reads = by_route.get(route)
            calls = reads.calls if reads else 0
            ratio = reads.read_ratio if reads else 0.0
            out.append(
                CacheWarning(
                    route=route,
                    calls=calls,
                    measured_ratio=ratio,
                    expected_min=expected,
                    flagged=calls >= WARNING_MIN_CALLS and ratio < expected,
                )
            )
        return tuple(out)


def _local_midnight(day: date, zone: ZoneInfo) -> datetime:
    return datetime.combine(day, time(0, 0), tzinfo=zone).astimezone(UTC)


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0

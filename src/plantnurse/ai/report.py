"""The spend report (T51): what `scripts/ai_report.py` prints, built only through the LedgerQueries protocol.

A date range is listed month by month, oldest first (ai-routes.md 14 rule 3); the ten most expensive calls
are the one query over the range itself. Orders come from the queries; nothing here re-sorts, so the output
is deterministic for a ledger.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_FLOOR, Decimal
from typing import Final
from zoneinfo import ZoneInfo

from plantnurse.domain.ai import LedgerQueries, LocalDateRange, MonthRef, TokenTotals

TOP_CALLS: Final = 10  # the brief: the ten most expensive calls


def usd(micros: int) -> str:
    return f"${Decimal(micros) / Decimal(1_000_000):.6f}"


def _ratio(ratio: float, flagged: bool) -> str:
    """The read ratio to three places. A flagged ratio is cut down, never rounded up, so the line can never
    show a value at or above the minimum printed beside it."""
    if not flagged:
        return f"{ratio:.3f}"
    return f"{Decimal(repr(ratio)).quantize(Decimal('0.001'), rounding=ROUND_FLOOR)}"


def _tokens(t: TokenTotals) -> str:
    return (
        f"calls {t.calls}  in {t.input_tokens}  out {t.output_tokens}  "
        f"write5m {t.cache_write_5m_tokens}  write1h {t.cache_write_1h_tokens}  read {t.cache_read_tokens}  "
        f"cost {usd(t.cost_micros)}"
        + (f"  unknown-cost calls {t.cost_unknown_calls}" if t.cost_unknown_calls else "")
    )


def months_in(start: date, end: date, zone: str) -> tuple[MonthRef, ...]:
    out: list[MonthRef] = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        out.append(MonthRef(year=year, month=month, time_zone=zone))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return tuple(out)


async def _month(q: LedgerQueries, month: MonthRef) -> list[str]:
    lines = [f"== {month.year:04d}-{month.month:02d} ({month.time_zone})"]
    lines.append("-- spend and tokens by route and served model")
    spend = await q.spend_by_route_model(month)
    lines += [f"{s.route.value} / {s.served_model}: {_tokens(s.totals)}" for s in spend] or [
        "(no calls)"
    ]
    lines.append("-- cache reads per route (measured, expected minimum)")
    expected = {w.route: w for w in await q.cache_warnings(month)}
    for r in await q.cache_reads(month):
        warning = expected.get(r.route)
        beside = (
            f"expected >= {warning.expected_min:.2f}{'  FLAGGED' if warning.flagged else ''}"
            if warning
            else "expected -"
        )
        lines.append(
            f"{r.route.value}: calls {r.calls}  read {r.cache_read_tokens} of {r.prompt_tokens}  "
            f"ratio {_ratio(r.read_ratio, bool(warning and warning.flagged))}  {beside}"
        )
    lines.append("-- router stages")
    lines += [f"stage {int(s.stage)}: {s.count}" for s in await q.router_stage_counts(month)]
    lines.append("-- clamps by route and field")
    lines += [f"{c.route.value}.{c.field}: {c.count}" for c in await q.clamp_counts(month)] or [
        "(none)"
    ]
    lines.append("-- refusals by category and fallback-served calls")
    lines += [
        f"{r.route.value} / {r.category or 'none'}: refused {r.refused}  fallback-served {r.fallback_served}"
        for r in await q.refusals(month)
    ] or ["(none)"]
    lines.append("-- cost per plant")
    lines += [
        f"plant {int(p.plant_id)}: calls {p.calls}  cost {usd(p.cost_micros)}"
        for p in await q.cost_per_plant(month)
    ] or ["(none)"]
    return lines


async def render_report(q: LedgerQueries, start: date, end: date, zone: str) -> str:
    lines = [f"AI spend report {start.isoformat()} to {end.isoformat()} ({zone})"]
    for month in months_in(start, end, zone):
        lines += ["", *await _month(q, month)]
    lines += ["", f"== the {TOP_CALLS} most expensive calls in the range"]
    top = await q.most_expensive_calls(
        LocalDateRange(start=start, end=end, time_zone=zone), TOP_CALLS
    )
    local = ZoneInfo(zone)  # stored UTC, shown in the household zone the range was filtered by
    lines += [
        f"#{int(c.ai_call_id)} {c.started_at.astimezone(local).isoformat()} {c.route.value} / {c.served_model}  "
        f"plant {'-' if c.plant_id is None else int(c.plant_id)}  in {c.input_tokens}  out {c.output_tokens}  "
        f"cost {usd(c.cost_micros)}"
        for c in top
    ] or ["(no calls)"]
    return "\n".join(lines) + "\n"

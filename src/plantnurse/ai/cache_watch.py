"""Cache checks (T51): the per-turn chat invariant and the monthly read-ratio warning.

Both run after a ledger write (`ai/wiring/hardening.py` registers them as ledger observers) and the ratio check
also runs from a daily job. They only log and count; nothing here changes a call or blocks one.
Package state: `chat_invariant:<YYYY-MM>` and `cache_warning:<YYYY-MM>:<route>` (ai-routes.md 12).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from plantnurse.ai.ledger import Transactions, month_key
from plantnurse.ai.ledger_queries import EXPECTED_MIN_READ_RATIO
from plantnurse.clock import Clock
from plantnurse.db.models.ai import AiCallRow
from plantnurse.domain.ai import AiCallRecord, LedgerQueries, MonthRef
from plantnurse.domain.enums import Route
from plantnurse.domain.ids import AiCallId
from plantnurse.state import JsonValue, StateHandle

logger = logging.getLogger(__name__)

INVARIANT_KEY: Final = "chat_invariant:{month}"
WARNING_KEY: Final = "cache_warning:{month}:{route}"

# Starting values (T51), all in this one block.
WRITE_MAX_SHARE: Final = (
    0.5  # a later turn may write at most this share of its prompt (the reply plus the new input)
)
CACHE_TTL: Final = timedelta(
    hours=1
)  # a gap longer than this since the previous turn legitimately expires the entry
DIAGNOSTICS_LOG_CHARS: Final = 600  # the diagnostics object is logged cut to this many characters
CHAT_ROUTES: Final = (Route.chat, Route.general_chat)


@dataclass(frozen=True)
class TurnUsage:
    """The cache fields of one chat request, from its ledger row."""

    started_at: datetime
    input_tokens: int
    output_tokens: int
    write_5m: int
    write_1h: int
    read: int

    @property
    def writes(self) -> int:
        return self.write_5m + self.write_1h

    @property
    def prompt(self) -> int:
        return self.input_tokens + self.writes + self.read

    @property
    def cached(self) -> int:
        """The prompt up to the last breakpoint: what the next request has to read back."""
        return self.writes + self.read


def violations(
    turn: TurnUsage, previous: TurnUsage | None, turn_number: int = 3
) -> tuple[str, ...]:
    """The reasons a turn breaks the per-turn invariant (empty when healthy or not checkable).

    Turn 1 must write the 1 hour entry. Turn 2 must read the 1 hour system entry (read > 0): turn 1's answer is
    replayed as text without its thinking blocks, so turn 2 cannot reuse turn 1's tail entry (measured live on
    claude-sonnet-5-5, a "messages_changed" miss on turn 2 only, once per session). From turn 3 on a turn must
    read at least what the previous request cached; every later turn writes only a small part of its prompt
    (roughly the previous reply plus the new input).
    """
    if previous is None:
        return () if turn.write_1h > 0 else ("first_turn_wrote_no_1h_entry",)
    if turn.started_at - previous.started_at > CACHE_TTL:
        return ()  # the entry expired between the turns: nothing to hold against the prefix
    found: list[str] = []
    floor = 1 if turn_number == 2 else previous.cached
    if turn.read < floor:
        found.append("read_below_previous_prompt")
    if turn.prompt and turn.writes > WRITE_MAX_SHARE * turn.prompt:
        found.append("wrote_most_of_the_prompt")
    return tuple(found)


def _usage(row: AiCallRow) -> TurnUsage:
    return TurnUsage(
        row.started_at, row.input_tokens, row.output_tokens, row.cache_write_5m_tokens,
        row.cache_write_1h_tokens, row.cache_read_tokens,
    )  # fmt: skip


class CacheWatch:
    def __init__(
        self,
        *,
        db: Transactions,
        state: StateHandle,
        clock: Clock,
        zone: Callable[[], Awaitable[str]],
        queries: Callable[[], LedgerQueries],
    ) -> None:
        self._db = db
        self._state = state
        self._clock = clock
        self._zone = zone
        self._queries = queries
        # Short-circuit for the per-call observer: the household zone (read once, dropped by forget_zone) and
        # the (month, route) pairs whose warning marker is known to be set.
        self._zone_seen: str | None = None
        self._flagged: set[tuple[str, Route]] = set()

    async def _zone_name(self) -> str:
        if self._zone_seen is None:
            self._zone_seen = await self._zone()
        return self._zone_seen

    def forget_zone(self) -> None:
        """Read the household zone again on the next check (a settings change, or the daily job)."""
        self._zone_seen = None

    def _marked(self, route: Route) -> bool:
        """True when this month's warning marker for the route is known to be set: nothing left to find."""
        if self._zone_seen is None:
            return False
        return (month_key(self._clock.now(), self._zone_seen), route) in self._flagged

    async def on_call(self, record: AiCallRecord, call_id: AiCallId) -> None:
        """The ledger observer: the chat invariant for a chat row, the ratio check for a route that has one."""
        if record.route in CHAT_ROUTES and record.error_kind is None and not record.fallback_served:
            await self.check_chat_turn(call_id)
        if record.route in EXPECTED_MIN_READ_RATIO and not self._marked(record.route):
            await self.check_ratios()

    async def check_chat_turn(self, call_id: AiCallId) -> tuple[str, ...]:
        """Check one stored chat row against the row before it in its session; log and count a violation."""
        async with self._db.transaction() as session:
            row = await session.get(AiCallRow, int(call_id))
            if row is None or row.session_id is None:
                return ()
            earlier = (
                await session.execute(
                    select(AiCallRow)
                    .where(
                        AiCallRow.session_id == row.session_id,
                        AiCallRow.route == row.route,
                        AiCallRow.id < row.id,
                        AiCallRow.error_kind.is_(None),
                    )
                    .order_by(AiCallRow.id.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            turn_number = 1 + int(
                (
                    await session.execute(
                        select(func.count()).where(
                            AiCallRow.session_id == row.session_id,
                            AiCallRow.route == row.route,
                            AiCallRow.id < row.id,
                            AiCallRow.error_kind.is_(None),
                        )
                    )
                ).scalar_one()
            )
            found = violations(
                _usage(row), None if earlier is None else _usage(earlier), turn_number
            )
            key = INVARIANT_KEY.format(month=month_key(self._clock.now(), await self._zone_name()))
            stored = await self._state.get(session, key)
            counts = stored if isinstance(stored, dict) else {}
            checked, bad = _int(counts.get("checked")), _int(counts.get("violations"))
            payload: dict[str, JsonValue] = {
                "checked": checked + 1,
                "violations": bad + (1 if found else 0),
            }
            await self._state.set(session, key, payload)
            if found:
                logger.warning(
                    "chat cache invariant violated",
                    extra={
                        "route": row.route.value,
                        "ai_call_id": row.id,
                        "session_id": row.session_id,
                        "reasons": list(found),
                        "diagnostics": _short(row.diagnostics),
                    },
                )
            return found

    async def check_ratios(self) -> tuple[Route, ...]:
        """Log one warning per flagged route per month (a marker keeps it to one); the routes newly flagged."""
        zone = await self._zone_name()
        local = self._clock.now().astimezone(ZoneInfo(zone))
        ref = MonthRef(year=local.year, month=local.month, time_zone=zone)
        month = f"{ref.year:04d}-{ref.month:02d}"
        fresh: list[Route] = []
        for warning in await self._queries().cache_warnings(ref):
            if not warning.flagged:
                continue
            marker: dict[str, JsonValue] = {
                "calls": warning.calls,
                "ratio": round(warning.measured_ratio, 4),
                "at": self._clock.now().isoformat(),
            }
            async with self._db.transaction() as session:
                first = await self._state.set_if_absent(
                    session, WARNING_KEY.format(month=month, route=warning.route.value), marker
                )
            self._flagged.add((month, warning.route))  # the marker exists now, whoever wrote it
            if first:
                fresh.append(warning.route)
                logger.warning(
                    "cache read ratio below its expected minimum",
                    extra={
                        "route": warning.route.value,
                        "month": month,
                        "calls": warning.calls,
                        "ratio": round(warning.measured_ratio, 3),
                        "expected_min": warning.expected_min,
                    },
                )
        return tuple(fresh)

    async def counts(self, month: str) -> tuple[int, int]:
        """(checked, violations) of the chat invariant for a month."""
        async with self._db.transaction() as session:
            stored = await self._state.get(session, INVARIANT_KEY.format(month=month))
        counts = stored if isinstance(stored, dict) else {}
        return _int(counts.get("checked")), _int(counts.get("violations"))


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _short(value: object) -> str | None:
    if value is None:
        return None
    return json.dumps(value, sort_keys=True, default=str)[:DIAGNOSTICS_LOG_CHARS]


async def turns_in_session(db: Transactions, session_id: str) -> int:
    """How many ok chat rows a session has (used by tests and the report)."""
    async with db.transaction() as session:
        return int(
            (
                await session.execute(
                    select(func.count()).where(
                        AiCallRow.session_id == session_id, AiCallRow.error_kind.is_(None)
                    )
                )
            ).scalar_one()
        )

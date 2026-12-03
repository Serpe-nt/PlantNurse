"""The soft spend threshold (T51): an optional Household setting, never a cap.

After a ledger write (and hourly, and when the setting changes) `SpendWatch.check` compares month-to-date
spend with the threshold. The first time a month reaches it, the marker `spend_notice:<YYYY-MM>` and the
`spend_threshold_crossed` event are written in one transaction, so a month emits at most once. Delivering the
notice is the nudges package's job (`ai/wiring/hardening.py` hands the event to `AdminNotices`).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from decimal import Decimal
from typing import Final

from plantnurse.ai.ledger import Transactions, month_key
from plantnurse.clock import Clock
from plantnurse.domain import events as ev
from plantnurse.domain.ai import LedgerQueries
from plantnurse.domain.services import Household
from plantnurse.events import emit
from plantnurse.state import JsonValue, StateHandle

logger = logging.getLogger(__name__)

NOTICE_KEY: Final = "spend_notice:{month}"
MICROS: Final = Decimal(1_000_000)


class SpendWatch:
    def __init__(
        self,
        *,
        db: Transactions,
        state: StateHandle,
        clock: Clock,
        household: Callable[[], Household | None],
        queries: Callable[[], LedgerQueries],
    ) -> None:
        self._db = db
        self._state = state
        self._clock = clock
        self._household = household
        self._queries = queries
        # Short-circuit for the per-call observer: once this month's notice exists nothing can change until the
        # month turns (shortcut: the zone is read once; forget_zone() re-reads it after a settings change).
        self._zone_seen: str | None = None
        self._notified: str | None = None

    def forget_zone(self) -> None:
        self._zone_seen = None

    def _done_this_month(self) -> bool:
        if self._notified is None or self._zone_seen is None:
            return False
        return month_key(self._clock.now(), self._zone_seen) == self._notified

    async def check(self) -> bool:
        """Emit the event when this month's spend has reached the threshold and no notice was sent this month."""
        if self._done_this_month():
            return False
        household = self._household()
        if household is None:
            return False
        threshold = (await household.settings()).spend_soft_threshold_usd
        if threshold is None:
            return False
        self._zone_seen = await household.time_zone()
        spent = await self._queries().month_to_date_spend(self._zone_seen)
        spend_usd = Decimal(spent.cost_micros) / MICROS
        if spent.cost_micros <= 0 or spend_usd < threshold:
            return False
        month = f"{spent.year:04d}-{spent.month:02d}"
        now = self._clock.now()
        marker: dict[str, JsonValue] = {
            "emitted_at": now.isoformat(),
            "threshold_usd": str(threshold),
            "spend_usd": str(spend_usd),
        }
        async with self._db.transaction() as session:
            first = await self._state.set_if_absent(session, NOTICE_KEY.format(month=month), marker)
            if first:
                await emit(
                    session,
                    ev.SpendThresholdCrossedEvent(
                        occurred_at=now, month=month, threshold_usd=threshold, spend_usd=spend_usd
                    ),
                )
        self._notified = (
            month  # only after the commit: a rolled-back marker must not silence the month
        )
        if not first:
            return False
        logger.info("spend threshold crossed", extra={"month": month})
        return True

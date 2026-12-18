"""Registers T51: the cache checks, the soft spend threshold and its admin notice.

Everything here only watches the ledger. The checks run after each ledger write (an observer on the `Ledger`),
the spend check also hourly and when the threshold setting changes, the ratio check also daily. Both watches
read the household zone again after a settings change or a city change. Other
packages' protocols (Household, AdminNotices) are looked up when a call is made: they register after ai does.
"""

from __future__ import annotations

from datetime import datetime, time

from plantnurse.ai.cache_watch import CacheWatch
from plantnurse.ai.ledger import Ledger
from plantnurse.ai.spend import SpendWatch
from plantnurse.container import Container, Daily, Interval
from plantnurse.domain import events as ev
from plantnurse.domain.ai import AiCallRecord, LedgerQueries
from plantnurse.domain.enums import AdminNoticeKind
from plantnurse.domain.ids import AiCallId
from plantnurse.domain.nudges import AdminNotices, SpendThresholdPayload
from plantnurse.domain.services import Household

SPEND_CHECK_EVERY_S = 3600  # contract (ai-routes.md 12), a starting value
CACHE_WATCH_AT = time(4, 0)  # contract (ai-routes.md 12), household-local, a starting value
THRESHOLD_FIELD = "spend_soft_threshold_usd"


def register(container: Container) -> None:
    ledger = container.get(Ledger)
    state = container.state_for("ai")

    def household() -> Household | None:
        return container.get(Household) if container.has(Household) else None

    async def zone() -> str:
        home = household()
        return await home.time_zone() if home is not None else container.settings.default_time_zone

    def queries() -> LedgerQueries:
        return container.get(LedgerQueries)

    watch = CacheWatch(
        db=container.db, state=state, clock=container.clock, zone=zone, queries=queries
    )
    spend = SpendWatch(
        db=container.db, state=state, clock=container.clock, household=household, queries=queries
    )

    async def after_write(record: AiCallRecord, call_id: AiCallId) -> None:
        await watch.on_call(record, call_id)
        await spend.check()

    ledger.add_observer(after_write)

    async def spend_check(_now: datetime) -> None:
        await spend.check()

    async def cache_watch(_now: datetime) -> None:
        watch.forget_zone()
        await watch.check_ratios()

    async def settings_changed(event: ev.SettingsChangedEvent) -> None:
        watch.forget_zone()
        spend.forget_zone()
        if THRESHOLD_FIELD in event.fields:
            await spend.check()

    async def location_changed(_event: ev.LocationChangedEvent) -> None:
        # a city change can change the household zone, so both watches read it again
        watch.forget_zone()
        spend.forget_zone()

    async def notice(event: ev.SpendThresholdCrossedEvent) -> None:
        await container.get(AdminNotices).notice(
            f"spend_threshold:{event.month}",
            AdminNoticeKind.spend_threshold,
            SpendThresholdPayload(
                month=event.month, threshold_usd=event.threshold_usd, spend_usd=event.spend_usd
            ),
        )

    container.provide(CacheWatch, watch)
    container.provide(SpendWatch, spend)
    container.jobs.add("ai.spend_check", Interval(SPEND_CHECK_EVERY_S), (), spend_check)
    container.jobs.add("ai.cache_watch", Daily(at=CACHE_WATCH_AT), (), cache_watch)
    container.events.subscribe(ev.SettingsChangedEvent, "ai.spend_settings", settings_changed)
    container.events.subscribe(ev.LocationChangedEvent, "ai.watch_zone", location_changed)
    container.events.subscribe(ev.SpendThresholdCrossedEvent, "ai.spend_notice", notice)

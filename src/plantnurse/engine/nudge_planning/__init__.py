"""Nudge planning (T37): turns open occurrences into as few messages as possible.

`register(container)` provides `NudgeStore`, `UrgentAlerts` and `AdminNotices`, registers the jobs
`engine.plan`, `engine.release`, `engine.evening_reminder`, `engine.expire_claims`, `engine.escalate`
and `engine.quiet_week` (engine.md section 5) and subscribes to the events of nudges.md section 8.
Planning decides what to send and when; the bot's `NudgeSink` renders and sends.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from plantnurse.container import Container, Daily, EveryTick, SettingRef
from plantnurse.domain import events as ev
from plantnurse.domain.nudges import AdminNotices, NudgeStore, UrgentAlerts
from plantnurse.engine import constants as engine_k
from plantnurse.engine.nudge_planning import constants as k
from plantnurse.engine.nudge_planning.entries import AdminNoticesImpl, UrgentAlertsImpl
from plantnurse.engine.nudge_planning.planner import Planner
from plantnurse.engine.nudge_planning.release import Releaser
from plantnurse.engine.nudge_planning.store import NudgeStoreImpl

__all__ = ["register"]

# Events after which what is due, overdue or deliverable may have changed (nudges.md section 8).
_REPLAN: tuple[type[Any], ...] = (
    ev.OccurrenceCreatedEvent,
    ev.OccurrenceRedatedEvent,
    ev.OccurrenceResolvedEvent,
    ev.OccurrenceSnoozedEvent,
    ev.BulkCompletedEvent,
    ev.ReadingRecordedEvent,
    ev.VoidedEvent,
    ev.StatusChangedEvent,
    ev.PlantArchivedEvent,
    ev.SettingsChangedEvent,
)


def register(container: Container) -> None:
    store = NudgeStoreImpl(container)
    urgent = UrgentAlertsImpl(container, store)
    notices = AdminNoticesImpl(container, store)
    planner = Planner(container, store, urgent, notices)
    releaser = Releaser(container, store)
    container.provide(NudgeStore, store)
    container.provide(UrgentAlerts, urgent)
    container.provide(AdminNotices, notices)

    async def detach_legacy_alerts() -> None:  # rows of v1.0.0; 1.1.0 shipped no migration
        await store.detach_multi_plant_alerts()

    container.on_startup(detach_legacy_alerts)

    async def plan(now: datetime) -> None:
        await planner.plan(reconcile=True)

    async def release(now: datetime) -> None:
        await releaser.run(now)
        await planner.check_no_recipient(now)

    jobs = container.jobs
    jobs.add(k.JOB_PLAN, Daily(SettingRef("evaluation_time")), (engine_k.JOB_EVALUATE,), plan)
    jobs.add(k.JOB_RELEASE, EveryTick(), (), release, wake=lambda now: store.next_release(now))
    jobs.add(
        k.JOB_EVENING, Daily(SettingRef("evening_reminder_time")), (), planner.evening_reminder
    )
    jobs.add(
        k.JOB_EXPIRE_CLAIMS,
        EveryTick(),
        (),
        planner.expire_claims,
        wake=planner.next_claim_expiry,
    )
    jobs.add(k.JOB_ESCALATE, Daily(SettingRef("care_round_time")), (k.JOB_PLAN,), planner.escalate)
    jobs.add(
        k.JOB_QUIET_WEEK, Daily(SettingRef("care_round_time")), (k.JOB_PLAN,), planner.quiet_week
    )

    bus = container.events

    async def replan(event: Any) -> None:
        await planner.plan()

    async def evaluation_completed(event: ev.EvaluationCompletedEvent) -> None:
        await planner.plan(reconcile=True)

    async def member_removed(event: ev.MemberRemovedEvent) -> None:
        await planner.on_member_gone(event)
        await planner.plan()

    prefix = "engine.nudge_planning."
    for event_type in _REPLAN:
        bus.subscribe(event_type, f"{prefix}{event_type.event_type}", replan)
    bus.subscribe(
        ev.EvaluationCompletedEvent, f"{prefix}evaluation_completed", evaluation_completed
    )
    bus.subscribe(ev.SwitchesChangedEvent, f"{prefix}switches_changed", planner.on_switches_changed)
    bus.subscribe(ev.MemberRemovedEvent, f"{prefix}member_removed", member_removed)
    bus.subscribe(ev.ClaimExpiredEvent, f"{prefix}claim_expired", planner.on_claim_expired)

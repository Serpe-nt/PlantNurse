"""The release job (nudges.md section 5): the only caller of NudgeSink.deliver.

Each tick: first the due nudges (cut-off, nothing open, switch off, quiet hours, release), then the due
deliveries (cut-off, eligibility, begin_attempt, deliver, record_outcome). One failing nudge or delivery
never stops the rest, and a missing sink leaves deliveries pending.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from plantnurse.container import Container
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.enums import (
    NUDGE_SWITCH,
    ClaimState,
    DecisionAction,  # noqa: F401
    DeliveryReason,
    DeliveryState,
    NudgeKind,
    TaskState,
)
from plantnurse.domain.errors import NotFound
from plantnurse.domain.ids import PlantId
from plantnurse.domain.nudges import (
    CareMessageContent,
    ClaimQuestionContent,
    DueDelivery,
    Nudge,
    NudgeSink,
    OverdueTroublePayload,
    UrgentAlertContent,
)
from plantnurse.domain.services import Inventory, Tasks, Users
from plantnurse.engine.guards.facts import Deps
from plantnurse.engine.nudge_planning import constants as k
from plantnurse.engine.nudge_planning.content import occurrence_plants
from plantnurse.engine.nudge_planning.store import NudgeStoreImpl
from plantnurse.engine.nudge_planning.times import Rules, load_rules

logger = logging.getLogger(__name__)
_OPEN_STATES = (TaskState.open, TaskState.snoozed)


class Releaser:
    def __init__(self, container: Container, store: NudgeStoreImpl) -> None:
        self._c = container
        self._store = store
        self.deps = Deps(container)
        self._lock = asyncio.Lock()  # two overlapping ticks must not hand one delivery over twice
        self._warned_no_sink = False

    async def run(self, now: datetime) -> None:
        async with self._lock:
            rules = await load_rules(self._c)
            for nudge in await self._store.due_nudges(now):
                try:
                    await self._release_one(rules, nudge, now)
                except Exception as exc:
                    self._log("nudge release failed", nudge, exc)
            await self._deliver_due(rules, now)

    def _log(self, message: str, nudge: Nudge, exc: Exception) -> None:
        logger.error(
            message,
            extra={
                "nudge_id": int(nudge.id),
                "kind": nudge.kind.value,
                "error_type": type(exc).__name__,
            },
        )

    # -- nudges --------------------------------------------------------------------------------

    async def _is_open(self, occurrence_id: int) -> bool:
        try:
            return (await self.deps.get(Tasks).get(occurrence_id)).state in _OPEN_STATES  # type: ignore[arg-type]
        except NotFound:
            return False

    async def _anything_open(self, nudge: Nudge) -> bool:
        """False when the nudge asks about something that is no longer there to do."""
        content = nudge.content
        if isinstance(content, CareMessageContent) or nudge.kind is NudgeKind.evening_reminder:
            ids = [o for o, _ in occurrence_plants(content)]
            return any([await self._is_open(i) for i in ids])
        if isinstance(content, ClaimQuestionContent):
            try:
                occ = await self.deps.get(Tasks).get(content.occurrence_id)
            except NotFound:
                return False
            claim = occ.claim
            return (
                occ.state in _OPEN_STATES
                and claim is not None
                and claim.member_id == content.member_id
                and claim.state is ClaimState.expired_unconfirmed
            )
        if isinstance(content, UrgentAlertContent):
            if isinstance(content.payload, OverdueTroublePayload) and not await self._is_open(
                content.payload.occurrence_id
            ):
                return False
            return await self._any_plant_kept(content.plant_ids)
        return True

    async def _any_plant_kept(self, plant_ids: tuple[PlantId, ...]) -> bool:
        """False when every plant the alert names is archived or gone: nobody keeps it to warn about."""
        inventory = self.deps.get(Inventory)
        for plant_id in plant_ids:
            try:
                if (await inventory.plant(plant_id)).archived_at is None:
                    return True
            except NotFound:
                continue
        return False

    async def _release_one(self, rules: Rules, nudge: Nudge, now: datetime) -> None:
        if nudge.kind in k.CUT_OFF_KINDS and now >= rules.cutoff(nudge.local_date):
            await self._store.cancel(nudge.id, DeliveryReason.cut_off)
            return
        if not await self._anything_open(nudge):
            await self._store.cancel(nudge.id, DeliveryReason.nothing_open)
            return
        if nudge.kind is NudgeKind.quiet_week_note and not rules.settings.quiet_week_note_on:
            await self._store.cancel(nudge.id, DeliveryReason.switch_off)
            return
        if nudge.kind in k.ROUTINE_KINDS and rules.in_quiet(now):
            return  # defensive: planning never schedules one inside quiet hours
        content = nudge.content
        if isinstance(content, CareMessageContent) and content.report_month is not None:
            advisor = self.deps.opt(CareAdvisor)
            if advisor is not None:  # before the release: a crash between them repeats, never loses
                await advisor.mark_announced(content.report_month)
        await self._store.release(nudge.id)

    # -- deliveries ----------------------------------------------------------------------------

    async def _deliver_due(self, rules: Rules, now: datetime) -> None:
        sink = self.deps.opt(NudgeSink)
        if sink is None:
            if not self._warned_no_sink:
                logger.warning("no nudge sink registered; deliveries stay pending")
                self._warned_no_sink = True
            return
        self._warned_no_sink = False
        for due in await self._store.due_deliveries(now):
            try:
                await self._deliver_one(rules, sink, due, now)
            except Exception as exc:
                self._log("delivery failed", due.nudge, exc)

    async def _eligible(
        self, rules: Rules, nudge: Nudge, due: DueDelivery
    ) -> DeliveryReason | None:
        """None when the recipient may still be told, else why not."""
        users = self.deps.get(Users)
        member = due.delivery.member_id
        try:
            gone = (await users.member(member)).removed_at is not None
        except NotFound:
            gone = True
        if gone:
            return DeliveryReason.not_member
        if not await users.is_eligible(member, NUDGE_SWITCH[nudge.kind]):
            return DeliveryReason.switch_off
        if nudge.kind is NudgeKind.quiet_week_note and not rules.settings.quiet_week_note_on:
            return DeliveryReason.switch_off
        return None

    async def _deliver_one(
        self, rules: Rules, sink: NudgeSink, due: DueDelivery, now: datetime
    ) -> None:
        nudge, delivery = due.nudge, due.delivery
        if (
            delivery.state is DeliveryState.pending
            and nudge.kind in k.CUT_OFF_KINDS
            and now >= rules.cutoff(nudge.local_date)
        ):
            await self._store.skip(delivery.id, DeliveryReason.cut_off)
            return
        reason = await self._eligible(rules, nudge, due)
        if reason is not None:
            await self._store.skip(delivery.id, reason)
            return
        started = await self._store.begin_attempt(delivery.id)
        try:
            outcome = await sink.deliver(nudge, started)
        except Exception as exc:  # left uncertain; the store retries it once
            self._log("sink raised", nudge, exc)
            return
        await self._store.record_outcome(delivery.id, outcome)

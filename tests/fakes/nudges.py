"""In-memory fakes of the nudge protocols (nudges.md): NudgeStore, UrgentAlerts, AdminNotices, NudgeSink.

They share the FakeStore of tests.fakes.services (members, plants, clock, events). The store keeps
nudges, deliveries and pages in memory and enforces NudgeStore rules 1 to 19. UrgentAlerts and
AdminNotices compute release times from the household settings (quiet hours, section 2).

Test controls: nudge_store.nudges / .deliveries / .pages; sink.script(outcome) queues the next
outcome, sink.script_forbidden() queues a blocked failure, sink.sends records every page sent,
sink.page_size sets items per page; store.calls / fail_next / set_unavailable as in services.
"""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from plantnurse.clock import local_date
from plantnurse.config import DEFAULTS
from plantnurse.domain import events as ev
from plantnurse.domain.actor import SYSTEM, Actor, member_actor
from plantnurse.domain.enums import (
    AdminNoticeKind,
    DeliveryReason,
    DeliveryState,
    NudgeKind,
    NudgeState,
    TaskKind,
    TaskOrigin,
    UrgentAlertKind,
)
from plantnurse.domain.errors import Conflict, NotFound, PermissionDenied, Refused, ValidationFailed
from plantnurse.domain.ids import DeliveryId, MemberId, NudgeId, NudgePageId, OccurrenceId, PlantId
from plantnurse.domain.nudges import (
    KEY_PATTERN,
    AdminNoticeContent,
    AlertPayload,
    CareMessageContent,
    ClaimQuestionContent,
    Delivery,
    DeliveryFailed,
    DeliveryOutcome,
    DeliverySent,
    DeliveryUncertain,
    DueDelivery,
    EveningReminderContent,
    NewNudge,
    NoRecipientPayload,
    NoticePayload,
    Nudge,
    NudgeContent,
    NudgePage,
    PageSent,
    UrgentAlertContent,
    WeekCareDays,
)
from plantnurse.domain.services import NewOccurrence
from tests.fakes.engine import local_instant
from tests.fakes.services import FakeServices, FakeStore, in_quiet_hours, logged

_KEY = re.compile(KEY_PATTERN)
_FAILURES = (DeliveryReason.blocked, DeliveryReason.chat_not_found, DeliveryReason.rejected)


@dataclass
class _Del:
    id: DeliveryId
    nudge_id: NudgeId
    member_id: MemberId
    state: DeliveryState = DeliveryState.pending
    reason: DeliveryReason | None = None
    attempts: int = 0
    last_attempt_at: datetime | None = None
    sent_at: datetime | None = None


def content_occurrences(content: NudgeContent) -> list[tuple[OccurrenceId, PlantId]]:
    """Every (occurrence, plant) a care message or reminder names, in display order."""
    out: list[tuple[OccurrenceId, PlantId]] = []
    if isinstance(content, CareMessageContent):
        for group in (*content.trouble, *content.rooms):
            out.extend((i.occurrence_id, i.plant_id) for i in group.items)
        out.extend((i.occurrence_id, i.plant_id) for i in content.photo_requests)
        for link in content.soil_walks:
            out.extend(zip(link.occurrence_ids, link.plant_ids, strict=True))
    elif isinstance(content, EveningReminderContent):
        for group in content.rooms:
            out.extend((i.occurrence_id, i.plant_id) for i in group.items)
    return out


@logged("NudgeStore")
class FakeNudgeStore:
    """NudgeStore (nudges.md rules 1 to 19) over the shared store."""

    def __init__(self, store: FakeStore) -> None:
        self.s = store
        self.nudges: dict[NudgeId, Nudge] = {}
        self.deliveries_by_id: dict[DeliveryId, _Del] = {}
        self.pages_rows: list[NudgePage] = []

    # -- helpers -----------------------------------------------------------------------------------

    def _nudge(self, nudge_id: NudgeId) -> Nudge:
        try:
            return self.nudges[nudge_id]
        except KeyError:
            raise NotFound("nudge", nudge_id) from None

    def _del(self, delivery_id: DeliveryId) -> _Del:
        try:
            return self.deliveries_by_id[delivery_id]
        except KeyError:
            raise NotFound("delivery", delivery_id) from None

    def _view(self, d: _Del) -> Delivery:
        pages = tuple(
            sorted(
                (
                    p
                    for p in self.pages_rows
                    if p.nudge_id == d.nudge_id and p.member_id == d.member_id
                ),
                key=lambda p: p.page_no,
            )
        )
        return Delivery(
            id=d.id,
            nudge_id=d.nudge_id,
            member_id=d.member_id,
            state=d.state,
            reason=d.reason,
            attempts=d.attempts,
            last_attempt_at=d.last_attempt_at,
            sent_at=d.sent_at,
            pages=pages,
        )

    def _validate(
        self, kind: NudgeKind, content: NudgeContent, recipients: tuple[MemberId, ...]
    ) -> None:
        if content.kind is not kind:
            raise ValidationFailed("content", "kind_mismatch")
        if len(set(recipients)) != len(recipients):
            raise ValidationFailed("recipients", "duplicate")
        for m in recipients:
            self.s.member(m)

    def _add_deliveries(self, nudge_id: NudgeId, recipients: tuple[MemberId, ...]) -> None:
        have = {d.member_id for d in self.deliveries_by_id.values() if d.nudge_id == nudge_id}
        for m in recipients:
            if m not in have:
                did = DeliveryId(self.s.next_id("delivery"))
                self.deliveries_by_id[did] = _Del(did, nudge_id, m)

    # -- planning side -----------------------------------------------------------------------------

    async def create(self, new: NewNudge) -> Nudge:
        s = self.s
        if not _KEY.fullmatch(new.idempotency_key):
            raise ValidationFailed("idempotency_key", "format")
        for n in self.nudges.values():
            if n.idempotency_key == new.idempotency_key:
                return n
        self._validate(new.kind, new.content, new.recipients)
        if new.plant_id is not None:
            s.plant(new.plant_id)
        nudge = Nudge(
            id=NudgeId(s.next_id("nudge")),
            kind=new.kind,
            local_date=new.local_date,
            idempotency_key=new.idempotency_key,
            plant_id=new.plant_id,
            content=new.content,
            release_at=new.release_at,
            state=NudgeState.planned,
            cancel_reason=None,
            acknowledged_at=None,
            acknowledged_by=None,
            created_at=s.now(),
        )
        self.nudges[nudge.id] = nudge
        self._add_deliveries(nudge.id, new.recipients)
        return nudge

    async def revise(
        self,
        nudge_id: NudgeId,
        *,
        content: NudgeContent,
        release_at: datetime,
        recipients: tuple[MemberId, ...],
    ) -> Nudge:
        nudge = self._nudge(nudge_id)
        if nudge.state is not NudgeState.planned:
            raise Conflict("not_planned", current=nudge)
        self._validate(nudge.kind, content, recipients)
        nudge = nudge.model_copy(update={"content": content, "release_at": release_at})
        self.nudges[nudge_id] = nudge
        self._add_deliveries(nudge_id, recipients)
        return nudge

    async def cancel(self, nudge_id: NudgeId, reason: DeliveryReason) -> Nudge:
        nudge = self._nudge(nudge_id)
        if nudge.state is NudgeState.cancelled:
            return nudge
        if nudge.state is NudgeState.released:
            raise Conflict("released", current=nudge)
        nudge = nudge.model_copy(update={"state": NudgeState.cancelled, "cancel_reason": reason})
        self.nudges[nudge_id] = nudge
        for d in self.deliveries_by_id.values():
            if d.nudge_id == nudge_id and d.state is DeliveryState.pending:
                d.state, d.reason = DeliveryState.skipped, reason
        return nudge

    async def release(self, nudge_id: NudgeId) -> Nudge:
        nudge = self._nudge(nudge_id)
        if nudge.state is NudgeState.released:
            return nudge
        if nudge.state is NudgeState.cancelled:
            raise Conflict("cancelled", current=nudge)
        nudge = nudge.model_copy(update={"state": NudgeState.released})
        self.nudges[nudge_id] = nudge
        self.s.emit(
            ev.NudgeReleasedEvent, nudge_id=nudge_id, kind=nudge.kind, local_date=nudge.local_date
        )
        return nudge

    async def due_nudges(self, now: datetime) -> tuple[Nudge, ...]:
        rows = [
            n for n in self.nudges.values() if n.state is NudgeState.planned and n.release_at <= now
        ]
        return tuple(sorted(rows, key=lambda n: (n.release_at, n.id)))

    async def due_deliveries(self, now: datetime) -> tuple[DueDelivery, ...]:
        out = []
        for d in self.deliveries_by_id.values():
            nudge = self.nudges[d.nudge_id]
            if nudge.state is not NudgeState.released:
                continue
            retry = (
                d.state is DeliveryState.uncertain
                and d.attempts == 1
                and d.last_attempt_at is not None
                and d.last_attempt_at + DEFAULTS.nudge_retry_delay <= now
            )
            if d.state is DeliveryState.pending or retry:
                out.append((nudge, d))
        out.sort(key=lambda r: (r[0].release_at, r[0].id, r[1].member_id))
        return tuple(DueDelivery(nudge=n, delivery=self._view(d)) for n, d in out)

    async def begin_attempt(self, delivery_id: DeliveryId) -> Delivery:
        d = self._del(delivery_id)
        ok = d.state is DeliveryState.pending or (
            d.state is DeliveryState.uncertain and d.attempts == 1
        )
        if not ok:
            raise Conflict("not_due", current=self._view(d))
        d.state, d.attempts, d.last_attempt_at = (
            DeliveryState.uncertain,
            d.attempts + 1,
            self.s.now(),
        )
        return self._view(d)

    def _plant_ids_of_page(self, nudge: Nudge, page: PageSent) -> tuple[PlantId, ...]:
        content = nudge.content
        if isinstance(content, UrgentAlertContent):
            return content.plant_ids
        if isinstance(content, ClaimQuestionContent):
            return (content.plant_id,)
        if isinstance(content, AdminNoticeContent):
            payload = content.payload
            return (payload.plant_id,) if isinstance(payload, NoRecipientPayload) else ()
        plant_of = dict(content_occurrences(content))
        seen: list[PlantId] = []
        for oid in page.occurrence_ids:
            pid = plant_of.get(oid)
            if pid is not None and pid not in seen:
                seen.append(pid)
        return tuple(seen)

    async def record_outcome(self, delivery_id: DeliveryId, outcome: DeliveryOutcome) -> Delivery:
        d = self._del(delivery_id)
        # a member removed while the send ran: record its pages, the delivery stays skipped (rule 8)
        removed_mid_send = (
            d.state is DeliveryState.skipped
            and d.reason is DeliveryReason.not_member
            and d.attempts == 1
        )
        if d.state is not DeliveryState.uncertain and not removed_mid_send:
            raise Conflict("not_in_flight", current=self._view(d))
        if isinstance(outcome, DeliverySent) and not outcome.pages:
            raise ValidationFailed("pages", "empty")
        if isinstance(outcome, DeliveryFailed) and outcome.reason not in _FAILURES:
            raise ValidationFailed("reason", "not_a_failure")
        now = self.s.now()
        nudge = self.nudges[d.nudge_id]
        for page in outcome.pages:
            if any(
                p.nudge_id == d.nudge_id
                and p.member_id == d.member_id
                and p.page_no == page.page_no
                for p in self.pages_rows
            ):
                continue
            self.pages_rows.append(
                NudgePage(
                    id=NudgePageId(self.s.next_id("nudge_page")),
                    nudge_id=d.nudge_id,
                    kind=nudge.kind,
                    member_id=d.member_id,
                    page_no=page.page_no,
                    chat_id=page.chat_id,
                    message_id=page.message_id,
                    occurrence_ids=page.occurrence_ids,
                    plant_ids=self._plant_ids_of_page(nudge, page),
                    sent_at=now,
                )
            )
        if removed_mid_send:
            return self._view(d)
        if isinstance(outcome, DeliverySent):
            d.state, d.sent_at = DeliveryState.sent, now
        elif isinstance(outcome, DeliveryFailed):
            d.state, d.reason = DeliveryState.failed, outcome.reason
        return self._view(d)

    def _skippable(self, d: _Del) -> bool:
        return d.state is DeliveryState.pending or (
            d.state is DeliveryState.uncertain and d.attempts == 1
        )

    async def skip(self, delivery_id: DeliveryId, reason: DeliveryReason) -> Delivery:
        d = self._del(delivery_id)
        if d.state is DeliveryState.skipped:
            return self._view(d)
        if not self._skippable(d):
            raise Conflict("final", current=self._view(d))
        d.state, d.reason = DeliveryState.skipped, reason
        return self._view(d)

    async def skip_member(self, member_id: MemberId) -> tuple[DeliveryId, ...]:
        out = []
        for d in sorted(self.deliveries_by_id.values(), key=lambda d: d.id):
            if d.member_id == member_id and self._skippable(d):
                d.state, d.reason = DeliveryState.skipped, DeliveryReason.not_member
                out.append(d.id)
        return tuple(out)

    # -- reads -------------------------------------------------------------------------------------

    async def get(self, nudge_id: NudgeId) -> Nudge:
        return self._nudge(nudge_id)

    async def deliveries(self, nudge_id: NudgeId) -> tuple[Delivery, ...]:
        self._nudge(nudge_id)
        rows = [d for d in self.deliveries_by_id.values() if d.nudge_id == nudge_id]
        return tuple(self._view(d) for d in sorted(rows, key=lambda d: d.member_id))

    async def nudges_on(self, local_date: date, kind: NudgeKind | None = None) -> tuple[Nudge, ...]:
        rows = [
            n
            for n in self.nudges.values()
            if n.local_date == local_date and (kind is None or n.kind is kind)
        ]
        return tuple(sorted(rows, key=lambda n: n.id))

    async def released_care_messages(self, since: date) -> tuple[Nudge, ...]:
        rows = [
            n
            for n in self.nudges.values()
            if n.kind is NudgeKind.care_message
            and n.state is NudgeState.released
            and n.local_date >= since
        ]
        return tuple(sorted(rows, key=lambda n: (n.local_date, n.id)))

    async def page_at(self, chat_id: int, message_id: int) -> NudgePage | None:
        return next(
            (p for p in self.pages_rows if p.chat_id == chat_id and p.message_id == message_id),
            None,
        )

    async def pages(self, nudge_id: NudgeId) -> tuple[NudgePage, ...]:
        self._nudge(nudge_id)
        rows = [p for p in self.pages_rows if p.nudge_id == nudge_id]
        return tuple(sorted(rows, key=lambda p: (p.member_id, p.page_no)))

    async def pages_for_occurrence(self, occurrence_id: OccurrenceId) -> tuple[NudgePage, ...]:
        rows = [p for p in self.pages_rows if occurrence_id in p.occurrence_ids]
        return tuple(sorted(rows, key=lambda p: (p.nudge_id, p.member_id, p.page_no)))

    async def last_message_at(self, member_id: MemberId) -> datetime | None:
        rows = [
            d.sent_at
            for d in self.deliveries_by_id.values()
            if d.member_id == member_id and d.state is DeliveryState.sent and d.sent_at is not None
        ]
        return max(rows) if rows else None

    async def open_alerts(self, on: date, plant_id: PlantId | None = None) -> tuple[Nudge, ...]:
        first = on - timedelta(days=DEFAULTS.alert_open_days - 1)
        rows = [
            n
            for n in self.nudges.values()
            if n.kind is NudgeKind.urgent_alert
            and n.state is not NudgeState.cancelled
            and n.acknowledged_at is None
            and first <= n.local_date <= on
            and (
                plant_id is None
                or (isinstance(n.content, UrgentAlertContent) and plant_id in n.content.plant_ids)
            )
        ]
        return tuple(sorted(rows, key=lambda n: n.id))

    async def care_days_per_week(self, until: date, weeks: int = 8) -> tuple[WeekCareDays, ...]:
        if not 1 <= weeks <= 52:
            raise ValidationFailed("weeks", "range")
        monday = until - timedelta(days=until.weekday())
        released = {
            n.local_date
            for n in self.nudges.values()
            if n.kind is NudgeKind.care_message and n.state is NudgeState.released
        }
        out = []
        for i in range(weeks - 1, -1, -1):
            start = monday - timedelta(weeks=i)
            count = sum(1 for k in range(7) if start + timedelta(days=k) in released)
            out.append(WeekCareDays(week_start=start, care_days=count))
        return tuple(out)

    async def acknowledge(self, nudge_id: NudgeId, actor: Actor) -> Nudge:
        if not actor.can_log_care:
            raise PermissionDenied("acknowledge", actor.kind)
        nudge = self._nudge(nudge_id)
        if nudge.kind is not NudgeKind.urgent_alert:
            raise Refused("not_an_alert")
        if nudge.state is NudgeState.cancelled:
            raise Refused("cancelled")
        if nudge.acknowledged_at is not None:
            return nudge
        assert actor.member_id is not None
        nudge = nudge.model_copy(
            update={"acknowledged_at": self.s.now(), "acknowledged_by": actor.member_id}
        )
        self.nudges[nudge_id] = nudge
        self.s.emit(ev.NudgeAcknowledgedEvent, nudge_id=nudge_id, member_id=actor.member_id)
        return nudge


def quiet_end_after(store: FakeStore, at: datetime) -> datetime:
    """nudges.md section 2: at itself outside quiet hours, else the next quiet_hours_end."""
    cfg = store.settings
    zone = store.zone()
    local = at.astimezone(zone)
    if not in_quiet_hours(
        local.time().replace(second=0, microsecond=0), cfg.quiet_hours_start, cfg.quiet_hours_end
    ):
        return at
    candidate = local_instant(zone, local.date(), cfg.quiet_hours_end)
    if candidate <= at:
        candidate = local_instant(zone, local.date() + timedelta(days=1), cfg.quiet_hours_end)
    return candidate


@logged("UrgentAlerts")
class FakeUrgentAlerts:
    """UrgentAlerts: one nudge per alert key, released by the section 2 rules."""

    def __init__(self, store: FakeStore, nudges: FakeNudgeStore) -> None:
        self.s = store
        self.nudges = nudges

    async def raise_alert(
        self, key: str, kind: UrgentAlertKind, plant_ids: tuple[PlantId, ...], payload: AlertPayload
    ) -> Nudge:
        s = self.s
        if not _KEY.fullmatch(key) or len(key) > 180:
            raise ValidationFailed("key", "format")
        if not plant_ids:
            raise ValidationFailed("plant_ids", "empty")
        if len(set(plant_ids)) != len(plant_ids):
            raise ValidationFailed("plant_ids", "duplicate")
        if payload.kind is not kind:
            raise ValidationFailed("payload", "kind_mismatch")
        for p in plant_ids:
            s.plant(p)
        now = s.now()
        release = now if kind is UrgentAlertKind.frost else quiet_end_after(s, now)
        recipients = tuple(
            m.id for m in sorted(s.active_members(), key=lambda m: m.id) if m.urgent_alerts_on
        )
        return await self.nudges.create(
            NewNudge(
                kind=NudgeKind.urgent_alert,
                local_date=local_date(now, s.zone()),
                idempotency_key=f"urgent_alert:{key}",
                plant_id=plant_ids[0] if len(plant_ids) == 1 else None,
                content=UrgentAlertContent(
                    key=key, plant_ids=plant_ids, payload=payload, raised_at=now
                ),
                release_at=release,
                recipients=recipients,
            )
        )


@logged("AdminNotices")
class FakeAdminNotices:
    """AdminNotices: one nudge per notice key, to the admin whatever their switches."""

    def __init__(self, store: FakeStore, nudges: FakeNudgeStore) -> None:
        self.s = store
        self.nudges = nudges

    async def notice(self, key: str, kind: AdminNoticeKind, payload: NoticePayload) -> Nudge:
        s = self.s
        if not _KEY.fullmatch(key) or len(key) > 180:
            raise ValidationFailed("key", "format")
        if payload.kind is not kind:
            raise ValidationFailed("payload", "kind_mismatch")
        now = s.now()
        admin = s.admin_member()
        return await self.nudges.create(
            NewNudge(
                kind=NudgeKind.admin_notice,
                local_date=local_date(now, s.zone()),
                idempotency_key=f"admin_notice:{key}",
                plant_id=None,
                content=AdminNoticeContent(key=key, payload=payload, raised_at=now),
                release_at=quiet_end_after(s, now),
                recipients=(admin.id,),
            )
        )


@logged("NudgeSink")
class FakeNudgeSink:
    """NudgeSink: splits a nudge into pages, "sends" each (recording it) and reports the outcome.

    It applies no rule of its own. Scripted outcomes take precedence; sink.sends lists
    (chat_id, message_id, nudge_id) for every page sent."""

    def __init__(self, store: FakeStore, *, page_size: int = 6) -> None:
        self.s = store
        self.page_size = page_size
        self.sends: list[tuple[int, int, NudgeId]] = []
        self._script: deque[DeliveryOutcome] = deque()

    def script(self, outcome: DeliveryOutcome) -> None:
        self._script.append(outcome)

    def script_forbidden(self) -> None:
        self._script.append(DeliveryFailed(reason=DeliveryReason.blocked))

    def script_timeout(self) -> None:
        self._script.append(DeliveryUncertain())

    async def deliver(self, nudge: Nudge, delivery: Delivery) -> DeliveryOutcome:
        s = self.s
        if self._script:
            return self._script.popleft()
        chat_id = s.member(delivery.member_id).telegram_user_id
        pinned = {o for p in delivery.pages for o in p.occurrence_ids}
        todo = [o for o, _ in content_occurrences(nudge.content) if o not in pinned]
        content: Any = nudge.content
        single = not isinstance(content, CareMessageContent | EveningReminderContent)
        chunks: list[tuple[OccurrenceId, ...]] = (
            [()]
            if single
            else [tuple(todo[i : i + self.page_size]) for i in range(0, len(todo), self.page_size)]
        )
        first = max((p.page_no for p in delivery.pages), default=0) + 1
        pages = []
        for i, chunk in enumerate(chunks):
            message_id = s.next_id("tg_message")
            self.sends.append((chat_id, message_id, nudge.id))
            if nudge.kind is NudgeKind.urgent_alert and nudge.plant_id is not None:
                s.message_map[(chat_id, message_id)] = (
                    nudge.plant_id
                )  # the only kind that is mapped
            pages.append(
                PageSent(
                    page_no=first + i, chat_id=chat_id, message_id=message_id, occurrence_ids=chunk
                )
            )
        if not pages:  # a retry with every item already sent
            pages = [
                PageSent(
                    page_no=p.page_no,
                    chat_id=p.chat_id,
                    message_id=p.message_id,
                    occurrence_ids=p.occurrence_ids,
                )
                for p in delivery.pages
            ]
        return DeliverySent(pages=tuple(pages))


class FakeNudgeArrange:
    """NudgeArrange: the canonical household's IDs, switches, occurrences, transport script and counts.

    ids maps the canonical keys to IDs; store is the NudgeStore the nudge suites read back through."""

    def __init__(
        self,
        services: FakeServices,
        store: FakeNudgeStore,
        sink: FakeNudgeSink,
        ids: Mapping[str, int],
    ) -> None:
        self.services = services
        self.store = store
        self.sink = sink
        self.ids = ids
        self._n = 0

    def member_id(self, key: str) -> MemberId:
        return MemberId(self.ids[key])

    def plant_id(self, key: str) -> PlantId:
        return PlantId(self.ids[key])

    async def actor(self, key: str) -> Actor:
        member = await self.services.users.member(self.member_id(key))
        return member_actor(member.id, member.role)

    async def set_switches(
        self, member_key: str, *, care_messages: bool, urgent_alerts: bool
    ) -> None:
        await self.services.users.set_switches(
            await self.actor(member_key),
            self.member_id(member_key),
            care_messages=care_messages,
            urgent_alerts=urgent_alerts,
        )

    async def occurrence(self, plant_key: str, kind: TaskKind = TaskKind.water) -> OccurrenceId:
        self._n += 1
        today = self.services.store.today()
        occ = await self.services.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=self.plant_id(plant_key),
                kind=kind,
                origin=TaskOrigin.decision,
                due_on=today,
                earliest_on=today - timedelta(days=1),
                latest_on=today + timedelta(days=1),
                idempotency_key=f"nudge-arranged:{self._n}",
            ),
        )
        return occ.id

    async def events(self, event_type: str) -> list[Any]:
        return [e for e in self.services.store.events if e.event_type == event_type]

    async def mapped_plant(self, chat_id: int, message_id: int) -> PlantId | None:
        return await self.services.message_map.lookup(chat_id, message_id)

    async def telegram_id(self, member_key: str) -> int:
        return (await self.services.users.member(self.member_id(member_key))).telegram_user_id

    def script_timeout(self) -> None:
        self.sink.script_timeout()

    def script_forbidden(self) -> None:
        self.sink.script_forbidden()

    def transport_sends(self) -> int:
        return len(self.sink.sends)

    def ai_calls(self) -> int:
        return 0  # the fakes never call the AI

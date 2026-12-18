"""NudgeStore (nudges.md section 4): the nudges, deliveries and pages tables.

The planning side is called only by this package; the bot reads pages and calls `acknowledge`.
Every change that has an event writes it in the same transaction.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Any

from pydantic import TypeAdapter
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.config import DEFAULTS
from plantnurse.container import Container
from plantnurse.db.models.engine import DeliveryRow, NudgePageRow, NudgeRow
from plantnurse.domain import events as ev
from plantnurse.domain.actor import Actor
from plantnurse.domain.enums import (
    DeliveryReason,
    DeliveryState,
    NudgeKind,
    NudgeState,
)
from plantnurse.domain.errors import Conflict, NotFound, PermissionDenied, Refused, ValidationFailed
from plantnurse.domain.ids import DeliveryId, MemberId, NudgeId, NudgePageId, OccurrenceId, PlantId
from plantnurse.domain.nudges import (
    KEY_PATTERN,
    Delivery,
    DeliveryFailed,
    DeliveryOutcome,
    DeliverySent,
    DueDelivery,
    NewNudge,
    Nudge,
    NudgeContent,
    NudgePage,
    UrgentAlertContent,
    WeekCareDays,
)
from plantnurse.domain.services import Inventory, Users
from plantnurse.engine.nudge_planning.content import page_plant_ids
from plantnurse.events import emit

_KEY = re.compile(KEY_PATTERN)
_CONTENT: TypeAdapter[NudgeContent] = TypeAdapter(NudgeContent)
_FAILURES = (DeliveryReason.blocked, DeliveryReason.chat_not_found, DeliveryReason.rejected)


def _nudge_of(row: NudgeRow) -> Nudge:
    return Nudge(
        id=NudgeId(row.id),
        kind=row.kind,
        local_date=row.local_date,
        idempotency_key=row.idempotency_key,
        plant_id=None if row.plant_id is None else PlantId(row.plant_id),
        content=_CONTENT.validate_python(row.content),
        release_at=row.release_at,
        state=row.state,
        cancel_reason=row.cancel_reason,
        acknowledged_at=row.acknowledged_at,
        acknowledged_by=None if row.acknowledged_by is None else MemberId(row.acknowledged_by),
        created_at=row.created_at,
    )


def _page_of(row: NudgePageRow, nudge: Nudge) -> NudgePage:
    occurrence_ids = tuple(OccurrenceId(o) for o in row.occurrence_ids or ())
    return NudgePage(
        id=NudgePageId(row.id),
        nudge_id=nudge.id,
        kind=nudge.kind,
        member_id=MemberId(row.member_id),
        page_no=row.page_no,
        chat_id=row.chat_id,
        message_id=row.message_id,
        occurrence_ids=occurrence_ids,
        plant_ids=page_plant_ids(nudge.content, occurrence_ids),
        sent_at=row.sent_at,
    )


def _skippable(row: DeliveryRow) -> bool:
    """Pending, or uncertain and awaiting its one retry."""
    return row.state is DeliveryState.pending or (
        row.state is DeliveryState.uncertain and row.attempts == 1
    )


class NudgeStoreImpl:
    def __init__(self, container: Container) -> None:
        self._c = container

    def _now(self) -> datetime:
        return self._c.clock.now()

    # -- row helpers ---------------------------------------------------------------------------

    async def _row(self, session: AsyncSession, nudge_id: NudgeId) -> NudgeRow:
        row = await session.get(NudgeRow, int(nudge_id))
        if row is None:
            raise NotFound("nudge", nudge_id)
        return row

    async def _delivery_row(self, session: AsyncSession, delivery_id: DeliveryId) -> DeliveryRow:
        row = await session.get(DeliveryRow, int(delivery_id))
        if row is None:
            raise NotFound("delivery", delivery_id)
        return row

    async def _views(
        self, session: AsyncSession, rows: Sequence[DeliveryRow]
    ) -> tuple[Delivery, ...]:
        """Deliveries with the pages already recorded for each member."""
        out: list[Delivery] = []
        nudges: dict[int, Nudge] = {}
        for row in rows:
            nudge = nudges.get(row.nudge_id)
            if nudge is None:
                nudge = nudges[row.nudge_id] = _nudge_of(
                    await self._row(session, NudgeId(row.nudge_id))
                )
            pages = (
                await session.execute(
                    select(NudgePageRow)
                    .where(
                        NudgePageRow.nudge_id == row.nudge_id,
                        NudgePageRow.member_id == row.member_id,
                    )
                    .order_by(NudgePageRow.page_no)
                )
            ).scalars()
            out.append(
                Delivery(
                    id=DeliveryId(row.id),
                    nudge_id=NudgeId(row.nudge_id),
                    member_id=MemberId(row.member_id),
                    state=row.state,
                    reason=row.reason,
                    attempts=row.attempts,
                    last_attempt_at=row.last_attempt_at,
                    sent_at=row.sent_at,
                    pages=tuple(_page_of(p, nudge) for p in pages),
                )
            )
        return tuple(out)

    async def _view(self, session: AsyncSession, row: DeliveryRow) -> Delivery:
        return (await self._views(session, [row]))[0]

    async def _validate(
        self, kind: NudgeKind, content: NudgeContent, recipients: tuple[MemberId, ...]
    ) -> None:
        if content.kind is not kind:
            raise ValidationFailed("content", "kind_mismatch")
        if len(set(recipients)) != len(recipients):
            raise ValidationFailed("recipients", "duplicate")
        users = self._c.get(Users)
        for member in recipients:
            await users.member(member)  # NotFound for an unknown one

    async def _add_deliveries(
        self, session: AsyncSession, nudge_id: int, recipients: tuple[MemberId, ...]
    ) -> None:
        have = set(
            (
                await session.execute(
                    select(DeliveryRow.member_id).where(DeliveryRow.nudge_id == nudge_id)
                )
            ).scalars()
        )
        for member in recipients:
            if int(member) not in have:
                session.add(
                    DeliveryRow(
                        nudge_id=nudge_id,
                        member_id=int(member),
                        state=DeliveryState.pending,
                        attempts=0,
                    )
                )
        await session.flush()

    # -- planning side -------------------------------------------------------------------------

    async def by_key(self, idempotency_key: str) -> Nudge | None:
        """The nudge with that key in any state (not in the protocol; planning uses it)."""
        async with self._c.db.session() as session:
            row = (
                await session.execute(
                    select(NudgeRow).where(NudgeRow.idempotency_key == idempotency_key)
                )
            ).scalar_one_or_none()
            return None if row is None else _nudge_of(row)

    async def create(self, new: NewNudge) -> Nudge:
        if not _KEY.fullmatch(new.idempotency_key):
            raise ValidationFailed("idempotency_key", "format")
        existing = await self.by_key(new.idempotency_key)
        if existing is not None:
            return existing
        if new.release_at.tzinfo is None:
            raise ValidationFailed("release_at", "naive")
        await self._validate(new.kind, new.content, new.recipients)
        if new.plant_id is not None:
            await self._c.get(Inventory).plant(new.plant_id)  # NotFound
        try:
            async with self._c.db.transaction() as session:
                row = NudgeRow(
                    kind=new.kind,
                    local_date=new.local_date,
                    idempotency_key=new.idempotency_key,
                    plant_id=None if new.plant_id is None else int(new.plant_id),
                    content=new.content.model_dump(mode="json"),
                    release_at=new.release_at,
                    state=NudgeState.planned,
                    created_at=self._now(),
                )
                session.add(row)
                await session.flush()
                await self._add_deliveries(session, row.id, new.recipients)
                return _nudge_of(row)
        except IntegrityError:  # a concurrent create with the same key won
            existing = await self.by_key(new.idempotency_key)
            if existing is None:
                raise
            return existing

    async def revise(
        self,
        nudge_id: NudgeId,
        *,
        content: NudgeContent,
        release_at: datetime,
        recipients: tuple[MemberId, ...],
    ) -> Nudge:
        async with self._c.db.session() as session:
            current = _nudge_of(await self._row(session, nudge_id))
        if current.state is not NudgeState.planned:
            raise Conflict("not_planned", current=current)
        if release_at.tzinfo is None:
            raise ValidationFailed("release_at", "naive")
        await self._validate(current.kind, content, recipients)
        async with self._c.db.transaction() as session:
            row = await self._row(session, nudge_id)
            if row.state is not NudgeState.planned:
                raise Conflict("not_planned", current=_nudge_of(row))
            row.content = content.model_dump(mode="json")
            row.release_at = release_at
            await self._add_deliveries(session, row.id, recipients)
            return _nudge_of(row)

    async def cancel(self, nudge_id: NudgeId, reason: DeliveryReason) -> Nudge:
        async with self._c.db.transaction() as session:
            row = await self._row(session, nudge_id)
            if row.state is NudgeState.cancelled:
                return _nudge_of(row)
            if row.state is NudgeState.released:
                raise Conflict("released", current=_nudge_of(row))
            row.state, row.cancel_reason = NudgeState.cancelled, reason
            for d in (
                await session.execute(
                    select(DeliveryRow).where(
                        DeliveryRow.nudge_id == row.id, DeliveryRow.state == DeliveryState.pending
                    )
                )
            ).scalars():
                d.state, d.reason = DeliveryState.skipped, reason
            return _nudge_of(row)

    async def release(self, nudge_id: NudgeId) -> Nudge:
        async with self._c.db.transaction() as session:
            row = await self._row(session, nudge_id)
            if row.state is NudgeState.released:
                return _nudge_of(row)
            if row.state is NudgeState.cancelled:
                raise Conflict("cancelled", current=_nudge_of(row))
            row.state = NudgeState.released
            await emit(
                session,
                ev.NudgeReleasedEvent(
                    occurred_at=self._now(),
                    nudge_id=nudge_id,
                    kind=row.kind,
                    local_date=row.local_date,
                ),
            )
            return _nudge_of(row)

    async def due_nudges(self, now: datetime) -> tuple[Nudge, ...]:
        stmt = (
            select(NudgeRow)
            .where(NudgeRow.state == NudgeState.planned, NudgeRow.release_at <= now)
            .order_by(NudgeRow.release_at, NudgeRow.id)
        )
        async with self._c.db.session() as session:
            return tuple(_nudge_of(r) for r in (await session.execute(stmt)).scalars())

    async def due_deliveries(self, now: datetime) -> tuple[DueDelivery, ...]:
        stmt = (
            select(DeliveryRow, NudgeRow)
            .join(NudgeRow, NudgeRow.id == DeliveryRow.nudge_id)
            .where(
                NudgeRow.state == NudgeState.released,
                DeliveryRow.state.in_((DeliveryState.pending, DeliveryState.uncertain)),
            )
            .order_by(NudgeRow.release_at, NudgeRow.id, DeliveryRow.member_id)
        )
        async with self._c.db.session() as session:
            rows = [
                (d, n)
                for d, n in (await session.execute(stmt)).all()
                if d.state is DeliveryState.pending
                or (
                    d.attempts == 1
                    and d.last_attempt_at is not None
                    and d.last_attempt_at + DEFAULTS.nudge_retry_delay <= now
                )
            ]
            views = await self._views(session, [d for d, _ in rows])
            return tuple(
                DueDelivery(nudge=_nudge_of(n), delivery=v)
                for (_, n), v in zip(rows, views, strict=True)
            )

    async def next_release(self, now: datetime) -> datetime | None:
        """The earliest later instant something is due (a planned release or a retry): a wake hint."""
        async with self._c.db.session() as session:
            planned = (
                await session.execute(
                    select(func.min(NudgeRow.release_at)).where(
                        NudgeRow.state == NudgeState.planned, NudgeRow.release_at > now
                    )
                )
            ).scalar_one()
            retries = (
                await session.execute(
                    select(DeliveryRow.last_attempt_at).where(
                        DeliveryRow.state == DeliveryState.uncertain, DeliveryRow.attempts == 1
                    )
                )
            ).scalars()
            later = [r + DEFAULTS.nudge_retry_delay for r in retries if r is not None]
        later = [t for t in (*later, planned) if t is not None and t > now]
        return min(later) if later else None

    async def begin_attempt(self, delivery_id: DeliveryId) -> Delivery:
        async with self._c.db.transaction() as session:
            row = await self._delivery_row(session, delivery_id)
            if not _skippable(row):
                raise Conflict("not_due", current=await self._view(session, row))
            row.state, row.attempts, row.last_attempt_at = (
                DeliveryState.uncertain,
                row.attempts + 1,
                self._now(),
            )
            await session.flush()
            return await self._view(session, row)

    async def record_outcome(self, delivery_id: DeliveryId, outcome: DeliveryOutcome) -> Delivery:
        async with self._c.db.transaction() as session:
            row = await self._delivery_row(session, delivery_id)
            # A removal (skip_member) can land while the sink is sending: the pages it sent are
            # still real messages, so record them and leave the delivery skipped.
            removed_mid_send = (
                row.state is DeliveryState.skipped
                and row.reason is DeliveryReason.not_member
                and row.attempts == 1
            )
            if row.state is not DeliveryState.uncertain and not removed_mid_send:
                raise Conflict("not_in_flight", current=await self._view(session, row))
            if isinstance(outcome, DeliverySent) and not outcome.pages:
                raise ValidationFailed("pages", "empty")
            if isinstance(outcome, DeliveryFailed) and outcome.reason not in _FAILURES:
                raise ValidationFailed("reason", "not_a_failure")
            now = self._now()
            recorded = set(
                (
                    await session.execute(
                        select(NudgePageRow.page_no).where(
                            NudgePageRow.nudge_id == row.nudge_id,
                            NudgePageRow.member_id == row.member_id,
                        )
                    )
                ).scalars()
            )
            for page in outcome.pages:
                if page.page_no in recorded:  # the first row of a page number stays
                    continue
                recorded.add(page.page_no)
                session.add(
                    NudgePageRow(
                        nudge_id=row.nudge_id,
                        member_id=row.member_id,
                        page_no=page.page_no,
                        chat_id=page.chat_id,
                        message_id=page.message_id,
                        occurrence_ids=[int(o) for o in page.occurrence_ids],
                        sent_at=now,
                    )
                )
            if removed_mid_send:
                pass
            elif isinstance(outcome, DeliverySent):
                row.state, row.sent_at = DeliveryState.sent, now
            elif isinstance(outcome, DeliveryFailed):
                row.state, row.reason = DeliveryState.failed, outcome.reason
            await session.flush()
            return await self._view(session, row)

    async def skip(self, delivery_id: DeliveryId, reason: DeliveryReason) -> Delivery:
        async with self._c.db.transaction() as session:
            row = await self._delivery_row(session, delivery_id)
            if row.state is DeliveryState.skipped:
                return await self._view(session, row)
            if not _skippable(row):
                raise Conflict("final", current=await self._view(session, row))
            row.state, row.reason = DeliveryState.skipped, reason
            await session.flush()
            return await self._view(session, row)

    async def skip_member(self, member_id: MemberId) -> tuple[DeliveryId, ...]:
        async with self._c.db.transaction() as session:
            rows = (
                await session.execute(
                    select(DeliveryRow)
                    .where(DeliveryRow.member_id == int(member_id))
                    .order_by(DeliveryRow.id)
                )
            ).scalars()
            done: list[DeliveryId] = []
            for row in rows:
                if _skippable(row):
                    row.state, row.reason = DeliveryState.skipped, DeliveryReason.not_member
                    done.append(DeliveryId(row.id))
            return tuple(done)

    # -- reads ---------------------------------------------------------------------------------

    async def get(self, nudge_id: NudgeId) -> Nudge:
        async with self._c.db.session() as session:
            return _nudge_of(await self._row(session, nudge_id))

    async def deliveries(self, nudge_id: NudgeId) -> tuple[Delivery, ...]:
        async with self._c.db.session() as session:
            await self._row(session, nudge_id)
            rows = (
                await session.execute(
                    select(DeliveryRow)
                    .where(DeliveryRow.nudge_id == int(nudge_id))
                    .order_by(DeliveryRow.member_id)
                )
            ).scalars()
            return await self._views(session, list(rows))

    async def nudges_on(self, local_date: date, kind: NudgeKind | None = None) -> tuple[Nudge, ...]:
        stmt = select(NudgeRow).where(NudgeRow.local_date == local_date).order_by(NudgeRow.id)
        if kind is not None:
            stmt = stmt.where(NudgeRow.kind == kind)
        async with self._c.db.session() as session:
            return tuple(_nudge_of(r) for r in (await session.execute(stmt)).scalars())

    async def released_care_messages(self, since: date) -> tuple[Nudge, ...]:
        """The released care messages on local dates from `since` on (lapse counts, care-rules.md 7.11)."""
        stmt = (
            select(NudgeRow)
            .where(
                NudgeRow.kind == NudgeKind.care_message,
                NudgeRow.state == NudgeState.released,
                NudgeRow.local_date >= since,
            )
            .order_by(NudgeRow.local_date, NudgeRow.id)
        )
        async with self._c.db.session() as session:
            return tuple(_nudge_of(r) for r in (await session.execute(stmt)).scalars())

    async def _pages(self, session: AsyncSession, stmt: Any) -> tuple[NudgePage, ...]:
        out: list[NudgePage] = []
        nudges: dict[int, Nudge] = {}
        for row in (await session.execute(stmt)).scalars():
            nudge = nudges.get(row.nudge_id)
            if nudge is None:
                nudge = nudges[row.nudge_id] = _nudge_of(
                    await self._row(session, NudgeId(row.nudge_id))
                )
            out.append(_page_of(row, nudge))
        return tuple(out)

    async def page_at(self, chat_id: int, message_id: int) -> NudgePage | None:
        stmt = select(NudgePageRow).where(
            NudgePageRow.chat_id == chat_id, NudgePageRow.message_id == message_id
        )
        async with self._c.db.session() as session:
            found = await self._pages(session, stmt.limit(1))
        return found[0] if found else None

    async def pages(self, nudge_id: NudgeId) -> tuple[NudgePage, ...]:
        stmt = (
            select(NudgePageRow)
            .where(NudgePageRow.nudge_id == int(nudge_id))
            .order_by(NudgePageRow.member_id, NudgePageRow.page_no)
        )
        async with self._c.db.session() as session:
            await self._row(session, nudge_id)
            return await self._pages(session, stmt)

    async def pages_for_occurrence(self, occurrence_id: OccurrenceId) -> tuple[NudgePage, ...]:
        stmt = (
            select(NudgePageRow)
            .where(
                text(
                    "EXISTS (SELECT 1 FROM json_each(nudge_pages.occurrence_ids) AS j"
                    " WHERE j.value = :occurrence)"
                ).bindparams(occurrence=int(occurrence_id))
            )
            .order_by(NudgePageRow.nudge_id, NudgePageRow.member_id, NudgePageRow.page_no)
        )
        async with self._c.db.session() as session:
            return await self._pages(session, stmt)

    async def last_message_at(self, member_id: MemberId) -> datetime | None:
        stmt = select(func.max(DeliveryRow.sent_at)).where(
            DeliveryRow.member_id == int(member_id), DeliveryRow.state == DeliveryState.sent
        )
        async with self._c.db.session() as session:
            return (await session.execute(stmt)).scalar_one()

    async def detach_multi_plant_alerts(self) -> int:
        """Clear `plant_id` on urgent alerts naming several plants (rows v1.0.0 wrote with the first
        plant), so the purge cascade cannot delete an alert the other plants still need. Idempotent."""
        stmt = select(NudgeRow).where(
            NudgeRow.kind == NudgeKind.urgent_alert, NudgeRow.plant_id.is_not(None)
        )
        async with self._c.db.transaction() as session:
            changed = 0
            for row in (await session.execute(stmt)).scalars():
                if len(row.content.get("plant_ids", ())) > 1:
                    row.plant_id = None
                    changed += 1
            return changed

    async def open_alerts(self, on: date, plant_id: PlantId | None = None) -> tuple[Nudge, ...]:
        first = on - timedelta(days=DEFAULTS.alert_open_days - 1)
        stmt = (
            select(NudgeRow)
            .where(
                NudgeRow.kind == NudgeKind.urgent_alert,
                NudgeRow.state != NudgeState.cancelled,
                NudgeRow.acknowledged_at.is_(None),
                NudgeRow.local_date >= first,
                NudgeRow.local_date <= on,
            )
            .order_by(NudgeRow.id)
        )
        async with self._c.db.session() as session:
            rows = [_nudge_of(r) for r in (await session.execute(stmt)).scalars()]
        return tuple(
            n
            for n in rows
            if plant_id is None
            or (isinstance(n.content, UrgentAlertContent) and plant_id in n.content.plant_ids)
        )

    async def care_days_per_week(self, until: date, weeks: int = 8) -> tuple[WeekCareDays, ...]:
        if not 1 <= weeks <= 52:
            raise ValidationFailed("weeks", "range")
        monday = until - timedelta(days=until.weekday())
        first = monday - timedelta(weeks=weeks - 1)
        stmt = select(NudgeRow.local_date).where(
            NudgeRow.kind == NudgeKind.care_message,
            NudgeRow.state == NudgeState.released,
            NudgeRow.local_date >= first,
            NudgeRow.local_date <= monday + timedelta(days=6),
        )
        async with self._c.db.session() as session:
            released = set((await session.execute(stmt)).scalars())
        return tuple(
            WeekCareDays(
                week_start=start,
                care_days=sum(1 for n in range(7) if start + timedelta(days=n) in released),
            )
            for start in (first + timedelta(weeks=i) for i in range(weeks))
        )

    async def acknowledge(self, nudge_id: NudgeId, actor: Actor) -> Nudge:
        if not actor.can_log_care or actor.member_id is None:
            raise PermissionDenied("acknowledge", actor.kind)
        async with self._c.db.transaction() as session:
            row = await self._row(session, nudge_id)
            if row.kind is not NudgeKind.urgent_alert:
                raise Refused("not_an_alert")
            if row.state is NudgeState.cancelled:
                raise Refused("cancelled")
            if row.acknowledged_at is not None:
                return _nudge_of(row)
            now = self._now()
            row.acknowledged_at, row.acknowledged_by = now, int(actor.member_id)
            await emit(
                session,
                ev.NudgeAcknowledgedEvent(
                    occurred_at=now, nudge_id=nudge_id, member_id=actor.member_id
                ),
            )
            return _nudge_of(row)

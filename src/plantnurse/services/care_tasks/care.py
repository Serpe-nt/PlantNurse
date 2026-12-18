"""Care: care entries, readings, undo and void, the care cycle and environment events.

Rules: services.md (Care) and care-rules.md sections 1 to 3 and 9. Every mutating method takes an
Actor, writes one event in its own transaction, and never refuses real care because of advice.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.config import DEFAULTS
from plantnurse.db.models.services import (
    CareEventRow,
    EnvironmentEventRow,
    GrowthEntryRow,
    OperationRow,
    SoilReadingRow,
    TaskOccurrenceRow,
)
from plantnurse.domain import events as ev
from plantnurse.domain.actor import Actor
from plantnurse.domain.enums import (
    ActorKind,
    CareKind,
    CareOrigin,
    EnvironmentKind,
    FactState,
    LastWateringBand,
    LazyFact,
    ResolvedVia,
    TaskOrigin,
    TaskState,
    VoidReason,
)
from plantnurse.domain.errors import NotFound, PermissionDenied, Refused, ValidationFailed
from plantnurse.domain.ids import (
    CareEntryId,
    EnvironmentEventId,
    MemberId,
    OccurrenceId,
    OperationId,
    PlantId,
)
from plantnurse.domain.services import (
    CareCycle,
    CareEntry,
    CareInput,
    CareLogged,
    CycleHistory,
    EnvironmentEvent,
    Reading,
    ReadingInput,
    ReadingRecorded,
    UndoResult,
    UndoTarget,
)
from plantnurse.services.care_tasks.constants import (
    CANCEL_ARCHIVED,
    CANCEL_UNDONE,
    CYCLE_ORIGINS,
    INTAKE_BAND_DAYS,
    OBSERVED_KEY,
    PRE_SNOOZE_KEY,
    READY_KEY_PREFIX,
    WATERING_KINDS,
)
from plantnurse.services.care_tasks.deps import Deps
from plantnurse.services.care_tasks.intake import IntakeQuestions
from plantnurse.services.care_tasks.ops import (
    add_care_entry,
    add_reading,
    check_when,
    forget_pre_snooze,
    need_plant,
    occurrence_row,
    open_rows,
    require_member_row,
    reseat_must_do,
    resolve_row,
    set_fact,
)
from plantnurse.services.care_tasks.rows import (
    care_entry_of,
    environment_of,
    reading_of,
)
from plantnurse.services.common.hooks import IntakeAnswer
from plantnurse.services.common.permissions import require_admin, require_member, require_system
from plantnurse.services.common.plants import bump_care_state_revision, lock_plant
from plantnurse.services.common.uow import Tx, scope_memo

_DAY = timedelta(days=1)
_OP_LOG_CARE = "Care.log_care"
_OP_RECORD_READING = "Care.record_reading"


def _op_key(method: str, operation_id: str) -> str:
    """The operations-table key of a Care write (namespaced: Tasks keeps bare operation IDs there)."""
    return f"{method}:{operation_id}"


@dataclass
class _Record:
    """One record an undo or void touches."""

    kind: str  # care, reading or growth
    row: CareEventRow | SoilReadingRow | GrowthEntryRow
    plant_id: PlantId
    recorded_by: int
    recorded_at: datetime

    @property
    def voided(self) -> bool:
        return self.row.voided_at is not None

    @property
    def ref(self) -> str:
        return f"{self.kind}:{self.row.id}"


class CareService:
    def __init__(self, deps: Deps, intake: IntakeQuestions) -> None:
        self._d = deps
        self._intake = intake

    # -- writes ------------------------------------------------------------------------------------

    async def log_care(
        self,
        actor: Actor,
        plant_id: PlantId,
        care: CareInput,
        *,
        occurrence_id: OccurrenceId | None = None,
        operation_id: OperationId | None = None,
    ) -> CareLogged:
        require_member(actor, "log_care")
        assert actor.member_id is not None
        if care.strength is not None and care.kind is not CareKind.feed:
            raise ValidationFailed("strength", "feed_only")
        if care.check_result is not None and care.kind is not CareKind.pest_check:
            raise ValidationFailed("check_result", "pest_check_only")
        if care.amount_ml is not None and care.amount_ml <= 0:
            raise ValidationFailed("amount_ml", "out_of_range")
        async with self._d.uow.transaction() as tx:
            await lock_plant(tx, plant_id)
            if operation_id is not None:
                first = await self._first_care(tx, operation_id)
                if first is not None:
                    tx.no_event()
                    return first
            when = check_when(tx.now, care.happened_at)
            member = care.member_id if care.member_id is not None else actor.member_id
            if care.member_id is not None:
                await require_member_row(tx, care.member_id)
            if occurrence_id is not None:
                await occurrence_row(tx, occurrence_id)
            row, resolved = await add_care_entry(
                tx,
                plant_id=plant_id,
                member_id=member,
                recorded_by=actor.member_id,
                kind=care.kind,
                happened_at=when,
                origin=CareOrigin.app,
                approximate=care.approximate,
                occurrence_id=occurrence_id,
                amount_ml=care.amount_ml,
                strength=care.strength,
                check_result=care.check_result,
                operation_id=operation_id,
            )
            revision = await bump_care_state_revision(tx, plant_id)
            await tx.emit(
                ev.CareLoggedEvent,
                entry_id=CareEntryId(row.id),
                plant_id=plant_id,
                kind=row.kind,
                origin=row.origin,
                approximate=row.approximate,
                member_id=MemberId(row.member_id),
                resolved_occurrence_ids=resolved,
                care_state_revision=revision,
            )
            done = CareLogged(
                entry=care_entry_of(row),
                resolved_occurrence_ids=resolved,
                care_state_revision=revision,
            )
            if operation_id is not None:
                self._keep_first(tx, _OP_LOG_CARE, operation_id, done)
            return done

    @staticmethod
    def _keep_first(
        tx: Tx, method: str, operation_id: str, result: CareLogged | ReadingRecorded
    ) -> None:
        """Keep the first result so a replay returns it unchanged (services.md rule 7)."""
        tx.session.add(
            OperationRow(
                operation_id=_op_key(method, operation_id),
                method=method,
                result=result.model_dump(mode="json"),
                created_at=tx.now,
            )
        )

    async def _first_care(self, tx: Tx, operation_id: str) -> CareLogged | None:
        """The result of an earlier call with this operation_id: the kept one, or (for a record
        written before results were kept) rebuilt from the records."""
        kept = await tx.session.get(OperationRow, _op_key(_OP_LOG_CARE, operation_id))
        if kept is not None:
            return CareLogged.model_validate(kept.result)
        stmt = select(CareEventRow).where(CareEventRow.operation_id == operation_id)
        row = (await tx.session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        ref = f"care:{row.id}"
        occ_stmt = (
            select(TaskOccurrenceRow.id)
            .where(
                TaskOccurrenceRow.resolved_record == ref,
                TaskOccurrenceRow.resolved_via == ResolvedVia.care,
            )
            .order_by(TaskOccurrenceRow.id)
        )
        resolved = tuple(OccurrenceId(i) for i in (await tx.session.execute(occ_stmt)).scalars())
        plant = await lock_plant(tx, PlantId(row.plant_id))
        return CareLogged(
            entry=care_entry_of(row),
            resolved_occurrence_ids=resolved,
            care_state_revision=plant.care_state_revision,
        )

    async def log_intake_watering(
        self,
        actor: Actor,
        plant_id: PlantId,
        band: LastWateringBand,
        *,
        occurrence_id: OccurrenceId | None = None,
    ) -> CareEntry | None:
        require_member(actor, "log_intake_watering")
        assert actor.member_id is not None
        async with self._d.uow.transaction() as tx:
            await lock_plant(tx, plant_id)
            if band is LastWateringBand.unknown:  # "I don't know" stores nothing
                tx.no_event()
                return None
            when = tx.now - INTAKE_BAND_DAYS[band] * _DAY
            row, _ = await add_care_entry(
                tx,
                plant_id=plant_id,
                member_id=actor.member_id,
                recorded_by=actor.member_id,
                kind=CareKind.water,
                happened_at=when,
                origin=CareOrigin.intake,
                approximate=True,
                reconcile=False,
            )
            await set_fact(tx, plant_id, LazyFact.last_watering, FactState.answered)
            resolved = await self._intake.answer(
                tx,
                IntakeAnswer(
                    actor=actor,
                    plant_id=plant_id,
                    facts=(LazyFact.last_watering,),
                    state=FactState.answered,
                    occurrence_id=occurrence_id,
                ),
            )
            revision = await bump_care_state_revision(tx, plant_id)
            await tx.emit(
                ev.CareLoggedEvent,
                entry_id=CareEntryId(row.id),
                plant_id=plant_id,
                kind=row.kind,
                origin=row.origin,
                approximate=True,
                member_id=actor.member_id,
                resolved_occurrence_ids=resolved,
                care_state_revision=revision,
            )
            return care_entry_of(row)

    async def record_reading(
        self,
        actor: Actor,
        plant_id: PlantId,
        reading: ReadingInput,
        *,
        occurrence_id: OccurrenceId | None = None,
        operation_id: OperationId | None = None,
    ) -> ReadingRecorded:
        require_member(actor, "record_reading")
        assert actor.member_id is not None
        today = await self._d.today()
        async with self._d.uow.transaction() as tx:
            plant = await lock_plant(tx, plant_id)
            if operation_id is not None:
                first = await self._first_reading(tx, operation_id)
                if first is not None:
                    tx.no_event()
                    return first
            when = check_when(tx.now, reading.happened_at)
            member = reading.member_id if reading.member_id is not None else actor.member_id
            if reading.member_id is not None:
                await require_member_row(tx, reading.member_id)
            if occurrence_id is not None:
                await occurrence_row(tx, occurrence_id)
            _, result = await add_reading(
                tx,
                self._d.guard(),
                plant,
                today=today,
                reading=reading,
                member_id=member,
                recorded_by=actor.member_id,
                happened_at=when,
                occurrence_id=occurrence_id,
                operation_id=operation_id,
            )
            await tx.emit(
                ev.ReadingRecordedEvent,
                reading_id=result.reading.id,
                plant_id=plant_id,
                meaning=result.reading.meaning,
                opened_watering_id=result.opened_watering_id,
                resolved_occurrence_ids=result.resolved_occurrence_ids,
                released_claim_ids=result.released_claim_ids,
                care_state_revision=result.care_state_revision,
            )
            if operation_id is not None:
                self._keep_first(tx, _OP_RECORD_READING, operation_id, result)
            return result

    async def _first_reading(self, tx: Tx, operation_id: str) -> ReadingRecorded | None:
        kept = await tx.session.get(OperationRow, _op_key(_OP_RECORD_READING, operation_id))
        if kept is not None:
            return ReadingRecorded.model_validate(kept.result)
        stmt = select(SoilReadingRow).where(SoilReadingRow.operation_id == operation_id)
        row = (await tx.session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        occ = select(TaskOccurrenceRow)
        by_ref = occ.where(
            TaskOccurrenceRow.resolved_record == f"reading:{row.id}",
            TaskOccurrenceRow.resolved_via == ResolvedVia.care,
        ).order_by(TaskOccurrenceRow.id)
        opened = occ.where(TaskOccurrenceRow.idempotency_key == f"{READY_KEY_PREFIX}{row.id}")
        opened_row = (await tx.session.execute(opened)).scalar_one_or_none()
        plant = await lock_plant(tx, PlantId(row.plant_id))
        return ReadingRecorded(
            reading=reading_of(row),
            opened_watering_id=None if opened_row is None else OccurrenceId(opened_row.id),
            resolved_occurrence_ids=tuple(
                OccurrenceId(r.id) for r in (await tx.session.execute(by_ref)).scalars()
            ),
            # a 1.0.0 reading kept no trace of the claims it released (the occurrence only says
            # `released`, not by what), so a replay of that one operation cannot report them
            released_claim_ids=(),
            care_state_revision=plant.care_state_revision,
        )

    # -- undo and void -----------------------------------------------------------------------------

    @staticmethod
    async def _records(session: AsyncSession, target: UndoTarget) -> list[_Record]:
        """Every record the target names (a batch: its care entries by ID); NotFound for none."""
        if target.kind == "batch":
            stmt = (
                select(CareEventRow)
                .where(CareEventRow.batch_id == target.batch_id)
                .order_by(CareEventRow.id)
            )
            found = [] if target.batch_id is None else list((await session.execute(stmt)).scalars())
            if not found:
                raise NotFound("batch", target.batch_id)
            return [
                _Record("care", c, PlantId(c.plant_id), c.recorded_by, c.recorded_at) for c in found
            ]
        if target.kind == "care":
            care = None if target.id is None else await session.get(CareEventRow, target.id)
            if care is None:
                raise NotFound("care_entry", target.id)
            return [
                _Record("care", care, PlantId(care.plant_id), care.recorded_by, care.recorded_at)
            ]
        if target.kind == "reading":
            read = None if target.id is None else await session.get(SoilReadingRow, target.id)
            if read is None:
                raise NotFound("reading", target.id)
            return [
                _Record("reading", read, PlantId(read.plant_id), read.recorded_by, read.recorded_at)
            ]
        growth = None if target.id is None else await session.get(GrowthEntryRow, target.id)
        if growth is None:
            raise NotFound("growth_entry", target.id)
        # a growth entry has no separate recorder: the member who entered it is its member
        return [
            _Record(
                "growth", growth, PlantId(growth.plant_id), growth.member_id, growth.recorded_at
            )
        ]

    @staticmethod
    def _undo_allowed(actor: Actor, records: list[_Record]) -> bool:
        if actor.kind is ActorKind.admin:
            return True
        return actor.kind is ActorKind.helper and all(
            r.recorded_by == actor.member_id for r in records
        )

    @staticmethod
    def _noop(records: list[_Record], revision: int) -> UndoResult:
        return UndoResult(
            undone=False,
            plant_ids=tuple(sorted({r.plant_id for r in records})),
            reopened_occurrence_ids=(),
            cancelled_occurrence_ids=(),
            care_state_revision=revision,
        )

    async def can_undo(self, actor: Actor, target: UndoTarget) -> bool:
        if actor.kind not in (ActorKind.admin, ActorKind.helper):
            return False
        async with self._d.uow.session() as session:
            records = await self._records(session, target)
        now = self._d.now()
        return (
            not all(r.voided for r in records)
            and self._undo_allowed(actor, records)
            and all(now - r.recorded_at <= DEFAULTS.undo_window for r in records)
        )

    async def undo(self, actor: Actor, target: UndoTarget) -> UndoResult:
        require_member(actor, "undo")
        return await self._void(actor, target, VoidReason.undo)

    async def void(self, actor: Actor, target: UndoTarget) -> UndoResult:
        require_admin(actor, "void")
        return await self._void(actor, target, VoidReason.admin_void)

    async def _void(self, actor: Actor, target: UndoTarget, reason: VoidReason) -> UndoResult:
        today = await self._d.today()
        async with self._d.uow.transaction() as tx:
            records = await self._records(tx.session, target)
            if reason is VoidReason.undo and not self._undo_allowed(actor, records):
                raise PermissionDenied("undo", actor.kind)
            plants = sorted({r.plant_id for r in records})
            if all(r.voided for r in records):
                tx.no_event()
                rows = [await lock_plant(tx, p) for p in plants]
                return self._noop(records, max(p.care_state_revision for p in rows))
            if reason is VoidReason.undo and any(
                tx.now - r.recorded_at > DEFAULTS.undo_window for r in records
            ):
                raise Refused("undo_expired")
            reopened: list[OccurrenceId] = []
            cancelled: list[OccurrenceId] = []
            for rec in records:
                if rec.voided:
                    continue
                rec.row.voided_at = tx.now
                rec.row.voided_by = actor.member_id
                if isinstance(rec.row, CareEventRow | SoilReadingRow):
                    rec.row.void_reason = reason
                await tx.session.flush()
                await bump_care_state_revision(tx, rec.plant_id)
                await self._reopen_and_cancel(tx, rec, reopened, cancelled, today)
            revisions = [(await lock_plant(tx, p)).care_state_revision for p in plants]
            await tx.emit(
                ev.VoidedEvent,
                target_kind=target.kind,
                record_ids=tuple(r.row.id for r in records),
                plant_ids=tuple(plants),
                reason=reason,
                reopened_occurrence_ids=tuple(reopened),
                cancelled_occurrence_ids=tuple(cancelled),
            )
            return UndoResult(
                undone=True,
                plant_ids=tuple(plants),
                reopened_occurrence_ids=tuple(reopened),
                cancelled_occurrence_ids=tuple(cancelled),
                care_state_revision=max(revisions),
            )

    async def _reopen_and_cancel(
        self,
        tx: Tx,
        rec: _Record,
        reopened: list[OccurrenceId],
        cancelled: list[OccurrenceId],
        today: date,
    ) -> None:
        """Reopen what the record completed or reconciled; cancel what was created from it."""
        stmt = (
            select(TaskOccurrenceRow)
            .where(
                TaskOccurrenceRow.state == TaskState.done,
                TaskOccurrenceRow.resolved_record == rec.ref,
            )
            .order_by(TaskOccurrenceRow.id)
        )
        archived = (await lock_plant(tx, rec.plant_id)).archived_at is not None
        for occ in (await tx.session.execute(stmt)).scalars():
            if archived:  # Inventory rule 7: an archived plant has no open occurrence
                await resolve_row(
                    tx,
                    occ,
                    state=TaskState.cancelled,
                    via=ResolvedVia.system,
                    by=None,
                    reason=CANCEL_ARCHIVED,
                )
                cancelled.append(OccurrenceId(occ.id))
                continue
            if await self._superseded_by_later(tx, occ):
                # another record completed the next chore: reopening would make it due twice
                await resolve_row(
                    tx, occ, state=TaskState.superseded, via=ResolvedVia.system, by=None
                )
                continue
            if await self._reading_voided(tx, occ):  # care-rules 10: it dies with its reading
                await resolve_row(
                    tx,
                    occ,
                    state=TaskState.cancelled,
                    via=ResolvedVia.system,
                    by=None,
                    reason=CANCEL_UNDONE,
                )
                cancelled.append(OccurrenceId(occ.id))
                continue
            occ.state = TaskState.open
            occ.snoozed_until = None
            pre = (occ.payload or {}).get(PRE_SNOOZE_KEY)
            if pre:  # a snooze moved the window: it comes back as it was before (care-rules 9.3)
                occ.earliest_on, occ.latest_on = (date.fromisoformat(d) for d in pre)
                forget_pre_snooze(occ)
            occ.resolved_at = occ.resolved_by = occ.resolved_via = None
            occ.response = occ.resolved_record = occ.batch_id = None
            occ.claimant_id = occ.claimed_at = occ.claim_expires_at = occ.claim_state = None
            await tx.session.flush()
            if occ.payload and OBSERVED_KEY in occ.payload:
                occ.payload = {k: v for k, v in occ.payload.items() if k != OBSERVED_KEY} or None
            await bump_care_state_revision(tx, PlantId(occ.plant_id))
            reopened.append(OccurrenceId(occ.id))
        ready_key = f"{READY_KEY_PREFIX}{rec.row.id}" if rec.kind == "reading" else None
        lost_must_do = False
        for occ in await open_rows(tx, rec.plant_id):
            if (
                occ.source_ref == rec.ref
                or occ.idempotency_key == ready_key
                or occ.predecessor_id in reopened
            ):
                await resolve_row(
                    tx,
                    occ,
                    state=TaskState.cancelled,
                    via=ResolvedVia.system,
                    by=None,
                    reason=CANCEL_UNDONE,
                )
                cancelled.append(OccurrenceId(occ.id))
                lost_must_do = lost_must_do or occ.origin is TaskOrigin.ready_reading
        if lost_must_do and rec.kind == "reading":
            # a second ready reading may have shared the cancelled watering: it keeps its own
            await reseat_must_do(tx, await lock_plant(tx, rec.plant_id), self._d.guard(), today)

    @staticmethod
    async def _superseded_by_later(tx: Tx, occ: TaskOccurrenceRow) -> bool:
        """True when the occurrence has a done successor (a chore another record already did)."""
        stmt = select(TaskOccurrenceRow.id).where(
            TaskOccurrenceRow.predecessor_id == occ.id, TaskOccurrenceRow.state == TaskState.done
        )
        return (await tx.session.execute(stmt)).first() is not None

    @staticmethod
    async def _reading_voided(tx: Tx, occ: TaskOccurrenceRow) -> bool:
        """True for a ready-reading watering whose reading is voided."""
        kind, _, rid = (occ.source_ref or "").partition(":")
        if occ.origin is not TaskOrigin.ready_reading or kind != "reading" or not rid.isdigit():
            return False
        reading = await tx.session.get(SoilReadingRow, int(rid))
        return reading is not None and reading.voided_at is not None

    # -- reads -------------------------------------------------------------------------------------

    async def entries(
        self,
        plant_id: PlantId,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int | None = None,
        include_voided: bool = False,
    ) -> tuple[CareEntry, ...]:
        stmt = select(CareEventRow).where(CareEventRow.plant_id == plant_id)
        if not include_voided:
            stmt = stmt.where(CareEventRow.voided_at.is_(None))
        if since is not None:
            stmt = stmt.where(CareEventRow.happened_at >= since)
        if until is not None:
            stmt = stmt.where(CareEventRow.happened_at < until)
        stmt = stmt.order_by(CareEventRow.happened_at.desc(), CareEventRow.id.desc())
        if limit is not None:
            stmt = stmt.limit(limit)
        async with self._d.uow.session() as session:
            await need_plant(session, plant_id)
            return tuple(care_entry_of(r) for r in (await session.execute(stmt)).scalars())

    async def readings(
        self,
        plant_id: PlantId,
        *,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int | None = None,
        include_voided: bool = False,
    ) -> tuple[Reading, ...]:
        stmt = select(SoilReadingRow).where(SoilReadingRow.plant_id == plant_id)
        if not include_voided:
            stmt = stmt.where(SoilReadingRow.voided_at.is_(None))
        if since is not None:
            stmt = stmt.where(SoilReadingRow.happened_at >= since)
        if until is not None:
            stmt = stmt.where(SoilReadingRow.happened_at < until)
        stmt = stmt.order_by(SoilReadingRow.happened_at.desc(), SoilReadingRow.id.desc())
        if limit is not None:
            stmt = stmt.limit(limit)
        async with self._d.uow.session() as session:
            await need_plant(session, plant_id)
            return tuple(reading_of(r) for r in (await session.execute(stmt)).scalars())

    async def _history(self, plant_id: PlantId) -> tuple[list[CareEventRow], list[SoilReadingRow]]:
        """Cycle-starting waterings and live readings of a plant, both oldest first (fresh lists:
        the rows are read once per read scope)."""
        waterings, readings = await scope_memo(
            self._d.uow.db, ("care.history", int(plant_id)), lambda: self._read_history(plant_id)
        )
        return list(waterings), list(readings)

    async def _read_history(
        self, plant_id: PlantId
    ) -> tuple[tuple[CareEventRow, ...], tuple[SoilReadingRow, ...]]:
        waterings = (
            select(CareEventRow)
            .where(
                CareEventRow.plant_id == plant_id,
                CareEventRow.voided_at.is_(None),
                CareEventRow.approximate.is_(False),
                CareEventRow.kind.in_(WATERING_KINDS),
                CareEventRow.origin.in_(CYCLE_ORIGINS),
            )
            .order_by(CareEventRow.happened_at, CareEventRow.id)
        )
        readings = (
            select(SoilReadingRow)
            .where(SoilReadingRow.plant_id == plant_id, SoilReadingRow.voided_at.is_(None))
            .order_by(SoilReadingRow.happened_at, SoilReadingRow.id)
        )
        async with self._d.uow.session() as session:
            await need_plant(session, plant_id)
            return (
                tuple((await session.execute(waterings)).scalars()),
                tuple((await session.execute(readings)).scalars()),
            )

    async def care_cycle(self, plant_id: PlantId) -> CareCycle:
        waterings, readings = await self._history(plant_id)
        start = waterings[-1] if waterings else None
        if start is not None:  # after it was done and after it was entered (care-rules.md 2.3)
            readings = [
                r
                for r in readings
                if r.happened_at > start.happened_at and r.recorded_at > start.recorded_at
            ]
        return CareCycle(
            started_by=None if start is None else care_entry_of(start),
            current_reading=reading_of(readings[-1]) if readings else None,
            readings=tuple(reading_of(r) for r in readings),
        )

    async def cycles(self, plant_id: PlantId, *, limit: int = 6) -> tuple[CycleHistory, ...]:
        waterings, readings = await self._history(plant_id)
        out: list[CycleHistory] = []
        for i, w in enumerate(waterings):
            nxt = waterings[i + 1] if i + 1 < len(waterings) else None
            rows = [
                r
                for r in readings
                if r.happened_at > w.happened_at
                and r.recorded_at > w.recorded_at
                and (nxt is None or r.happened_at < nxt.happened_at)
            ]
            out.append(
                CycleHistory(
                    watering=care_entry_of(w),
                    next_watering=None if nxt is None else care_entry_of(nxt),
                    readings=tuple(reading_of(r) for r in rows),
                )
            )
        return tuple(reversed(out))[:limit]

    async def last_watering(
        self, plant_id: PlantId, *, include_intake: bool = False
    ) -> CareEntry | None:
        waterings, _ = await self._history(plant_id)
        if include_intake:
            stmt = select(CareEventRow).where(
                CareEventRow.plant_id == plant_id,
                CareEventRow.voided_at.is_(None),
                CareEventRow.origin == CareOrigin.intake,
                CareEventRow.kind == CareKind.water,
            )
            async with self._d.uow.session() as session:
                waterings += list((await session.execute(stmt)).scalars())
        if not waterings:
            return None
        return care_entry_of(max(waterings, key=lambda e: (e.happened_at, e.id)))

    # -- environment events ------------------------------------------------------------------------

    async def record_environment_event(
        self,
        actor: Actor,
        plant_id: PlantId,
        kind: EnvironmentKind,
        *,
        amount_mm: float | None,
        period_start: datetime,
        period_end: datetime,
        dedupe_key: str,
    ) -> EnvironmentEvent | None:
        require_system(actor, "record_environment_event")
        async with self._d.uow.transaction() as tx:
            await lock_plant(tx, plant_id)
            stmt = select(EnvironmentEventRow.id).where(
                EnvironmentEventRow.dedupe_key == dedupe_key
            )
            if (await tx.session.execute(stmt)).first() is not None:
                tx.no_event()
                return None
            row = EnvironmentEventRow(
                plant_id=plant_id,
                kind=kind,
                amount_mm=amount_mm,
                period_start=period_start,
                period_end=period_end,
                happened_at=period_end,  # an inferred event happened when its period ended
                recorded_at=tx.now,
                dedupe_key=dedupe_key,
            )
            tx.session.add(row)
            await tx.session.flush()
            await tx.emit(
                ev.EnvironmentRecordedEvent,
                environment_event_id=EnvironmentEventId(row.id),
                plant_id=plant_id,
                kind=kind,
            )
            return environment_of(row)

    async def environment_events(
        self, plant_id: PlantId, *, since: datetime | None = None
    ) -> tuple[EnvironmentEvent, ...]:
        stmt = select(EnvironmentEventRow).where(EnvironmentEventRow.plant_id == plant_id)
        if since is not None:
            stmt = stmt.where(EnvironmentEventRow.happened_at >= since)
        stmt = stmt.order_by(EnvironmentEventRow.happened_at.desc(), EnvironmentEventRow.id.desc())
        async with self._d.uow.session() as session:
            await need_plant(session, plant_id)
            return tuple(environment_of(r) for r in (await session.execute(stmt)).scalars())

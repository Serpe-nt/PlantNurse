"""Tasks: occurrences, completion, bulk, snooze and claims (care-rules.md sections 8 to 10)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Literal

from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.clock import local_to_utc
from plantnurse.config import DEFAULTS
from plantnurse.db.models.services import OperationRow, TaskOccurrenceRow, UserRow
from plantnurse.domain import events as ev
from plantnurse.domain.actor import Actor
from plantnurse.domain.engine import CareGuard
from plantnurse.domain.enums import (
    ActorKind,
    CareKind,
    CareOrigin,
    CheckResult,
    ClaimState,
    FactState,
    FeedAdvice,
    FeedStrength,
    Language,
    ObservationKind,
    ReadingMeaning,
    ResolvedVia,
    TaskKind,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.errors import Conflict, NotFound, PermissionDenied, Refused, ValidationFailed
from plantnurse.domain.ids import (
    BatchId,
    CareEntryId,
    DiagnosisId,
    MemberId,
    OccurrenceId,
    OperationId,
    PlantId,
    SymptomId,
    new_batch_id,
)
from plantnurse.domain.services import (
    TASK_RESPONSES,
    AdviceChanged,
    AlreadyResolved,
    BulkResult,
    BulkSkip,
    Completed,
    CompletionInput,
    CompletionResult,
    NewOccurrence,
    Occurrence,
    Photos,
    ReadingInput,
    ReadingRecorded,
)
from plantnurse.services.care_tasks.constants import (
    BULK_SEEN_REVISION,
    CARE_OF_DONE_TASK,
    CLAIMABLE_KINDS,
    OBSERVED_KEY,
    OP_COMPLETE,
    OP_COMPLETE_BULK,
    OPEN_STATES,
    PRE_SNOOZE_KEY,
)
from plantnurse.services.care_tasks.deps import Deps
from plantnurse.services.care_tasks.health import add_growth, close_for_follow_up
from plantnurse.services.care_tasks.intake import fact_of
from plantnurse.services.care_tasks.ops import (
    add_care_entry,
    add_reading,
    check_when,
    drop_claim,
    forget_pre_snooze,
    insert_occurrence,
    level_of,
    occurrence_row,
    open_rows,
    resolve_row,
    set_fact,
)
from plantnurse.services.care_tasks.rows import occurrence_of
from plantnurse.services.common.permissions import (
    may_cancel_occurrence,
    may_release_claim,
    require_kinds,
    require_member,
    require_system,
)
from plantnurse.services.common.plants import bump_care_state_revision, lock_plant
from plantnurse.services.common.uow import Tx

_COMPLETION = TypeAdapter(CompletionResult)
type _SkipReason = Literal["not_watering", "already_resolved", "advice_changed", "not_found"]


@dataclass
class _Outcome:
    """What one completion wrote."""

    record: str | None = None
    entry_id: int | None = None
    closed_diagnosis: DiagnosisId | None = None
    closed_symptoms: tuple[SymptomId, ...] = ()
    reading: ReadingRecorded | None = None
    resolved: tuple[OccurrenceId, ...] = ()  # other open occurrences the care entry resolved
    stays_open: bool = False  # "Not yet" on a watering: the reading is the record, the task waits


@dataclass
class _Plan:
    """The pre-checks of one completion, made before the transaction opens."""

    today: date
    strength: FeedStrength | None = None  # a feed completion that named none


def _already(row: TaskOccurrenceRow) -> AlreadyResolved:
    assert row.resolved_at is not None and row.resolved_via is not None
    return AlreadyResolved(
        by=None if row.resolved_by is None else MemberId(row.resolved_by),
        at=row.resolved_at,
        via=row.resolved_via,
        state=row.state,
    )


def _validate(kind: TaskKind, resp: CompletionInput) -> None:
    if resp.response not in TASK_RESPONSES[kind]:
        raise ValidationFailed("response", "not_for_kind")
    if resp.response is TaskResponse.reading and resp.check_kind is None:
        raise ValidationFailed("check_kind", "required")
    if (
        resp.response is TaskResponse.reading
        and kind in CLAIMABLE_KINDS
        and resp.check_kind is not None
        and level_of(
            ReadingInput(check_kind=resp.check_kind, level=resp.level, meter_value=resp.meter_value)
        )[1]
        is ReadingMeaning.ready
    ):  # care-rules 8: a watering task takes only the "Not yet" levels
        raise ValidationFailed("level", "not_for_kind")
    if resp.response is TaskResponse.observed and resp.observation is None:
        raise ValidationFailed("observation", "required")
    if resp.response is TaskResponse.photo_sent and resp.attachment_id is None:
        raise ValidationFailed("attachment_id", "required")


class TasksService:
    def __init__(self, deps: Deps, photos: Photos) -> None:
        self._d = deps
        self._photos = photos

    # -- system writes -----------------------------------------------------------------------------

    async def create(self, actor: Actor, new: NewOccurrence) -> Occurrence:
        require_system(actor, "create_occurrence")
        if new.earliest_on > new.latest_on:
            raise ValidationFailed("earliest_on", "after_latest_on")
        async with self._d.uow.transaction() as tx:
            stmt = select(TaskOccurrenceRow).where(
                TaskOccurrenceRow.idempotency_key == new.idempotency_key
            )
            known = (await tx.session.execute(stmt)).scalar_one_or_none()
            if known is not None:  # the same key is the same occurrence
                tx.no_event()
                return occurrence_of(known)
            await lock_plant(tx, new.plant_id)
            if new.predecessor_id is not None:
                await occurrence_row(tx, new.predecessor_id)
            row = await insert_occurrence(tx, new, ActorKind.system)
            if new.kind is TaskKind.follow_up:  # a newer follow-up replaces the same issue's
                for other in await open_rows(tx, new.plant_id, {TaskKind.follow_up}):
                    if other.id != row.id and other.issue_key == new.issue_key:
                        await resolve_row(
                            tx,
                            other,
                            state=TaskState.superseded,
                            via=ResolvedVia.system,
                            by=None,
                        )
            await tx.emit(
                ev.OccurrenceCreatedEvent,
                occurrence_id=OccurrenceId(row.id),
                plant_id=new.plant_id,
                kind=new.kind,
                origin=new.origin,
                due_on=new.due_on,
                latest_on=new.latest_on,
            )
            return occurrence_of(row)

    async def redate(
        self,
        actor: Actor,
        occurrence_id: OccurrenceId,
        *,
        due_on: date,
        earliest_on: date,
        latest_on: date,
        reset_original: bool = False,
    ) -> Occurrence:
        require_system(actor, "redate_occurrence")
        if earliest_on > latest_on:
            raise ValidationFailed("earliest_on", "after_latest_on")
        async with self._d.uow.transaction() as tx:
            row = await occurrence_row(tx, occurrence_id)
            if row.state not in OPEN_STATES:
                raise Conflict("occurrence_not_open", current=occurrence_of(row))
            row.due_on, row.earliest_on, row.latest_on = due_on, earliest_on, latest_on
            row.state = TaskState.open
            row.snoozed_until = None
            forget_pre_snooze(row)
            if reset_original:
                row.original_latest_on = latest_on
            await tx.session.flush()
            await tx.emit(
                ev.OccurrenceRedatedEvent,
                occurrence_id=occurrence_id,
                plant_id=PlantId(row.plant_id),
                due_on=due_on,
                earliest_on=earliest_on,
                latest_on=latest_on,
            )
            return occurrence_of(row)

    async def supersede(
        self, actor: Actor, occurrence_id: OccurrenceId, *, by: OccurrenceId | None = None
    ) -> Occurrence:
        require_system(actor, "supersede_occurrence")
        async with self._d.uow.transaction() as tx:
            row = await occurrence_row(tx, occurrence_id)
            if row.state not in OPEN_STATES:
                raise Conflict("occurrence_not_open", current=occurrence_of(row))
            if by is not None:
                await occurrence_row(tx, by)
            await resolve_row(
                tx,
                row,
                state=TaskState.superseded,
                via=ResolvedVia.system,
                by=None,
                record=None if by is None else f"occurrence:{by}",
            )
            return await self._emit_resolved(tx, row)

    async def cancel(self, actor: Actor, occurrence_id: OccurrenceId, *, reason: str) -> Occurrence:
        require_kinds(
            actor, "cancel_occurrence", ActorKind.admin, ActorKind.helper, ActorKind.system
        )
        async with self._d.uow.transaction() as tx:
            row = await occurrence_row(tx, occurrence_id)
            if not may_cancel_occurrence(actor, follow_up=row.kind is TaskKind.follow_up):
                raise PermissionDenied("cancel_occurrence", actor.kind)
            if row.state not in OPEN_STATES:
                raise Conflict("occurrence_not_open", current=occurrence_of(row))
            await resolve_row(
                tx,
                row,
                state=TaskState.cancelled,
                via=ResolvedVia.system if actor.member_id is None else ResolvedVia.task,
                by=actor.member_id,
                cancelled_by=actor.member_id,
                reason=reason,
            )
            return await self._emit_resolved(tx, row)

    async def _emit_resolved(
        self,
        tx: Tx,
        row: TaskOccurrenceRow,
        *,
        closed_diagnosis: DiagnosisId | None = None,
        closed_symptoms: tuple[SymptomId, ...] = (),
        resolved: tuple[OccurrenceId, ...] = (),
    ) -> Occurrence:
        assert row.resolved_via is not None
        revision = await bump_care_state_revision(tx, PlantId(row.plant_id))
        await tx.emit(
            ev.OccurrenceResolvedEvent,
            occurrence_id=OccurrenceId(row.id),
            plant_id=PlantId(row.plant_id),
            kind=row.kind,
            origin=row.origin,
            state=row.state,
            via=row.resolved_via,
            by=None if row.resolved_by is None else MemberId(row.resolved_by),
            response=row.response,
            record_ref=row.resolved_record,
            closed_diagnosis_id=closed_diagnosis,
            closed_symptom_ids=closed_symptoms,
            resolved_occurrence_ids=resolved,
            care_state_revision=revision,
        )
        return occurrence_of(row)

    # -- reads -------------------------------------------------------------------------------------

    async def _select(self, *where: Any) -> tuple[Occurrence, ...]:
        stmt = select(TaskOccurrenceRow).where(*where).order_by(TaskOccurrenceRow.id)
        async with self._d.uow.session() as session:
            return tuple(occurrence_of(r) for r in (await session.execute(stmt)).scalars())

    async def get(self, occurrence_id: OccurrenceId) -> Occurrence:
        async with self._d.uow.session() as session:
            row = await session.get(TaskOccurrenceRow, occurrence_id)
        if row is None:
            raise NotFound("occurrence", occurrence_id)
        return occurrence_of(row)

    async def open_for_plant(self, plant_id: PlantId) -> tuple[Occurrence, ...]:
        return await self._select(
            TaskOccurrenceRow.plant_id == plant_id, TaskOccurrenceRow.state.in_(OPEN_STATES)
        )

    async def open_all(self) -> tuple[Occurrence, ...]:
        return await self._select(TaskOccurrenceRow.state.in_(OPEN_STATES))

    async def due_on(self, day: date, *, include_overdue: bool = True) -> tuple[Occurrence, ...]:
        out = []
        for o in await self.open_all():
            overdue_from = o.snoozed_until if o.snoozed_until is not None else o.latest_on
            if o.includes(day) or (include_overdue and overdue_from < day):
                out.append(o)
        return tuple(out)

    async def resolved_between(self, start: date, end: date) -> tuple[Occurrence, ...]:
        zone = await self._d.zone()
        return await self._select(
            TaskOccurrenceRow.resolved_at >= local_to_utc(start, time.min, zone),
            TaskOccurrenceRow.resolved_at < local_to_utc(end + timedelta(days=1), time.min, zone),
        )

    async def with_latest_between(self, start: date, end: date) -> tuple[Occurrence, ...]:
        return await self._select(
            TaskOccurrenceRow.original_latest_on >= start,
            TaskOccurrenceRow.original_latest_on <= end,
        )

    async def batch(self, batch_id: BatchId) -> tuple[Occurrence, ...]:
        return await self._select(TaskOccurrenceRow.batch_id == batch_id)

    # -- completion --------------------------------------------------------------------------------

    async def complete(
        self,
        actor: Actor,
        occurrence_id: OccurrenceId,
        seen_care_revision: int,
        response: CompletionInput,
        *,
        operation_id: OperationId,
        override_stale: bool = False,
    ) -> CompletionResult:
        require_member(actor, "complete")
        assert actor.member_id is not None
        return await self._complete(
            actor.member_id,
            actor.member_id,
            occurrence_id,
            seen_care_revision,
            response,
            operation_id,
            override_stale,
        )

    @staticmethod
    async def _language_of(session: AsyncSession, member: MemberId) -> Language:
        row = await session.get(UserRow, member)
        return row.language if row is not None else Language.en

    async def _complete(
        self,
        member: MemberId,
        recorded_by: MemberId,
        occurrence_id: OccurrenceId,
        seen_care_revision: int,
        resp: CompletionInput,
        operation_id: str,
        override_stale: bool,
    ) -> CompletionResult:
        async with self._d.uow.session() as session:
            first = await session.get(OperationRow, operation_id)
            if first is not None:
                return _COMPLETION.validate_python(first.result)
            seen = await session.get(TaskOccurrenceRow, occurrence_id)
            lang = await self._language_of(session, recorded_by)
        if seen is None:
            raise NotFound("occurrence", occurrence_id)
        if seen.state not in OPEN_STATES:
            return _already(seen)
        _validate(seen.kind, resp)
        plan = await self._plan(seen, resp)
        check = await self._d.guard().can_complete(occurrence_id, seen_care_revision, lang=lang)
        if isinstance(check, AlreadyResolved):
            return check
        if isinstance(check, AdviceChanged) and not (
            override_stale and seen.kind in CLAIMABLE_KINDS
        ):
            return check
        async with self._d.uow.transaction() as tx:
            stored = await tx.session.get(OperationRow, operation_id)
            if stored is not None:  # a concurrent call with the same operation_id finished first
                tx.no_event()
                return _COMPLETION.validate_python(stored.result)
            row = await occurrence_row(tx, occurrence_id)
            if row.state not in OPEN_STATES:  # re-checked under the write lock
                tx.no_event()
                return _already(row)
            out = await self._perform(
                tx,
                row,
                member=member,
                recorded_by=recorded_by,
                resp=resp,
                plan=plan,
                origin=CareOrigin.task,
                via=ResolvedVia.task,
                batch_id=None,
            )
            revision = await bump_care_state_revision(tx, PlantId(row.plant_id))
            if out.stays_open:
                assert out.reading is not None
                await tx.emit(
                    ev.ReadingRecordedEvent,
                    reading_id=out.reading.reading.id,
                    plant_id=PlantId(row.plant_id),
                    meaning=out.reading.reading.meaning,
                    opened_watering_id=out.reading.opened_watering_id,
                    resolved_occurrence_ids=out.reading.resolved_occurrence_ids,
                    released_claim_ids=out.reading.released_claim_ids,
                    care_state_revision=revision,
                )
                occurrence = occurrence_of(row)
            else:
                occurrence = await self._emit_resolved(
                    tx,
                    row,
                    closed_diagnosis=out.closed_diagnosis,
                    closed_symptoms=out.closed_symptoms,
                    resolved=out.resolved,
                )
            done = Completed(
                occurrence=occurrence, record_ref=out.record, care_state_revision=revision
            )
            tx.session.add(
                OperationRow(
                    operation_id=operation_id,
                    method=OP_COMPLETE,
                    result=done.model_dump(mode="json"),
                    created_at=tx.now,
                )
            )
            return done

    async def _plan(self, row: TaskOccurrenceRow, resp: CompletionInput) -> _Plan:
        """What has to be asked of other services before the transaction opens."""
        plan = _Plan(today=await self._d.today())
        if row.kind is TaskKind.feed and resp.strength is None:
            advice = await self._d.engine().guarded_advice(PlantId(row.plant_id))
            plan.strength = (
                FeedStrength.half if advice.feed is FeedAdvice.half else FeedStrength.full
            )
        if resp.response is TaskResponse.photo_sent:
            assert resp.attachment_id is not None
            attachment = await self._photos.attachment(resp.attachment_id)
            if attachment.plant_id not in (None, row.plant_id):
                raise ValidationFailed("attachment_id", "not_for_plant")
        return plan

    async def _perform(
        self,
        tx: Tx,
        row: TaskOccurrenceRow,
        *,
        member: MemberId,
        recorded_by: MemberId,
        resp: CompletionInput,
        plan: _Plan,
        origin: CareOrigin,
        via: ResolvedVia,
        batch_id: BatchId | None,
    ) -> _Outcome:
        """Write the one record the completion asks for and resolve the occurrence."""
        plant_id = PlantId(row.plant_id)
        plant = await lock_plant(tx, plant_id)
        when = check_when(tx.now, resp.happened_at)
        kind = row.kind
        out = _Outcome()

        async def entry(care_kind: CareKind, **extra: Any) -> None:
            care, resolved = await add_care_entry(
                tx,
                plant_id=plant_id,
                member_id=member,
                recorded_by=recorded_by,
                kind=care_kind,
                happened_at=when,
                origin=origin,
                occurrence_id=OccurrenceId(row.id),
                batch_id=batch_id,
                **extra,
            )
            out.record, out.entry_id = f"care:{care.id}", care.id
            out.resolved = tuple(sorted(resolved))

        if resp.response is TaskResponse.reading:
            assert resp.check_kind is not None
            reading, result = await add_reading(
                tx,
                self._d.guard(),
                plant,
                today=plan.today,
                reading=ReadingInput(
                    check_kind=resp.check_kind, level=resp.level, meter_value=resp.meter_value
                ),
                member_id=member,
                recorded_by=recorded_by,
                happened_at=when,
                occurrence_id=OccurrenceId(row.id),
            )
            out.record, out.reading = f"reading:{reading.id}", result
            if kind in CLAIMABLE_KINDS:  # "Not yet": the engine re-dates the task
                out.stays_open = True
                return out
            out.resolved = tuple(sorted(result.resolved_occurrence_ids))
        elif kind in CLAIMABLE_KINDS:
            care_kind = CareKind.water if kind is TaskKind.water else CareKind.refill
            await entry(care_kind, amount_ml=resp.amount_ml)
        elif kind is TaskKind.feed:
            await entry(CareKind.feed, strength=resp.strength or plan.strength)
        elif kind in CARE_OF_DONE_TASK:
            await entry(CARE_OF_DONE_TASK[kind])
        elif kind in (TaskKind.pest_check, TaskKind.pest_inspection):
            found = (
                CheckResult.nothing_found
                if resp.response is TaskResponse.nothing_found
                else CheckResult.found_something
            )
            await entry(CareKind.pest_check, check_result=found)
        elif resp.response is TaskResponse.observed:
            assert resp.observation is not None
            row.payload = {**(row.payload or {}), OBSERVED_KEY: resp.observation.value}
            if resp.observation is ObservationKind.new_growth:
                growth = await add_growth(
                    tx,
                    plant_id=plant_id,
                    member_id=member,
                    note=None,
                    happened_at=when,
                    occurrence_id=OccurrenceId(row.id),
                )
                out.record = f"growth:{growth.id}"
            elif resp.observation is ObservationKind.symptom_gone:
                out.closed_diagnosis, out.closed_symptoms = await close_for_follow_up(
                    tx, plant_id, row.source_ref, member
                )
        elif resp.response is TaskResponse.photo_sent:
            out.record = f"attachment:{resp.attachment_id}"
        elif kind is TaskKind.intake_question:  # "not now": asked again later
            fact = fact_of(row)
            if fact is not None:
                await set_fact(tx, plant_id, fact, FactState.skipped)
        # repot_check, not_now and done on a risk or advice: the response is the record
        await resolve_row(
            tx,
            row,
            state=TaskState.done,
            via=via,
            by=member,
            response=resp.response,
            record=out.record,
            batch_id=batch_id,
        )
        return out

    async def complete_bulk(
        self, actor: Actor, occurrence_ids: tuple[OccurrenceId, ...], *, operation_id: OperationId
    ) -> BulkResult:
        require_member(actor, "complete_bulk")
        assert actor.member_id is not None
        guard: CareGuard = self._d.guard()
        async with self._d.uow.session() as session:
            first = await session.get(OperationRow, operation_id)
            if first is not None:
                return BulkResult.model_validate(first.result)
            lang = await self._language_of(session, actor.member_id)
            skipped: list[BulkSkip] = []
            eligible: list[OccurrenceId] = []
            for oid in occurrence_ids:
                row = await session.get(TaskOccurrenceRow, oid)
                reason: _SkipReason | None = None
                if row is None:
                    reason = "not_found"
                elif row.kind not in CLAIMABLE_KINDS:
                    reason = "not_watering"
                elif row.state not in OPEN_STATES:
                    reason = "already_resolved"
                if reason is not None:
                    skipped.append(BulkSkip(occurrence_id=oid, reason=reason))
                else:
                    eligible.append(oid)
        today = await self._d.today()
        confirmed: list[OccurrenceId] = []
        for oid in eligible:  # each is re-checked by the guard at confirmation
            check = await guard.can_complete(oid, BULK_SEEN_REVISION, lang=lang)
            if isinstance(check, AlreadyResolved):
                skipped.append(BulkSkip(occurrence_id=oid, reason="already_resolved"))
            elif isinstance(check, AdviceChanged):
                skipped.append(BulkSkip(occurrence_id=oid, reason="advice_changed"))
            else:
                confirmed.append(oid)
        completed: list[Completed] = []
        entry_ids: list[CareEntryId] = []
        side_resolved: set[OccurrenceId] = set()
        async with self._d.uow.transaction() as tx:
            stored = await tx.session.get(OperationRow, operation_id)
            if stored is not None:
                tx.no_event()
                return BulkResult.model_validate(stored.result)
            batch_id = new_batch_id()
            for oid in confirmed:
                row = await occurrence_row(tx, oid)
                if row.state not in OPEN_STATES:
                    skipped.append(BulkSkip(occurrence_id=oid, reason="already_resolved"))
                    continue
                out = await self._perform(
                    tx,
                    row,
                    member=actor.member_id,
                    recorded_by=actor.member_id,
                    resp=CompletionInput(response=TaskResponse.watered),
                    plan=_Plan(today=today),
                    origin=CareOrigin.bulk,
                    via=ResolvedVia.bulk,
                    batch_id=batch_id,
                )
                assert out.entry_id is not None
                entry_ids.append(CareEntryId(out.entry_id))
                side_resolved.update(out.resolved)
                revision = await bump_care_state_revision(tx, PlantId(row.plant_id))
                completed.append(
                    Completed(
                        occurrence=occurrence_of(row),
                        record_ref=out.record,
                        care_state_revision=revision,
                    )
                )
            if not completed:
                tx.no_event()
                return BulkResult(batch_id=None, completed=(), skipped=tuple(skipped))
            result = BulkResult(
                batch_id=batch_id, completed=tuple(completed), skipped=tuple(skipped)
            )
            tx.session.add(
                OperationRow(
                    operation_id=operation_id,
                    method=OP_COMPLETE_BULK,
                    result=result.model_dump(mode="json"),
                    created_at=tx.now,
                )
            )
            await tx.emit(
                ev.BulkCompletedEvent,
                batch_id=batch_id,
                occurrence_ids=tuple(c.occurrence.id for c in completed),
                entry_ids=tuple(entry_ids),
                plant_ids=tuple(sorted({c.occurrence.plant_id for c in completed})),
                member_id=actor.member_id,
                resolved_occurrence_ids=tuple(sorted(side_resolved)),
            )
            return result

    # -- snooze and claims -------------------------------------------------------------------------

    async def snooze(self, actor: Actor, occurrence_id: OccurrenceId, until: date) -> Occurrence:
        require_member(actor, "snooze")
        current = await self.get(occurrence_id)
        if current.state not in OPEN_STATES:
            raise Conflict("occurrence_not_open", current=current)
        if until <= await self._d.today():
            raise ValidationFailed("until", "not_after_today")
        # a snooze never moves earliest_on earlier; a snoozed one's earliest_on is its snoozed_until
        if await self._d.today() < current.earliest_on:
            raise Refused("not_open_yet")
        limit = await self._d.engine().snooze_limit(occurrence_id)
        if limit is None:
            raise Refused("not_allowed")
        if until > limit:
            raise Refused("past_limit")
        async with self._d.uow.transaction() as tx:
            row = await occurrence_row(tx, occurrence_id)
            if row.state not in OPEN_STATES:
                raise Conflict("occurrence_not_open", current=occurrence_of(row))
            if PRE_SNOOZE_KEY not in (row.payload or {}):  # undo restores the first window
                row.payload = {
                    **(row.payload or {}),
                    PRE_SNOOZE_KEY: [row.earliest_on.isoformat(), row.latest_on.isoformat()],
                }
            row.state = TaskState.snoozed
            row.snoozed_until = until
            row.earliest_on = until
            row.latest_on = max(row.latest_on, until)  # original_latest_on stays
            drop_claim(row)
            await tx.session.flush()
            await tx.emit(
                ev.OccurrenceSnoozedEvent,
                occurrence_id=occurrence_id,
                plant_id=PlantId(row.plant_id),
                until=until,
            )
            return occurrence_of(row)

    async def claim(self, actor: Actor, occurrence_id: OccurrenceId) -> Occurrence:
        require_member(actor, "claim")
        assert actor.member_id is not None
        async with self._d.uow.transaction() as tx:
            row = await occurrence_row(tx, occurrence_id)
            if row.kind not in CLAIMABLE_KINDS:
                raise Refused("not_claimable")
            if row.state not in OPEN_STATES:
                raise Conflict("occurrence_not_open", current=occurrence_of(row))
            if (
                row.claim_state in (ClaimState.active, ClaimState.expired_unconfirmed)
                and row.claimant_id != actor.member_id
            ):  # an unconfirmed claim stays its claimant's until they answer (care-rules 9.5)
                raise Refused("already_claimed")
            row.claimant_id = actor.member_id
            row.claimed_at = tx.now
            row.claim_expires_at = tx.now + DEFAULTS.claim_ttl
            row.claim_state = ClaimState.active
            await tx.session.flush()
            await tx.emit(
                ev.ClaimMadeEvent,
                occurrence_id=occurrence_id,
                plant_id=PlantId(row.plant_id),
                member_id=actor.member_id,
                expires_at=row.claim_expires_at,
            )
            return occurrence_of(row)

    @staticmethod
    def _live_claimant(row: TaskOccurrenceRow) -> MemberId:
        if row.claim_state not in (ClaimState.active, ClaimState.expired_unconfirmed):
            raise Refused("no_claim")
        assert row.claimant_id is not None
        return MemberId(row.claimant_id)

    async def release_claim(self, actor: Actor, occurrence_id: OccurrenceId) -> Occurrence:
        require_member(actor, "release_claim")
        async with self._d.uow.transaction() as tx:
            row = await occurrence_row(tx, occurrence_id)
            claimant = self._live_claimant(row)
            if not may_release_claim(actor, claimant):
                raise PermissionDenied("release_claim", actor.kind)
            drop_claim(row)
            await tx.session.flush()
            await tx.emit(
                ev.ClaimReleasedEvent,
                occurrence_id=occurrence_id,
                plant_id=PlantId(row.plant_id),
                member_id=claimant,
                reason="released",
            )
            return occurrence_of(row)

    async def answer_claim(
        self,
        actor: Actor,
        occurrence_id: OccurrenceId,
        *,
        watered: bool,
        happened_at: datetime | None = None,
    ) -> CompletionResult:
        require_member(actor, "answer_claim")
        assert actor.member_id is not None
        async with self._d.uow.transaction() as tx:
            row = await occurrence_row(tx, occurrence_id)
            claimant = self._live_claimant(row)
            if not may_release_claim(actor, claimant):
                raise PermissionDenied("answer_claim", actor.kind)
            plant = await lock_plant(tx, PlantId(row.plant_id))
            if watered:
                tx.no_event()  # the completion below writes its own
                claimed_at, revision = row.claimed_at, plant.care_state_revision
            else:
                drop_claim(row)
                await tx.session.flush()
                await tx.emit(
                    ev.ClaimReleasedEvent,
                    occurrence_id=occurrence_id,
                    plant_id=PlantId(row.plant_id),
                    member_id=claimant,
                    reason="not_watered",
                )
                return Completed(
                    occurrence=occurrence_of(row),
                    record_ref=None,
                    care_state_revision=plant.care_state_revision,
                )
        assert claimed_at is not None
        return await self._complete(
            claimant,
            actor.member_id,
            occurrence_id,
            revision,
            CompletionInput(response=TaskResponse.watered, happened_at=happened_at),
            f"claim:{occurrence_id}:{claimed_at:%Y%m%dT%H%M%S%f}",
            True,
        )

    async def expire_claims(self, now: datetime) -> tuple[OccurrenceId, ...]:
        async with self._d.uow.transaction() as tx:
            stmt = (
                select(TaskOccurrenceRow)
                .where(
                    TaskOccurrenceRow.state.in_(OPEN_STATES),
                    TaskOccurrenceRow.claim_state == ClaimState.active,
                    TaskOccurrenceRow.claim_expires_at <= now,
                )
                .order_by(TaskOccurrenceRow.id)
            )
            rows = (await tx.session.execute(stmt)).scalars().all()
            if not rows:
                tx.no_event()
                return ()
            for row in rows:
                row.claim_state = ClaimState.expired_unconfirmed
            await tx.session.flush()
            await tx.emit(
                ev.ClaimExpiredEvent,
                expired=tuple(
                    ev.ExpiredClaim(
                        occurrence_id=OccurrenceId(r.id),
                        plant_id=PlantId(r.plant_id),
                        member_id=self._live_claimant(r),
                    )
                    for r in rows
                ),
            )
            return tuple(OccurrenceId(r.id) for r in rows)

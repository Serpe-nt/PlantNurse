"""Intake questions: the occurrence side of answering a lazy fact (services.md Inventory rule 9).

Inventory (T10) sets the fact rows and calls these hooks in the same transaction; Care's intake
watering uses `answer` directly. An intake question's payload is `{"fact": <LazyFact value>}`.
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import select

from plantnurse.db.models.services import TaskOccurrenceRow
from plantnurse.domain.enums import (
    FactState,
    LazyFact,
    ResolvedVia,
    TaskKind,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.errors import Conflict, NotFound, ValidationFailed
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.services.care_tasks.ops import resolve_row
from plantnurse.services.care_tasks.rows import occurrence_of
from plantnurse.services.common.hooks import IntakeAnswer
from plantnurse.services.common.uow import Tx

_RESOLVING_STATES = (FactState.answered, FactState.unknown)  # "not now" and "asked" leave it open


def fact_of(row: TaskOccurrenceRow) -> LazyFact | None:
    """The fact an intake question asks about, None when its payload does not say."""
    try:
        return LazyFact((row.payload or {})["fact"])
    except (KeyError, ValueError, TypeError):
        return None


class IntakeQuestions:
    async def matches(
        self, tx: Tx, plant_id: PlantId, facts: Collection[LazyFact], occurrence_id: OccurrenceId
    ) -> bool:
        row = await tx.session.get(TaskOccurrenceRow, occurrence_id)
        if (
            row is None
            or row.plant_id != plant_id
            or row.kind is not TaskKind.intake_question
            or row.state is not TaskState.open
        ):
            return False
        fact = fact_of(row)
        return fact is not None and fact in facts

    async def answer(self, tx: Tx, answer: IntakeAnswer) -> tuple[OccurrenceId, ...]:
        if answer.occurrence_id is not None:
            named = await tx.session.get(TaskOccurrenceRow, answer.occurrence_id)
            if named is None:
                raise NotFound("occurrence", answer.occurrence_id)
            if named.plant_id != answer.plant_id or named.kind is not TaskKind.intake_question:
                raise ValidationFailed("occurrence_id", "not_for_fact")
            if named.state is not TaskState.open:
                raise Conflict("occurrence_not_open", current=occurrence_of(named))
            if fact_of(named) not in answer.facts:
                raise ValidationFailed("occurrence_id", "not_for_fact")
        if answer.state not in _RESOLVING_STATES or not answer.facts:
            return ()
        stmt = (
            select(TaskOccurrenceRow)
            .where(
                TaskOccurrenceRow.plant_id == answer.plant_id,
                TaskOccurrenceRow.kind == TaskKind.intake_question,
                TaskOccurrenceRow.state == TaskState.open,
            )
            .order_by(TaskOccurrenceRow.id)
        )
        resolved: list[OccurrenceId] = []
        for row in (await tx.session.execute(stmt)).scalars().all():
            fact = fact_of(row)
            if fact is None or fact not in answer.facts:
                continue
            await resolve_row(
                tx,
                row,
                state=TaskState.done,
                via=ResolvedVia.task,
                by=answer.actor.member_id,
                response=TaskResponse.answered,
                record=f"fact:{fact.value}",
            )
            resolved.append(OccurrenceId(row.id))
        return tuple(resolved)

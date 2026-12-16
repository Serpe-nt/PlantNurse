"""The two tables the care package owns: standing_risks and care_protocols (domain.md section 7).

Every change and its event are written in one transaction. Nothing else touches these tables.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from plantnurse.care.deps import Deps
from plantnurse.care.wording import ESTIMATE_KINDS, risk_text
from plantnurse.db.models.care import CareProtocolRow, StandingRiskRow
from plantnurse.domain import events as ev
from plantnurse.domain.care_advisor import StandingRisk, TriggerFact
from plantnurse.domain.enums import (
    Language,
    PestType,
    ProtocolKind,
    ProtocolState,
    RiskCloseReason,
    StandingRiskKind,
)
from plantnurse.domain.ids import DiagnosisId, MemberId, OccurrenceId, PlantId, ProtocolId, RiskId
from plantnurse.events import Event

RISK_ORDER = list(StandingRiskKind)


@dataclass
class Protocol:
    id: ProtocolId
    plant_id: PlantId
    kind: ProtocolKind
    pest_type: PestType | None
    state: ProtocolState
    started_at: datetime
    ended_at: datetime | None
    data: dict[str, Any] = field(default_factory=dict)
    source_diagnosis_id: DiagnosisId | None = None


def _protocol(row: CareProtocolRow) -> Protocol:
    return Protocol(
        id=ProtocolId(row.id),
        plant_id=PlantId(row.plant_id),
        kind=row.kind,
        pest_type=row.pest_type,
        state=row.state,
        started_at=row.started_at,
        ended_at=row.ended_at,
        data=dict(row.data or {}),
        source_diagnosis_id=DiagnosisId(row.source_diagnosis_id)
        if row.source_diagnosis_id
        else None,
    )


def _risk(row: StandingRiskRow, lang: Language = Language.en) -> StandingRisk:
    explanation, fix = risk_text(lang, row.kind)
    facts = tuple(sorted((TriggerFact(**f) for f in (row.trigger or [])), key=lambda f: f.name))
    return StandingRisk(
        risk_id=RiskId(row.id),
        plant_id=PlantId(row.plant_id),
        kind=row.kind,
        key=f"risk.{row.kind.value}",
        explanation=explanation,
        fix=fix,
        trigger=facts,
        is_estimate=row.kind in ESTIMATE_KINDS or row.source_diagnosis_id is not None,
        opened_at=row.opened_at,
        fix_occurrence_id=OccurrenceId(row.fix_occurrence_id) if row.fix_occurrence_id else None,
        source_diagnosis_id=DiagnosisId(row.source_diagnosis_id)
        if row.source_diagnosis_id
        else None,
        closed_at=row.closed_at,
        close_reason=row.close_reason,
        closed_by=MemberId(row.closed_by) if row.closed_by else None,
        close_note=row.close_note,
    )


def _ordered(risks: list[StandingRisk]) -> tuple[StandingRisk, ...]:
    return tuple(sorted(risks, key=lambda r: (RISK_ORDER.index(r.kind), r.opened_at, r.risk_id)))


class Store:
    def __init__(self, deps: Deps) -> None:
        self.d = deps

    # -- risks -------------------------------------------------------------------------------
    async def risk(self, risk_id: int) -> StandingRisk | None:
        async with self.d.c.db.session() as s:
            row = await s.get(StandingRiskRow, risk_id)
            return _risk(row) if row is not None else None

    async def risks_of(
        self, plant_id: PlantId, *, open_only: bool = True, lang: Language = Language.en
    ) -> tuple[StandingRisk, ...]:
        stmt = select(StandingRiskRow).where(StandingRiskRow.plant_id == plant_id)
        if open_only:
            stmt = stmt.where(StandingRiskRow.closed_at.is_(None))
        async with self.d.c.db.session() as s:
            return _ordered([_risk(r, lang) for r in (await s.execute(stmt)).scalars()])

    async def open_risks_all(self, lang: Language = Language.en) -> tuple[StandingRisk, ...]:
        """Open risks of every plant, ordered by plant then kind order (the caller drops archived plants)."""
        stmt = select(StandingRiskRow).where(StandingRiskRow.closed_at.is_(None))
        async with self.d.c.db.session() as s:
            rows = [_risk(r, lang) for r in (await s.execute(stmt)).scalars()]
        return tuple(
            sorted(
                rows, key=lambda r: (r.plant_id, RISK_ORDER.index(r.kind), r.opened_at, r.risk_id)
            )
        )

    async def risk_history(self) -> tuple[StandingRisk, ...]:
        async with self.d.c.db.session() as s:
            rows = (await s.execute(select(StandingRiskRow).order_by(StandingRiskRow.id))).scalars()
            return tuple(_risk(r) for r in rows)

    async def open_risk(
        self,
        plant_id: PlantId,
        kind: StandingRiskKind,
        trigger: tuple[TriggerFact, ...],
        diagnosis_id: DiagnosisId | None = None,
    ) -> StandingRisk | None:
        """Insert an open risk and its event; None when one of that kind is already open."""
        try:
            async with self.d.c.db.transaction() as s:
                row = StandingRiskRow(
                    plant_id=plant_id,
                    kind=kind,
                    trigger=[f.model_dump() for f in sorted(trigger, key=lambda f: f.name)],
                    opened_at=self.d.now(),
                    source_diagnosis_id=diagnosis_id,
                )
                s.add(row)
                await s.flush()
                await self.d.emit(
                    s, ev.RiskOpenedEvent, risk_id=row.id, plant_id=plant_id, kind=kind
                )
                return _risk(row)
        except IntegrityError:
            return None

    async def set_fix(self, risk_id: int, occurrence_id: int) -> None:
        async with self.d.c.db.transaction() as s:
            await s.execute(
                update(StandingRiskRow)
                .where(StandingRiskRow.id == risk_id)
                .values(fix_occurrence_id=occurrence_id)
            )

    async def close_risk(
        self,
        risk_id: int,
        reason: RiskCloseReason,
        *,
        closed_by: MemberId | None = None,
        note: str | None = None,
    ) -> StandingRisk:
        async with self.d.c.db.transaction() as s:
            row = await s.get(StandingRiskRow, risk_id)
            assert row is not None
            if row.closed_at is None:
                row.closed_at = self.d.now()
                row.close_reason = reason
                row.closed_by = closed_by
                row.close_note = note
                await self.d.emit(
                    s,
                    ev.RiskClosedEvent,
                    risk_id=row.id,
                    plant_id=row.plant_id,
                    kind=row.kind,
                    reason=reason,
                )
            return _risk(row)

    # -- protocols ---------------------------------------------------------------------------
    async def protocol(self, protocol_id: int) -> Protocol | None:
        async with self.d.c.db.session() as s:
            row = await s.get(CareProtocolRow, protocol_id)
            return _protocol(row) if row is not None else None

    async def protocols(
        self,
        *,
        plant_id: PlantId | None = None,
        kind: ProtocolKind | None = None,
        state: ProtocolState | None = None,
    ) -> tuple[Protocol, ...]:
        stmt = select(CareProtocolRow).order_by(CareProtocolRow.id)
        if plant_id is not None:
            stmt = stmt.where(CareProtocolRow.plant_id == plant_id)
        if kind is not None:
            stmt = stmt.where(CareProtocolRow.kind == kind)
        if state is not None:
            stmt = stmt.where(CareProtocolRow.state == state)
        async with self.d.c.db.session() as s:
            return tuple(_protocol(r) for r in (await s.execute(stmt)).scalars())

    async def active(self, plant_id: PlantId, kind: ProtocolKind) -> Protocol | None:
        found = await self.protocols(plant_id=plant_id, kind=kind, state=ProtocolState.active)
        return found[0] if found else None

    async def start_protocol(
        self,
        plant_id: PlantId,
        kind: ProtocolKind,
        data: dict[str, Any],
        *,
        pest_type: PestType | None = None,
        diagnosis_id: DiagnosisId | None = None,
        started_at: datetime | None = None,
    ) -> Protocol:
        async with self.d.c.db.transaction() as s:
            row = CareProtocolRow(
                plant_id=plant_id,
                kind=kind,
                pest_type=pest_type,
                state=ProtocolState.active,
                started_at=started_at or self.d.now(),
                ended_at=None,
                data=data,
                source_diagnosis_id=diagnosis_id,
            )
            s.add(row)
            await s.flush()
            await self.d.emit(
                s,
                ev.CareProtocolStartedEvent,
                protocol_id=row.id,
                plant_id=plant_id,
                kind=kind,
                pest_type=pest_type,
            )
            return _protocol(row)

    async def save(self, protocol: Protocol) -> None:
        async with self.d.c.db.transaction() as s:
            await s.execute(
                update(CareProtocolRow)
                .where(CareProtocolRow.id == protocol.id)
                .values(data=protocol.data)
            )

    async def save_and_emit(
        self, protocol: Protocol, event_cls: type[Event], /, **fields: Any
    ) -> None:
        """Save the protocol data and write one event in the same transaction."""
        async with self.d.c.db.transaction() as s:
            await s.execute(
                update(CareProtocolRow)
                .where(CareProtocolRow.id == protocol.id)
                .values(data=protocol.data)
            )
            await self.d.emit(s, event_cls, **fields)

    async def end(self, protocol: Protocol, state: ProtocolState) -> None:
        """Complete or cancel; a protocol that is no longer active is left alone."""
        async with self.d.c.db.transaction() as s:
            row = await s.get(CareProtocolRow, protocol.id)
            if row is None or row.state is not ProtocolState.active:
                return
            row.state = state
            row.ended_at = self.d.now()
            row.data = protocol.data
            await self.d.emit(
                s,
                ev.CareProtocolEndedEvent,
                protocol_id=row.id,
                plant_id=row.plant_id,
                kind=row.kind,
                state=state,
            )
        protocol.state = state

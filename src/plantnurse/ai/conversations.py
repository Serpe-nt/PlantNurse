"""The conversation store: conversations, their messages and the suggestions of their summaries.

One conversation per member per plant and one general conversation per member (partial unique indexes;
get-or-create never duplicates). `conversations.session` holds the small state of the session machinery
as one JSON object: `live` (the snapshot of the live session), `pending` (ended sessions not summarised
yet), `attempts` (failed summaries) and `cursor` (the last suggestion already returned in a TurnFinal).
Only this module and the ai wiring touch these tables with SQL.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from pydantic import TypeAdapter
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.sqlite import insert

from plantnurse.clock import Clock
from plantnurse.db.models.ai import ChatMessageRow, ChatSuggestionRow, ConversationRow
from plantnurse.domain.ai import (
    CareEntryPayload,
    PlantFactPayload,
    StatusPayload,
    Suggestion,
    SymptomPayload,
)
from plantnurse.domain.canonical import content_hash
from plantnurse.domain.enums import ChatRole, SuggestionKind, SuggestionState
from plantnurse.domain.ids import ChatMessageId, ConversationId, MemberId, PlantId, SuggestionId
from plantnurse.events import TxSource

type Payload = PlantFactPayload | CareEntryPayload | SymptomPayload | StatusPayload

_PAYLOAD_TYPES: dict[SuggestionKind, type[Any]] = {
    SuggestionKind.plant_fact: PlantFactPayload,
    SuggestionKind.care_entry: CareEntryPayload,
    SuggestionKind.symptom: SymptomPayload,
    SuggestionKind.status: StatusPayload,
}


@dataclass(frozen=True)
class Conv:
    id: ConversationId
    member_id: MemberId
    plant_id: PlantId | None
    rolling_summary: str | None
    summary_updated_at: datetime | None
    session_id: str | None
    state: dict[str, Any]
    last_activity_at: datetime | None
    created_at: datetime

    @property
    def live(self) -> dict[str, Any] | None:
        live = self.state.get("live")
        return live if isinstance(live, dict) else None

    @property
    def pending(self) -> list[str]:
        return [str(s) for s in self.state.get("pending", [])]

    @property
    def attempts(self) -> int:
        return int(self.state.get("attempts", 0))

    @property
    def cursor(self) -> int:
        return int(self.state.get("cursor", 0))


@dataclass(frozen=True)
class Msg:
    id: ChatMessageId
    conversation_id: ConversationId
    session_id: str
    role: ChatRole
    text: str
    image_refs: list[dict[str, Any]]
    served_model: str | None
    refused: bool
    replay: bool
    created_at: datetime


@dataclass(frozen=True)
class NewMsg:
    session_id: str
    role: ChatRole
    text: str
    image_refs: list[dict[str, Any]] | None = None
    served_model: str | None = None
    refused: bool = False
    replay: bool = True
    ai_call_id: int | None = None


@dataclass(frozen=True)
class NewSuggestion:
    kind: SuggestionKind
    payload: Payload


@dataclass
class SummaryWrite:
    summary: str | None
    state: dict[str, Any]
    session_id: str | None
    suggestions: list[NewSuggestion] = field(default_factory=list)


def _conv(row: ConversationRow) -> Conv:
    state = row.session if isinstance(row.session, dict) else {}
    return Conv(
        ConversationId(row.id),
        MemberId(row.member_id),
        None if row.plant_id is None else PlantId(row.plant_id),
        row.rolling_summary,
        row.summary_updated_at,
        row.session_id,
        state,
        row.last_activity_at,
        row.created_at,
    )


def _msg(row: ChatMessageRow) -> Msg:
    refs = row.image_refs if isinstance(row.image_refs, list) else []
    return Msg(
        ChatMessageId(row.id),
        ConversationId(row.conversation_id),
        row.session_id,
        row.role,
        row.text,
        refs,
        row.served_model,
        row.refused,
        row.replay,
        row.created_at,
    )


def suggestion_of(row: ChatSuggestionRow) -> Suggestion:
    assert row.plant_id is not None  # suggestions come only from plant conversations
    payload = TypeAdapter(_PAYLOAD_TYPES[row.kind]).validate_python(row.payload)
    return Suggestion(
        suggestion_id=SuggestionId(row.id),
        member_id=MemberId(row.member_id),
        plant_id=PlantId(row.plant_id),
        kind=row.kind,
        payload=payload,
        state=row.state,
        created_at=row.created_at,
        resolved_at=row.resolved_at,
    )


def fingerprint(plant_id: PlantId, kind: SuggestionKind, payload: Payload) -> str:
    return content_hash({"plant_id": plant_id, "kind": kind, "payload": payload})


class Conversations:
    def __init__(self, db: TxSource, clock: Clock) -> None:
        self._db = db
        self._clock = clock

    # -- conversations ------------------------------------------------------------------------
    async def get_or_create(self, member_id: MemberId, plant_id: PlantId | None) -> Conv:
        """The member's conversation for that plant (or the general one); never a second one."""
        async with self._db.transaction() as session:
            await session.execute(
                insert(ConversationRow)
                .values(member_id=member_id, plant_id=plant_id, created_at=self._clock.now())
                .on_conflict_do_nothing()
            )
            row = (
                await session.execute(
                    select(ConversationRow).where(
                        ConversationRow.member_id == member_id,
                        ConversationRow.plant_id.is_(None)
                        if plant_id is None
                        else ConversationRow.plant_id == plant_id,
                    )
                )
            ).scalar_one()
            return _conv(row)

    async def get(self, conversation_id: ConversationId) -> Conv | None:
        async with self._db.session() as session:
            row = await session.get(ConversationRow, conversation_id)
            return None if row is None else _conv(row)

    async def of_member(self, member_id: MemberId) -> list[Conv]:
        async with self._db.session() as session:
            rows = (
                await session.execute(
                    select(ConversationRow)
                    .where(ConversationRow.member_id == member_id)
                    .order_by(ConversationRow.id)
                )
            ).scalars()
            return [_conv(r) for r in rows]

    async def with_session_work(self) -> list[Conv]:
        """Every conversation that has a live session or a session waiting for its summary."""
        async with self._db.session() as session:
            rows = (
                await session.execute(
                    select(ConversationRow)
                    .where(ConversationRow.session.is_not(None))
                    .order_by(ConversationRow.id)
                )
            ).scalars()
            return [c for c in map(_conv, rows) if c.live is not None or c.pending]

    async def save_state(
        self,
        conversation_id: ConversationId,
        *,
        session_id: str | None,
        state: dict[str, Any],
        last_activity_at: datetime | None,
    ) -> None:
        async with self._db.transaction() as session:
            await session.execute(
                update(ConversationRow)
                .where(ConversationRow.id == conversation_id)
                .values(session_id=session_id, session=state, last_activity_at=last_activity_at)
            )

    async def write_summary(self, conv: Conv, write: SummaryWrite) -> list[Suggestion]:
        """The new rolling summary, the new session state and the proposals, in one transaction.
        A proposal whose fingerprint exists for that member and plant, in any state, is not stored again."""
        now = self._clock.now()
        stored: list[Suggestion] = []
        async with self._db.transaction() as session:
            values: dict[str, Any] = {"session_id": write.session_id, "session": write.state}
            if write.summary is not None:
                values.update(rolling_summary=write.summary, summary_updated_at=now)
            await session.execute(
                update(ConversationRow).where(ConversationRow.id == conv.id).values(**values)
            )
            if conv.plant_id is None:
                return stored
            seen: set[str] = set()
            for item in write.suggestions:
                digest = fingerprint(conv.plant_id, item.kind, item.payload)
                known = (
                    await session.execute(
                        select(ChatSuggestionRow.id).where(
                            ChatSuggestionRow.member_id == conv.member_id,
                            ChatSuggestionRow.plant_id == conv.plant_id,
                            ChatSuggestionRow.fingerprint == digest,
                        )
                    )
                ).first()
                if known is not None or digest in seen:
                    continue
                seen.add(digest)
                row = ChatSuggestionRow(
                    conversation_id=conv.id,
                    member_id=conv.member_id,
                    plant_id=conv.plant_id,
                    kind=item.kind,
                    payload=item.payload.model_dump(mode="json"),
                    fingerprint=digest,
                    state=SuggestionState.pending,
                    created_at=now,
                )
                session.add(row)
                await session.flush()
                stored.append(suggestion_of(row))
        return stored

    async def delete_member(self, member_id: MemberId) -> int:
        """Delete the member's conversations with their messages and suggestions. Idempotent."""
        async with self._db.transaction() as session:
            ids = list(
                (
                    await session.execute(
                        select(ConversationRow.id).where(ConversationRow.member_id == member_id)
                    )
                ).scalars()
            )
            if not ids:
                return 0
            for table in (ChatSuggestionRow, ChatMessageRow):
                await session.execute(delete(table).where(table.conversation_id.in_(ids)))
            await session.execute(delete(ConversationRow).where(ConversationRow.id.in_(ids)))
            return len(ids)

    # -- messages -----------------------------------------------------------------------------
    async def add_messages(
        self, conversation_id: ConversationId, items: Iterable[NewMsg]
    ) -> list[ChatMessageId]:
        ids: list[ChatMessageId] = []
        async with self._db.transaction() as session:
            for item in items:
                row = ChatMessageRow(
                    conversation_id=conversation_id,
                    session_id=item.session_id,
                    role=item.role,
                    text=item.text,
                    image_refs=item.image_refs,
                    served_model=item.served_model,
                    refused=item.refused,
                    replay=item.replay,
                    ai_call_id=item.ai_call_id,
                    created_at=self._clock.now(),
                )
                session.add(row)
                await session.flush()
                ids.append(ChatMessageId(row.id))
        return ids

    async def messages(
        self,
        conversation_id: ConversationId,
        session_ids: Iterable[str],
        *,
        replay_only: bool = True,
    ) -> list[Msg]:
        wanted = list(session_ids)
        if not wanted:
            return []
        query = select(ChatMessageRow).where(
            ChatMessageRow.conversation_id == conversation_id,
            ChatMessageRow.session_id.in_(wanted),
        )
        if replay_only:
            query = query.where(ChatMessageRow.replay.is_(True))
        async with self._db.session() as session:
            rows = (await session.execute(query.order_by(ChatMessageRow.id))).scalars()
            return [_msg(r) for r in rows]

    async def message(self, message_id: ChatMessageId) -> tuple[Msg, MemberId] | None:
        async with self._db.session() as session:
            row = await session.get(ChatMessageRow, message_id)
            if row is None:
                return None
            owner = (
                await session.execute(
                    select(ConversationRow.member_id).where(
                        ConversationRow.id == row.conversation_id
                    )
                )
            ).scalar_one()
            return _msg(row), MemberId(owner)

    async def sent_attachment(self, session_id: str, attachment_id: int) -> bool:
        """Did that session send the attachment as a photo?"""
        async with self._db.session() as session:
            rows = (
                await session.execute(
                    select(ChatMessageRow.image_refs).where(
                        ChatMessageRow.session_id == session_id,
                        ChatMessageRow.image_refs.is_not(None),
                    )
                )
            ).scalars()
            return any(
                ref.get("attachment_id") == attachment_id
                for refs in rows
                if isinstance(refs, list)
                for ref in refs
            )

    # -- suggestions --------------------------------------------------------------------------
    async def pending(self, member_id: MemberId) -> tuple[Suggestion, ...]:
        async with self._db.session() as session:
            rows = (
                await session.execute(
                    select(ChatSuggestionRow)
                    .where(
                        ChatSuggestionRow.member_id == member_id,
                        ChatSuggestionRow.state == SuggestionState.pending,
                    )
                    .order_by(ChatSuggestionRow.created_at, ChatSuggestionRow.id)
                )
            ).scalars()
            return tuple(suggestion_of(r) for r in rows)

    async def fresh(self, conversation_id: ConversationId, after: int) -> tuple[Suggestion, ...]:
        """The pending suggestions of a conversation with an ID above `after`, oldest first."""
        async with self._db.session() as session:
            rows = (
                await session.execute(
                    select(ChatSuggestionRow)
                    .where(
                        ChatSuggestionRow.conversation_id == conversation_id,
                        ChatSuggestionRow.state == SuggestionState.pending,
                        ChatSuggestionRow.id > after,
                    )
                    .order_by(ChatSuggestionRow.id)
                )
            ).scalars()
            return tuple(suggestion_of(r) for r in rows)

    async def suggestion(self, suggestion_id: SuggestionId) -> Suggestion | None:
        async with self._db.session() as session:
            row = await session.get(ChatSuggestionRow, suggestion_id)
            return None if row is None else suggestion_of(row)

    async def resolve(self, suggestion_id: SuggestionId, accepted: bool) -> Suggestion:
        """Mark a pending suggestion; a resolved one is returned unchanged."""
        async with self._db.transaction() as session:
            await session.execute(
                update(ChatSuggestionRow)
                .where(
                    ChatSuggestionRow.id == suggestion_id,
                    ChatSuggestionRow.state == SuggestionState.pending,
                )
                .values(
                    state=SuggestionState.accepted if accepted else SuggestionState.dismissed,
                    resolved_at=self._clock.now(),
                )
            )
            row = await session.get(ChatSuggestionRow, suggestion_id)
            assert row is not None
            return suggestion_of(row)

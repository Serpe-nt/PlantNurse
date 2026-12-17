"""Response models shared by the screen endpoints and the composer that builds them
(web-api.md sections 9, 10.11-10.23 and 11).

The composer only assembles what the protocols return: which responses a task offers comes from
TASK_RESPONSES and the CareAdvisor's check wording, the snooze limit from the Engine, undo from Care.
It adds no care, guard, light or role rule."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta
from typing import Annotated, Literal, get_args

from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict

from plantnurse.clock import Clock
from plantnurse.config import DEFAULTS
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import Translations
from plantnurse.domain.care_advisor import CareAdvisor, CheckWording
from plantnurse.domain.engine import Engine, GuardedAdvice
from plantnurse.domain.enums import (
    CareKind,
    CareOrigin,
    CheckKind,
    CheckResult,
    ClaimState,
    FeedStrength,
    Language,
    ObservationKind,
    ReadingLevel,
    ReadingMeaning,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
    UrgentAlertKind,
)
from plantnurse.domain.ids import MemberId, NudgeId, OccurrenceId, PlantId, RoomId
from plantnurse.domain.nudges import Nudge, UrgentAlertContent
from plantnurse.domain.services import (
    TASK_RESPONSES,
    Care,
    CareEntry,
    Inventory,
    Occurrence,
    Plant,
    Reading,
    Room,
    Tasks,
    UndoTarget,
    Users,
)
from plantnurse.web.copy import observation_label, response_label
from plantnurse.web.deps import clock, current_actor, local_today, provide, state_of
from plantnurse.web.models import MemberRef, PlantRef

RecordKind = Literal["care", "reading", "growth"]
Hint = Literal["send_in_chat", "answer_in_chat"]
WATERING_KINDS = (TaskKind.water, TaskKind.refill)
# The responses that carry no wording of their own get it from web/copy.py (web-api.md 11.1 rule 4).
HINTS: dict[TaskKind, Hint] = {
    TaskKind.photo_request: "send_in_chat",
    TaskKind.intake_question: "answer_in_chat",
}


class ClaimView(BaseModel):
    model_config = ConfigDict(frozen=True)

    claimant: MemberRef
    state: ClaimState  # active: "<name> is on it"; expired_unconfirmed: "claimed, not confirmed"
    expires_at: datetime


class ResponseOption(BaseModel):
    model_config = ConfigDict(frozen=True)

    response: TaskResponse
    label: str
    check_kind: CheckKind | None = None  # set iff response == reading
    level: ReadingLevel | None = None  # set iff response == reading
    observation: ObservationKind | None = None  # set iff response == observed


class OccurrenceItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    occurrence_id: OccurrenceId
    plant: PlantRef
    room_id: RoomId | None
    room_name: str | None
    kind: TaskKind
    origin: TaskOrigin
    state: TaskState  # open or snoozed
    due_on: date
    earliest_on: date
    latest_on: date
    must_do: bool  # today >= latest_on
    overdue: bool  # today > latest_on
    care_state_revision: int  # the plant's, at read time; sent back as seen_care_revision
    responses: tuple[ResponseOption, ...]
    snooze_to: date | None  # tomorrow when snooze is offered, else null
    can_claim: bool
    can_release_claim: bool
    claim: ClaimView | None
    hint: Hint | None


class RecordRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: RecordKind
    id: int  # CareEntryId, ReadingId or GrowthEntryId
    recorded_at: datetime
    undo_until: datetime | None  # display only: Care.undo decides


class PlantStateOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    care_state_revision: int
    items: tuple[OccurrenceItem, ...]


class Thresholds(BaseModel):
    model_config = ConfigDict(frozen=True)

    survival: float  # survival_min, mol/m2/day, level plane
    good_growth: float


class AlertOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    nudge_id: NudgeId
    kind: UrgentAlertKind
    plant: PlantRef | None
    raised_at: datetime
    acknowledged_at: datetime | None
    acknowledged_by: MemberRef | None


class AdviceOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    advice: GuardedAdvice
    members: tuple[MemberRef, ...]  # every member named in the advice's evidence and estimates


class CareEntryOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    record: RecordRef
    kind: CareKind
    happened_at: datetime
    approximate: bool
    origin: CareOrigin
    member: MemberRef  # who acted
    recorded_by: MemberRef  # who entered it
    occurrence_id: OccurrenceId | None
    amount_ml: int | None
    strength: FeedStrength | None
    check_result: CheckResult | None


class ReadingOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    record: RecordRef
    check_kind: CheckKind
    level: ReadingLevel
    meaning: ReadingMeaning
    happened_at: datetime
    member: MemberRef
    recorded_by: MemberRef


def response_options(
    kind: TaskKind, wording: CheckWording | None, lang: Language = Language.en
) -> tuple[ResponseOption, ...]:
    """What the Mini App offers for a task kind (web-api.md 11.1 rules 1-4); wording is the plant's."""
    options: list[ResponseOption] = []
    for response in TASK_RESPONSES[kind]:
        if response is TaskResponse.photo_sent:
            continue  # photos arrive through the chat
        if response is TaskResponse.reading:
            if wording is None:
                continue  # water culture is not checked
            for answer in wording.answers:
                label = answer.not_yet_label if kind in WATERING_KINDS else answer.label
                if label is not None:  # a ready answer has no "not yet" wording
                    options.append(
                        ResponseOption(
                            response=response,
                            label=label,
                            check_kind=wording.check_kind,
                            level=answer.level,
                        )
                    )
        elif response is TaskResponse.observed:
            options += [
                ResponseOption(
                    response=response,
                    label=observation_label(lang, observation),
                    observation=observation,
                )
                for observation in ObservationKind
            ]
        else:
            options.append(ResponseOption(response=response, label=response_label(lang, response)))
    return tuple(options)


def record_of(ref: str | None) -> tuple[RecordKind, int] | None:
    """The care entry, reading or growth entry a record_ref ("care:12") names; anything else is None."""
    if ref is None:
        return None
    kind, _, number = ref.partition(":")
    for known in get_args(RecordKind):
        if kind == known and number.isdigit():
            return known, int(number)
    return None


class Composer:
    """Builds the shared pieces of one request's response. Caches what it read for this request."""

    def __init__(
        self,
        *,
        actor: Actor,
        today: date,
        now: datetime,
        inventory: Inventory,
        tasks: Tasks,
        care: Care,
        engine: Engine,
        advisor: CareAdvisor,
        users: Users,
        lang: Language = Language.en,
        translations: Callable[[], Translations] | None = None,
    ) -> None:
        self.lang = lang
        self._translations = translations
        self.actor = actor
        self.today = today
        self.now = now
        self.inventory = inventory
        self.tasks = tasks
        self.care = care
        self.engine = engine
        self.advisor = advisor
        self.users = users
        self._members: dict[MemberId, MemberRef] = {}
        self._plants: dict[PlantId, Plant] = {}
        self._rooms: dict[RoomId, Room] | None = None
        self._wording: dict[PlantId, CheckWording | None] = {}

    async def member(self, member_id: MemberId) -> MemberRef:
        if member_id not in self._members:
            found = await self.users.member(member_id)
            self._members[member_id] = MemberRef(
                member_id=found.id, display_name=found.display_name
            )
        return self._members[member_id]

    async def plant(self, plant_id: PlantId, *, fresh: bool = False) -> Plant:
        if fresh or plant_id not in self._plants:
            self._plants[plant_id] = await self.inventory.plant(plant_id)
        return self._plants[plant_id]

    async def plant_ref(self, plant_id: PlantId) -> PlantRef:
        return ref_of(await self.plant(plant_id))

    async def rooms(self) -> dict[RoomId, Room]:
        if self._rooms is None:
            self._rooms = {room.id: room for room in await self.inventory.rooms()}
        return self._rooms

    async def show(self, texts: Sequence[str]) -> tuple[str, ...]:
        """Stored English texts in the reader's language (i18n.md 5 rule 6); English never reads the cache.
        Only for text read straight from Health, DecisionStore, Inventory, Photos or the AI protocols."""
        if self.lang is Language.en or not texts:
            return tuple(texts)
        assert self._translations is not None
        return await self._translations().show(self.lang, texts)

    async def wording(self, plant_id: PlantId) -> CheckWording | None:
        if plant_id not in self._wording:
            self._wording[plant_id] = await self.advisor.check_wording(plant_id, lang=self.lang)
        return self._wording[plant_id]

    async def item(self, occurrence: Occurrence) -> OccurrenceItem:
        plant = await self.plant(occurrence.plant_id)
        kind = occurrence.kind
        wording = (
            await self.wording(plant.id) if TaskResponse.reading in TASK_RESPONSES[kind] else None
        )
        limit = await self.engine.snooze_limit(occurrence.id)
        tomorrow = self.today + timedelta(days=1)
        claim = occurrence.claim
        if claim is not None and claim.state is ClaimState.released:
            claim = None  # a released claim is history, not "<name> is on it"
        active = claim is not None and claim.state is ClaimState.active
        # a claim of someone else, active or unconfirmed, is never taken over (care-rules 9.5); the claimant
        # may renew once it ran out, and has "release" while it runs
        claimable = claim is None or (claim.member_id == self.actor.member_id and not active)
        room = (await self.rooms()).get(plant.placement.room_id) if plant.placement else None
        return OccurrenceItem(
            occurrence_id=occurrence.id,
            plant=ref_of(plant),
            room_id=room.id if room else None,
            room_name=room.name if room else None,
            kind=kind,
            origin=occurrence.origin,
            state=occurrence.state,
            due_on=occurrence.due_on,
            earliest_on=occurrence.earliest_on,
            latest_on=occurrence.latest_on,
            must_do=self.today >= occurrence.latest_on,
            overdue=self.today > occurrence.latest_on,
            care_state_revision=plant.care_state_revision,
            responses=response_options(kind, wording, self.lang),
            snooze_to=tomorrow if limit is not None and tomorrow <= limit else None,
            can_claim=kind in WATERING_KINDS and claimable,
            can_release_claim=claim is not None
            and active
            and claim.member_id == self.actor.member_id,
            claim=ClaimView(
                claimant=await self.member(claim.member_id),
                state=claim.state,
                expires_at=claim.expires_at,
            )
            if claim is not None
            else None,
            hint=HINTS.get(kind),
        )

    async def items(self, occurrences: Sequence[Occurrence]) -> tuple[OccurrenceItem, ...]:
        """Composed and ordered: must-do first, then plant name, kind, ID (web-api.md 10.11 rule 2)."""
        built = [await self.item(o) for o in occurrences]
        built.sort(
            key=lambda i: (
                not i.must_do,
                i.plant.nickname.casefold(),
                i.kind.value,
                i.occurrence_id,
            )
        )
        return tuple(built)

    async def state(self, plant_id: PlantId) -> PlantStateOut:
        """The plant's open items after a write; the plant is read again for its new revision."""
        plant = await self.plant(plant_id, fresh=True)
        return PlantStateOut(
            plant_id=plant_id,
            care_state_revision=plant.care_state_revision,
            items=await self.items(await self.tasks.open_for_plant(plant_id)),
        )

    async def record(self, kind: RecordKind, record_id: int, recorded_at: datetime) -> RecordRef:
        until = recorded_at + DEFAULTS.undo_window
        may_undo = until > self.now and await self.care.can_undo(
            self.actor, UndoTarget(kind=kind, id=record_id)
        )
        return RecordRef(
            kind=kind, id=record_id, recorded_at=recorded_at, undo_until=until if may_undo else None
        )

    async def care_entry(self, entry: CareEntry) -> CareEntryOut:
        return CareEntryOut(
            record=await self.record("care", entry.id, entry.recorded_at),
            kind=entry.kind,
            happened_at=entry.happened_at,
            approximate=entry.approximate,
            origin=entry.origin,
            member=await self.member(entry.member_id),
            recorded_by=await self.member(entry.recorded_by),
            occurrence_id=entry.occurrence_id,
            amount_ml=entry.amount_ml,
            strength=entry.strength,
            check_result=entry.check_result,
        )

    async def reading(self, reading: Reading) -> ReadingOut:
        return ReadingOut(
            record=await self.record("reading", reading.id, reading.recorded_at),
            check_kind=reading.check_kind,
            level=reading.level,
            meaning=reading.meaning,
            happened_at=reading.happened_at,
            member=await self.member(reading.member_id),
            recorded_by=await self.member(reading.recorded_by),
        )

    async def alert(self, nudge: Nudge) -> AlertOut | None:
        content = nudge.content
        if not isinstance(content, UrgentAlertContent):
            return None
        return AlertOut(
            nudge_id=nudge.id,
            kind=content.payload.kind,
            plant=await self.plant_ref(nudge.plant_id) if nudge.plant_id is not None else None,
            raised_at=content.raised_at,
            acknowledged_at=nudge.acknowledged_at,
            acknowledged_by=await self.member(nudge.acknowledged_by)
            if nudge.acknowledged_by is not None
            else None,
        )

    async def alerts(self, nudges: Sequence[Nudge]) -> tuple[AlertOut, ...]:
        """Newest first (by when it was raised, then ID)."""
        built = [(n, await self.alert(n)) for n in nudges]
        ordered = sorted(
            ((n, a) for n, a in built if a is not None),
            key=lambda pair: (pair[1].raised_at, pair[0].id),
            reverse=True,
        )
        return tuple(a for _, a in ordered)

    async def guarded(self, plant_id: PlantId) -> AdviceOut:
        """The engine's advice for the plant, worded in the reader's language."""
        return await self.advice(await self.engine.guarded_advice(plant_id, lang=self.lang))

    async def advice(self, advice: GuardedAdvice) -> AdviceOut:
        named = {
            e.member_id
            for e in (
                *advice.evidence,
                *advice.estimates,
                *(e for h in advice.holds for e in h.evidence),
            )
            if e.member_id is not None
        }
        return AdviceOut(
            advice=advice, members=tuple([await self.member(m) for m in sorted(named)])
        )


def ref_of(plant: Plant) -> PlantRef:
    return PlantRef(plant_id=plant.id, nickname=plant.nickname, status=plant.status)


async def composer(
    request: Request,
    actor: Annotated[Actor, Depends(current_actor)],
    today: Annotated[date, Depends(local_today)],
    clock_: Annotated[Clock, Depends(clock)],
    inventory: Annotated[Inventory, Depends(provide(Inventory))],
    tasks: Annotated[Tasks, Depends(provide(Tasks))],
    care: Annotated[Care, Depends(provide(Care))],
    engine: Annotated[Engine, Depends(provide(Engine))],
    advisor: Annotated[CareAdvisor, Depends(provide(CareAdvisor))],
    users: Annotated[Users, Depends(provide(Users))],
) -> Composer:
    assert actor.member_id is not None  # current_actor admits members only
    container = state_of(request).container
    return Composer(
        actor=actor,
        today=today,
        now=clock_.now(),
        inventory=inventory,
        tasks=tasks,
        care=care,
        engine=engine,
        advisor=advisor,
        users=users,
        lang=(await users.member(actor.member_id)).language,
        translations=lambda: container.get(Translations),
    )

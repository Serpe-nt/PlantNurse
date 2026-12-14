"""Nudge content: what a care message or an evening reminder holds (nudges.md section 3).

Pure functions over data the planner has already read. Rendering is the bot's.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from plantnurse.config import DEFAULTS
from plantnurse.domain.enums import PlantStatus, TaskKind, TaskOrigin
from plantnurse.domain.ids import OccurrenceId, PlantId, RoomId
from plantnurse.domain.light_weather import WeatherSummary
from plantnurse.domain.nudges import (
    AdminNoticeContent,
    CadenceQuestion,
    CareItem,
    CareMessageContent,
    ClaimQuestionContent,
    EveningReminderContent,
    NoRecipientPayload,
    NudgeContent,
    RoomGroup,
    SoilWalkLink,
    UrgentAlertContent,
)
from plantnurse.engine.nudge_planning import constants as k


@dataclass(frozen=True)
class Entry:
    """One item with what grouping needs to know about its plant and room."""

    item: CareItem
    status: PlantStatus
    outdoor: bool  # the room is outdoors; an unplaced plant is not


def occurrence_plants(content: NudgeContent) -> list[tuple[OccurrenceId, PlantId]]:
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


def page_plant_ids(
    content: NudgeContent, occurrence_ids: Iterable[OccurrenceId]
) -> tuple[PlantId, ...]:
    """The plants a sent page stands for (nudges.md NudgeStore rule 14)."""
    if isinstance(content, UrgentAlertContent):
        return content.plant_ids
    if isinstance(content, ClaimQuestionContent):
        return (content.plant_id,)
    if isinstance(content, AdminNoticeContent):
        payload = content.payload
        return (payload.plant_id,) if isinstance(payload, NoRecipientPayload) else ()
    plant_of = dict(occurrence_plants(content))
    seen: list[PlantId] = []
    for oid in occurrence_ids:
        plant = plant_of.get(oid)
        if plant is not None and plant not in seen:
            seen.append(plant)
    return tuple(seen)


def _room_order(entries: Mapping[RoomId | None, bool]) -> list[RoomId | None]:
    """Indoor rooms first, then outdoor, each by ID, the unplaced group last (rule 5)."""
    placed = [r for r in entries if r is not None]
    ordered: list[RoomId | None] = sorted(placed, key=lambda r: (entries[r], r))
    if None in entries:
        ordered.append(None)
    return ordered


def _groups(entries: Sequence[Entry]) -> tuple[RoomGroup, ...]:
    outdoor = {e.item.room_id: e.outdoor for e in entries}
    by_room: dict[RoomId | None, list[CareItem]] = {}
    for e in entries:
        by_room.setdefault(e.item.room_id, []).append(e.item)
    return tuple(
        RoomGroup(
            room_id=room,
            items=tuple(sorted(by_room[room], key=lambda i: (i.plant_id, i.occurrence_id))),
        )
        for room in _room_order(outdoor)
    )


def _soil_walks(entries: Sequence[Entry]) -> tuple[SoilWalkLink, ...]:
    outdoor = {e.item.room_id: e.outdoor for e in entries}
    links = []
    for room in _room_order(outdoor):
        mine = sorted(
            (e.item for e in entries if e.item.room_id == room),
            key=lambda i: (i.plant_id, i.occurrence_id),
        )
        links.append(
            SoilWalkLink(
                room_id=room,
                occurrence_ids=tuple(i.occurrence_id for i in mine),
                plant_ids=tuple(i.plant_id for i in mine),
            )
        )
    return tuple(links)


def care_message_content(
    day: date,
    entries: Sequence[Entry],
    *,
    weather: WeatherSummary | None,
    report: tuple[str, str] | None,
    cadence_questions: Sequence[CadenceQuestion] = (),
) -> CareMessageContent:
    """Sections as in nudges.md section 3 rules 1 to 5; `report` is (month, line) when one is due."""
    trouble = [
        e for e in entries if e.item.kind in k.TROUBLE_KINDS and e.status in k.TROUBLE_STATUSES
    ]
    rest = [e for e in entries if e not in trouble]
    photos = [e for e in rest if e.item.kind is TaskKind.photo_request]
    rest = [e for e in rest if e not in photos]
    first = [e for e in rest if e.item.origin is TaskOrigin.first_check]
    soil: tuple[SoilWalkLink, ...] = ()
    if len(first) > DEFAULTS.soil_walk_threshold:
        soil = _soil_walks(first)
        rest = [e for e in rest if e not in first]
    return CareMessageContent(
        local_date=day,
        weather=weather,
        report_month=report[0] if report else None,
        report_line=report[1] if report else None,
        trouble=_groups(trouble),
        rooms=_groups(rest),
        soil_walks=soil,
        photo_requests=tuple(
            sorted((e.item for e in photos), key=lambda i: (i.plant_id, i.occurrence_id))
        ),
        cadence_questions=tuple(cadence_questions),
    )


def evening_reminder_content(day: date, entries: Sequence[Entry]) -> EveningReminderContent:
    """Must-do items only, grouped like any room walk; no trouble section, no soil-walk links."""
    return EveningReminderContent(local_date=day, rooms=_groups(entries))

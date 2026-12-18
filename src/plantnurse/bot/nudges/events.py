"""Shared state: re-render every copy of a page when one of its occurrences changes (nudges.md section 8).

Item state lives in the database; these subscribers only redraw. Each tolerates a repeat: a redraw of an
unchanged page is a no-op, and a copy that no longer exists is skipped quietly.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

from plantnurse.bot.nudges.constants import PURGE_LOOKBACK_DAYS
from plantnurse.bot.nudges.pages import (
    RedrawFailed,
    rerender_nudge,
    rerender_occurrences,
    rerender_pages,
)
from plantnurse.bot.nudges.runtime import Nudges
from plantnurse.domain import events as ev
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.nudges import CareMessageContent, EveningReminderContent, NudgePage
from plantnurse.events import Event


def plants_in(value: Any) -> set[int]:
    """Every plant ID a message's content names (items, More links, walks, questions)."""
    if isinstance(value, dict):
        found: set[int] = set()
        for key, inner in value.items():
            if key == "plant_id" and isinstance(inner, int):
                found.add(inner)
            elif key == "plant_ids" and isinstance(inner, list):
                found.update(i for i in inner if isinstance(i, int))
            else:
                found |= plants_in(inner)
        return found
    if isinstance(value, list):
        return set().union(*(plants_in(v) for v in value))
    return set()


def subscribe(rt: Nudges) -> None:
    events = rt.container.events

    def on[E: Event](
        event_type: type[E], ids: Callable[[E], Awaitable[tuple[OccurrenceId, ...]]]
    ) -> None:
        async def handler(event: E) -> None:
            if await rerender_occurrences(rt, await ids(event)):
                raise RedrawFailed(event_type.event_type)  # the outbox tries again

        events.subscribe(event_type, f"bot.nudges.{event_type.event_type}", handler)

    async def open_of(plant_id: PlantId) -> tuple[OccurrenceId, ...]:
        return tuple(o.id for o in await rt.deps.tasks.open_for_plant(plant_id))

    async def resolved(e: ev.OccurrenceResolvedEvent) -> tuple[OccurrenceId, ...]:
        return (
            e.occurrence_id,
            *e.resolved_occurrence_ids,
        )  # and the others its care entry resolved

    async def redated(e: ev.OccurrenceRedatedEvent) -> tuple[OccurrenceId, ...]:
        return (e.occurrence_id,)

    async def snoozed(e: ev.OccurrenceSnoozedEvent) -> tuple[OccurrenceId, ...]:
        return (e.occurrence_id,)

    async def claimed(e: ev.ClaimMadeEvent) -> tuple[OccurrenceId, ...]:
        return (e.occurrence_id,)

    async def released(e: ev.ClaimReleasedEvent) -> tuple[OccurrenceId, ...]:
        return (e.occurrence_id,)

    async def expired(e: ev.ClaimExpiredEvent) -> tuple[OccurrenceId, ...]:
        return tuple(x.occurrence_id for x in e.expired)

    async def bulk(e: ev.BulkCompletedEvent) -> tuple[OccurrenceId, ...]:
        return (*e.occurrence_ids, *e.resolved_occurrence_ids)

    async def care(e: ev.CareLoggedEvent) -> tuple[OccurrenceId, ...]:
        return e.resolved_occurrence_ids

    async def reading(e: ev.ReadingRecordedEvent) -> tuple[OccurrenceId, ...]:
        return (*e.resolved_occurrence_ids, *e.released_claim_ids)

    async def voided(e: ev.VoidedEvent) -> tuple[OccurrenceId, ...]:
        return (*e.reopened_occurrence_ids, *e.cancelled_occurrence_ids)

    async def removed(e: ev.MemberRemovedEvent) -> tuple[OccurrenceId, ...]:
        return e.released_occurrence_ids

    async def archived(e: ev.PlantArchivedEvent) -> tuple[OccurrenceId, ...]:
        return e.cancelled_occurrence_ids

    async def placed(e: ev.PlacementChangedEvent) -> tuple[OccurrenceId, ...]:
        return (*e.resolved_occurrence_ids, *await open_of(e.plant_id))

    async def facts(e: ev.PlantFactsChangedEvent) -> tuple[OccurrenceId, ...]:
        return (*e.resolved_occurrence_ids, *await open_of(e.plant_id))

    async def fact_state(e: ev.FactStateChangedEvent) -> tuple[OccurrenceId, ...]:
        return (*e.resolved_occurrence_ids, *await open_of(e.plant_id))

    async def purged(e: ev.PlantPurgedEvent) -> None:
        """A purge deletes the occurrences, so pages are found through the plant in each message's content."""
        zone = ZoneInfo(await rt.zone())
        today = rt.deps.clock.now().astimezone(zone).date()
        found: list[tuple[NudgePage, frozenset[OccurrenceId]]] = []
        for days in range(PURGE_LOOKBACK_DAYS + 1):
            for nudge in await rt.deps.nudge_store.nudges_on(today - timedelta(days=days)):
                if isinstance(
                    nudge.content, CareMessageContent | EveningReminderContent
                ) and e.plant_id in plants_in(nudge.content.model_dump(mode="json")):
                    for page in await rt.deps.nudge_store.pages(nudge.id):
                        found.append((page, frozenset(page.occurrence_ids)))  # an open sheet too
        if await rerender_pages(rt, found):
            raise RedrawFailed(e.event_type)

    on(ev.OccurrenceResolvedEvent, resolved)
    on(ev.OccurrenceRedatedEvent, redated)
    on(ev.OccurrenceSnoozedEvent, snoozed)
    on(ev.ClaimMadeEvent, claimed)
    on(ev.ClaimReleasedEvent, released)
    on(ev.ClaimExpiredEvent, expired)
    on(ev.BulkCompletedEvent, bulk)
    on(ev.CareLoggedEvent, care)
    on(ev.ReadingRecordedEvent, reading)
    on(ev.VoidedEvent, voided)
    on(ev.MemberRemovedEvent, removed)
    on(ev.PlantArchivedEvent, archived)
    on(ev.PlacementChangedEvent, placed)
    on(ev.PlantFactsChangedEvent, facts)
    on(ev.FactStateChangedEvent, fact_state)

    async def acknowledged(e: ev.NudgeAcknowledgedEvent) -> None:
        if await rerender_nudge(rt, e.nudge_id):
            raise RedrawFailed(e.event_type)

    events.subscribe(ev.NudgeAcknowledgedEvent, "bot.nudges.nudge_acknowledged", acknowledged)
    events.subscribe(ev.PlantPurgedEvent, "bot.nudges.redraw_purged", purged)

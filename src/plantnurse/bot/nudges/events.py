"""Shared state: re-render every copy of a page when one of its occurrences changes (nudges.md section 8).

Item state lives in the database; these subscribers only redraw. Each tolerates a repeat: a redraw of an
unchanged page is a no-op, and a copy that no longer exists is skipped quietly.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from plantnurse.bot.nudges.pages import rerender_nudge, rerender_occurrences
from plantnurse.bot.nudges.runtime import Nudges
from plantnurse.domain import events as ev
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.events import Event


def subscribe(rt: Nudges) -> None:
    events = rt.container.events

    def on[E: Event](
        event_type: type[E], ids: Callable[[E], Awaitable[tuple[OccurrenceId, ...]]]
    ) -> None:
        async def handler(event: E) -> None:
            await rerender_occurrences(rt, await ids(event))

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
        await rerender_nudge(rt, e.nudge_id)

    events.subscribe(ev.NudgeAcknowledgedEvent, "bot.nudges.nudge_acknowledged", acknowledged)

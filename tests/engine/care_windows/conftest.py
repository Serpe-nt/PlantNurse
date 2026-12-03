"""Fixtures of the care-window tests: the engine world of tests/engine (real services, real Engine,
`engine.care_windows` registered by `engine.register`) plus helpers to run the event handlers."""

from __future__ import annotations

from datetime import date

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import TaskKind, TaskOrigin
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.services import NewOccurrence, Occurrence
from plantnurse.engine.care_windows.part import CareWindowsImpl
from plantnurse.engine.care_windows.planner import Planner
from tests.engine.conftest import Arrange, EngineWorld

__all__ = ["WindowsArrange", "occurrences_of", "planner_of"]


class WindowsArrange(Arrange):
    """The arrange hooks, with occurrences carrying the window the engine gives them (engine.md
    section 6: "an open occurrence of that kind, due that day, with the window the engine gives it")."""

    async def occurrence(
        self,
        plant_id: PlantId,
        kind: TaskKind,
        due_on: date,
        *,
        origin: TaskOrigin = TaskOrigin.decision,
    ) -> OccurrenceId:
        window = await self.w.engine.window_for(kind, origin, plant_id, due_on)
        self.w._n += 1
        occ = await self.w.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=plant_id,
                kind=kind,
                origin=origin,
                due_on=due_on,
                earliest_on=window.earliest_on,
                latest_on=window.latest_on,
                idempotency_key=f"arranged:{self.w._n}",
            ),
        )
        return occ.id


def planner_of(w: EngineWorld) -> Planner:
    """A planner on the world's container: the handlers registered by `engine.care_windows`, callable."""
    return Planner(w.container, CareWindowsImpl(w.container))


async def occurrences_of(
    w: EngineWorld, plant_id: PlantId, *kinds: TaskKind, origin: TaskOrigin | None = None
) -> list[Occurrence]:
    """The plant's open and snoozed occurrences, after the outbox has been delivered."""
    await w.drain()
    return [
        o
        for o in await w.tasks.open_for_plant(plant_id)
        if (not kinds or o.kind in kinds) and (origin is None or o.origin is origin)
    ]

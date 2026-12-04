"""Helpers of the simulations: plants spread over rooms, a member answering from fixtures."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from plantnurse.domain.enums import (
    CheckKind,
    Compass8,
    GrowingMedium,
    NudgeKind,
    ObservationKind,
    ObstructionPreset,
    PlantStatus,
    ReadingLevel,
    StatusSource,
    TaskKind,
    TaskResponse,
    WindowSizePreset,
)
from plantnurse.domain.errors import PlantNurseError
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.services import TASK_RESPONSES, CompletionInput, NewPlant
from tests.engine.nudge_planning.conftest import NudgeWorld


async def household(
    nw: NudgeWorld, plants: int, *, critical: int = 0, rooms: int = 3
) -> tuple[list[PlantId], list[RoomId]]:
    """`plants` plants without a species, spread over `rooms` rooms; the first `critical` are critical."""
    w = nw.w
    room_ids = [
        (
            await w.inventory.quick_room(
                w.admin,
                f"Room {n}",
                Compass8.s,
                window=WindowSizePreset.medium,
                obstruction=ObstructionPreset.open_sky,
            )
        ).id
        for n in range(rooms)
    ]
    out: list[PlantId] = []
    for n in range(plants):
        plant = await w.inventory.create_plant(
            w.admin, NewPlant(room_id=room_ids[n % rooms], medium=GrowingMedium.soil)
        )
        out.append(plant.id)
        if n < critical:
            await w.health.set_status(
                w.admin, plant.id, PlantStatus.critical, reason="sim", source=StatusSource.admin
            )
    return out, room_ids


async def answer_today(nw: NudgeWorld, step: int, *, chores: bool = True) -> None:
    """The member who opened the message answers every check from the fixture and waters what is
    ready: readings by plant and day, "dry" for one plant in three."""
    w = nw.w
    for occ in await w.tasks.due_on(w.today):
        plant = await w.inventory.plant(occ.plant_id)
        if occ.kind is TaskKind.check:
            level = ReadingLevel.dry if (int(occ.plant_id) + step) % 3 == 0 else ReadingLevel.moist
            for check_kind in (CheckKind.finger_depth, CheckKind.top_2cm):
                try:
                    await w.tasks.complete(
                        w.admin,
                        occ.id,
                        plant.care_state_revision,
                        CompletionInput(
                            response=TaskResponse.reading, check_kind=check_kind, level=level
                        ),
                        operation_id=f"sim:{occ.id}:{check_kind.value}",
                    )
                    break
                except PlantNurseError:
                    continue
        elif (
            occ.kind is TaskKind.water or chores
        ):  # a diligent member also does the chores; questions and photos are put off
            response = TASK_RESPONSES[occ.kind][0]
            observation = None
            if response is TaskResponse.photo_sent:
                response = TaskResponse.not_now
            if response is TaskResponse.observed:
                observation = ObservationKind.same
            try:
                await w.tasks.complete(
                    w.admin,
                    occ.id,
                    plant.care_state_revision,
                    CompletionInput(response=response, observation=observation),
                    operation_id=f"sim:{occ.id}:{response.value}",
                )
            except PlantNurseError:
                continue
    await w.drain()


async def care_days_and_counts(
    nw: NudgeWorld,
) -> tuple[dict[date, int], dict[tuple[int, date], int]]:
    """Released care messages by date, and care messages handed to each member by local date."""
    per_member: dict[tuple[int, date], int] = defaultdict(int)
    for nudge, delivery in nw.sink.handed:
        if nudge.kind is NudgeKind.care_message:
            per_member[(int(delivery.member_id), nudge.local_date)] += 1
    released = {n.local_date: 1 for n, _ in nw.sink.handed if n.kind is NudgeKind.care_message}
    return released, per_member


def days_from(start: date, n: int) -> list[date]:
    return [start + timedelta(days=i) for i in range(n)]

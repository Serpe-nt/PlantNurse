"""Shared helpers of the engine tests: a plant past calibration, readings at an age, diagnoses."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from plantnurse.domain.enums import (
    CheckKind,
    DecisionAction,
    GrowingMedium,
    IssueKey,
    PlantStatus,
    ReadingLevel,
    WateringSensitivity,
)
from plantnurse.domain.ids import PlantId, ReadingId
from plantnurse.domain.services import DiagnosisCause, DiagnosisContent
from tests.engine.conftest import EngineWorld

HOUR = timedelta(hours=1)
DAY = timedelta(days=1)
MIN = timedelta(minutes=1)
AVG = WateringSensitivity.average


async def past_calibration(
    w: EngineWorld,
    *,
    medium: GrowingMedium = GrowingMedium.soil,
    sensitivity: WateringSensitivity | None = AVG,
    status: PlantStatus = PlantStatus.healthy,
    last_hours_ago: float = 6 * 24,
    earlier: tuple[int, ...] = (30, 22, 14),
    **facts: Any,
) -> PlantId:
    """A plant with four waterings (three completed cycles), the last one that long ago."""
    pid = await w.new_plant(medium=medium, sensitivity=sensitivity, status=status, **facts)
    now = w.clock.now()
    for back in (*(n * DAY for n in earlier), timedelta(hours=last_hours_ago)):
        await w.watering(pid, happened_at=now - back, recorded_at=now - back)
    return pid


async def read_ago(
    w: EngineWorld, pid: PlantId, kind: CheckKind, level: ReadingLevel, ago: timedelta
) -> ReadingId:
    at = w.clock.now() - ago
    return await w.reading(pid, kind, level, happened_at=at, recorded_at=at)


async def allowed(w: EngineWorld, pid: PlantId) -> bool:
    return (await w.engine.guarded_advice(pid)).action is DecisionAction.water


def diagnosis(
    *, nutrient: bool, rot: bool = False, roots_sound: bool | None = None
) -> DiagnosisContent:
    causes = (
        (
            DiagnosisCause(
                issue=IssueKey.overwatering_or_root_rot, label="Root rot", evidence="Soft roots"
            ),
        )
        if rot
        else ()
    )
    return DiagnosisContent(
        summary="Pale leaves",
        causes=causes,
        actions=(),
        do_not=(),
        issue_key=IssueKey.overwatering_or_root_rot if rot else IssueKey.nutrient_deficiency,
        pest_type=None,
        risks_noticed=(),
        suggested_status=None,
        follow_up=None,
        staged_plan=None,
        nutrient_deficiency=nutrient,
        roots_sound=roots_sound,
    )

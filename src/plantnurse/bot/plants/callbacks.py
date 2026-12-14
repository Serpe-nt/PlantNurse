"""Callback data of the plants sub-package. Identifiers, enum codes and revisions only (section 5)."""

from __future__ import annotations

from typing import Annotated

from aiogram.filters.callback_data import CallbackData
from pydantic import Field

from plantnurse.domain.enums import CareKind, ReadingLevel, SymptomKind
from plantnurse.domain.ids import OccurrenceId, PlantId

Code1 = Annotated[str, Field(max_length=1)]
Code8 = Annotated[str, Field(max_length=8)]
Code12 = Annotated[str, Field(max_length=12)]
Code14 = Annotated[str, Field(max_length=14)]


class AddCb(CallbackData, prefix="pad"):
    """Add plant: act is nophoto, cancel, cand, none, unsure, room, last, more, pick, go, name, retry, open."""

    act: Code8
    ref_id: int = 0


class IqCb(CallbackData, prefix="piq"):
    """An answer to a lazy-fact question for a plant; fact is a two-letter code, code the answer's.

    stage is the screen of the question the button was drawn on: a late tap on an earlier one is stale.
    """

    plant_id: PlantId
    fact: Code8
    code: Code12
    stage: Code1 = "0"


class IqOccCb(CallbackData, prefix="pio"):
    """An answer that completes an intake-question task; rev is passed as seen_care_revision."""

    occurrence_id: OccurrenceId
    fact: Code8
    code: Code12
    rev: int
    stage: Code1 = "0"


class ReadCb(CallbackData, prefix="prd"):
    """A soil reading for a plant; rev is the care-state revision the screen showed."""

    plant_id: PlantId
    level: ReadingLevel
    rev: int


class ReadOccCb(CallbackData, prefix="pro"):
    """A reading that completes a check task."""

    occurrence_id: OccurrenceId
    level: ReadingLevel
    rev: int


class WateredCb(CallbackData, prefix="pwt"):
    """Watered, against a watering task; force records it although the advice has changed."""

    occurrence_id: OccurrenceId
    rev: int
    force: bool = False


class WateredTooCb(CallbackData, prefix="pwx"):
    """I watered it too: a direct care entry after the task was already handled."""

    plant_id: PlantId
    kind: CareKind
    rev: int


class UndoCb(CallbackData, prefix="pun"):
    kind: Code8
    target_id: int


class AnotherCb(CallbackData, prefix="pra"):
    """Take another reading."""

    plant_id: PlantId


class CheckCb(CallbackData, prefix="pck"):
    """Card action: open a fresh soil check."""

    plant_id: PlantId


class TriCb(CallbackData, prefix="ptr"):
    """Triage steps: start, plant, page, skip, go, retry, rescue_back, cancel."""

    act: Code8
    plant_id: PlantId | None = None
    photo_id: int = 0
    page: int = 0


class TriSymCb(CallbackData, prefix="pts"):
    plant_id: PlantId
    symptom: SymptomKind


class TriReadCb(CallbackData, prefix="ptd"):
    plant_id: PlantId
    level: ReadingLevel
    rev: int


class CancelFollowCb(CallbackData, prefix="pcf"):
    plant_id: PlantId
    diagnosis_id: int


class RescueCb(CallbackData, prefix="prp"):
    plant_id: PlantId


class CareCb(CallbackData, prefix="plc"):
    """Log care: act is a care kind, growth, gone, now, earlier, yesterday, found, nothing or back."""

    plant_id: PlantId
    act: Code14
    ref_id: int = 0


class PhCb(CallbackData, prefix="pph"):
    act: Code8
    attachment_id: int


class PhPageCb(CallbackData, prefix="ppg"):
    """Another page of the photo list; it also drops an open delete confirmation."""

    plant_id: PlantId
    page: int


class EdCb(CallbackData, prefix="ped"):
    plant_id: PlantId
    act: Code12
    ref_id: int = 0


class ChoreCb(CallbackData, prefix="pcr"):
    """Edit, Chores: set one changed chore of a plant back to normal (kind is a TaskKind value)."""

    plant_id: PlantId
    kind: Code14


class SoCb(CallbackData, prefix="pso"):
    """Card action: ask for a second opinion (admin)."""

    plant_id: PlantId

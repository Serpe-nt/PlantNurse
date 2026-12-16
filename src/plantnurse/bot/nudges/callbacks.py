"""Callback data of the nudges sub-package. Identifiers, enum codes and revisions only (section 5)."""

from __future__ import annotations

from typing import Annotated

from aiogram.filters.callback_data import CallbackData
from pydantic import Field

from plantnurse.domain.enums import ReadingLevel
from plantnurse.domain.ids import NudgeId, OccurrenceId, PlantId

Code8 = Annotated[str, Field(max_length=8)]


class NaItem(CallbackData, prefix="nai"):
    """An item button on a nudge page: open the action sheet of that occurrence."""

    occurrence_id: OccurrenceId


class NaMore(CallbackData, prefix="nmo"):
    """A plant's More button on a page (act open), and Back from the list it opens (act back)."""

    plant_id: PlantId
    act: Code8


class NaBack(CallbackData, prefix="nab"):
    """Back from a sheet (or a preview) to the page's list."""


class NaAct(CallbackData, prefix="nac"):
    """A response on an action sheet. rev is the care-state revision the sheet showed.

    act: wat, too, read, done, top, ok, found, claim, snooze, send, retake, notnow, same, better, worse,
    growth, gone. force records a watering although the advice changed ("I already watered it").
    """

    act: Code8
    occurrence_id: OccurrenceId
    rev: int
    force: bool = False
    level: ReadingLevel | None = None


class NaBulk(CallbackData, prefix="nbk"):
    """Mark waterings done in bulk: act is ask, go or no."""

    act: Code8


class NaUndo(CallbackData, prefix="nun"):
    """Undo a completion, a reading or a whole batch (kind care, reading or batch)."""

    kind: Code8
    target_id: int = 0
    batch: Annotated[str, Field(max_length=24)] = ""  # a batch ID is a token, not a number


class NaAck(CallbackData, prefix="nak"):
    """Acknowledge an urgent alert."""

    nudge_id: NudgeId


class NaCad(CallbackData, prefix="ncd"):
    """Answer a cadence question (care-rules.md 7.11): kind is a TaskKind value, act keep, half or stop."""

    plant_id: PlantId
    kind: Annotated[str, Field(max_length=14)]
    act: Code8


class NaCq(CallbackData, prefix="ncq"):
    """Answer a claim question: act is yes or no."""

    act: Code8
    occurrence_id: OccurrenceId

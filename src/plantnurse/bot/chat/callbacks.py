"""Callback data of the chat sub-package (namespace letter h). Identifiers, page numbers and codes only."""

from __future__ import annotations

from typing import Annotated

from aiogram.filters.callback_data import CallbackData
from pydantic import Field

from plantnurse.domain.ids import PlantId


class AskCb(CallbackData, prefix="han"):
    """Card action: make this plant the member's active plant."""

    plant_id: PlantId


class LeaveCb(CallbackData, prefix="hlv"):
    """Leave the chat about this plant (the header message's button)."""

    plant_id: PlantId


class PickCb(CallbackData, prefix="hpk"):
    """Pick the plant a waiting question is about."""

    plant_id: PlantId


class PageCb(CallbackData, prefix="hpg"):
    """Another page of the plant pick list."""

    page: int


class GeneralCb(CallbackData, prefix="hgn"):
    """Send the waiting question to the general assistant."""


class SaveCb(CallbackData, prefix="hsv"):
    """Save an answer to the notes of the plant it was about."""

    answer_id: int
    plant_id: PlantId


class SugCb(CallbackData, prefix="hsg"):
    """Confirm (c) or dismiss (d) a proposed fact update."""

    act: Annotated[str, Field(max_length=1)]
    suggestion_id: int


class PhotoCb(CallbackData, prefix="hph"):
    """What to do with a photo sent in chat: dx (diagnose) or ask; ref_id is its first message ID."""

    act: Annotated[str, Field(max_length=3)]
    ref_id: int

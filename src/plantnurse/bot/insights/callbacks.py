"""Callback data of the insights sub-package (namespace letter i). Identifiers and enum codes only."""

from __future__ import annotations

from enum import StrEnum

from aiogram.filters.callback_data import CallbackData

from plantnurse.domain.enums import PlantStatus


class WrongAct(StrEnum):
    ask = "ask"
    cancel = "cancel"


class WrongCb(CallbackData, prefix="iwr"):
    """This profile looks wrong: ask for a note, or cancel."""

    act: WrongAct
    plant_id: int


class UpgradeCb(CallbackData, prefix="iug"):
    """Apply the care advisor's upgrade suggestion; `to` is the status the button was drawn for."""

    plant_id: int
    to: PlantStatus


class VoidKind(StrEnum):
    care = "care"
    reading = "reading"


class VoidCb(CallbackData, prefix="ivd"):
    """Void one history entry; `ok` is the confirmation tap."""

    kind: VoidKind
    entry_id: int
    plant_id: int
    ok: bool


class ArtAct(StrEnum):
    approve = "approve"
    reject = "reject"
    generate = "generate"
    generate_ok = "generate_ok"
    regenerate = "regenerate"
    regenerate_ok = "regenerate_ok"
    on = "on"
    off = "off"
    skip = "skip"


class ArtCb(CallbackData, prefix="iar"):
    """Art settings: decide on a pending image, switch art, or generate (always with a confirmation)."""

    act: ArtAct
    asset_id: int = 0


class SpendChoice(StrEnum):
    off = "off"
    d5 = "d5"
    d10 = "d10"
    d20 = "d20"
    d50 = "d50"


class SpendCb(CallbackData, prefix="isp"):
    """Set the soft spend threshold through the Household service."""

    choice: SpendChoice


class RichCb(CallbackData, prefix="irm"):
    """Send the latest health report as a rich message (shown only while the rich-message flag is on)."""

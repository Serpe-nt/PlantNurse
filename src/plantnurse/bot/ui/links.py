"""Links into the Mini App and bot deep links (bot-framework.md section 9.9)."""

from __future__ import annotations

import re

from plantnurse.config import Settings
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import PlantId, RoomId

_PAYLOAD = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def app_url(settings: Settings) -> str | None:
    url = settings.miniapp_url
    return url if url and url.startswith("https://") else None


def plant_app_url(settings: Settings, plant_id: PlantId) -> str | None:
    base = app_url(settings)
    return None if base is None else f"{base}plants/{int(plant_id)}"


def room_app_url(settings: Settings, room_id: RoomId) -> str | None:
    base = app_url(settings)
    return None if base is None else f"{base}rooms/{int(room_id)}"


def start_link(settings: Settings, payload: str) -> str:
    if not _PAYLOAD.fullmatch(payload):
        raise ValidationFailed(field="payload", reason="bad_payload")
    return f"https://t.me/{settings.telegram_bot_username}?start={payload}"

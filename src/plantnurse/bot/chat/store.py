"""The chat sub-package's package state: active plant, a waiting question, a waiting photo.

The active plant lives under the framework's key (bot-framework.md section 11), which clear_chat and the
plant_purged subscriber clean. The other two are this package's own, one value per member.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from plantnurse.bot.chat.constants import PENDING_KEY, PHOTO_KEY
from plantnurse.bot.storage import ACTIVE_PLANT_PREFIX
from plantnurse.config import DEFAULTS
from plantnurse.container import Container
from plantnurse.domain.ids import MemberId, PlantId


def is_fresh(stash: dict[str, Any], now: datetime) -> bool:
    """A stored question or photo counts for one chat session's idle time."""
    try:
        return now - datetime.fromisoformat(str(stash["at"])) < DEFAULTS.ai_session_idle
    except (KeyError, ValueError):
        return False


class ChatStore:
    def __init__(self, container: Container) -> None:
        self._c = container
        self._handle = container.state_for("bot")
        self._clock = container.clock
        self._choosing: set[int] = set()  # members whose photo choice is being served right now

    async def _get(self, key: str) -> dict[str, Any] | None:
        async with self._c.db.session() as session:
            value = await self._handle.get(session, key)
        return value if isinstance(value, dict) else None

    async def _set(self, key: str, value: dict[str, Any]) -> None:
        async with self._c.db.transaction() as session:
            await self._handle.set(session, key, value)

    async def _delete(self, key: str) -> None:
        async with self._c.db.transaction() as session:
            await self._handle.delete(session, key)

    async def _fresh(self, key: str) -> dict[str, Any] | None:
        """A stored value that is still fresh; a stale one is deleted when it is found."""
        value = await self._get(key)
        if value is None:
            return None
        if not is_fresh(value, self._clock.now()):
            await self._delete(key)
            return None
        return value

    # -- the active plant ----------------------------------------------------------------------
    async def active(self, member_id: MemberId) -> PlantId | None:
        value = await self._get(f"{ACTIVE_PLANT_PREFIX}{int(member_id)}")
        return PlantId(int(value["plant_id"])) if value else None

    async def set_active(self, member_id: MemberId, plant_id: PlantId) -> None:
        await self._set(f"{ACTIVE_PLANT_PREFIX}{int(member_id)}", {"plant_id": int(plant_id)})

    async def clear_active(self, member_id: MemberId) -> None:
        await self._delete(f"{ACTIVE_PLANT_PREFIX}{int(member_id)}")

    # -- a question waiting for a plant pick ---------------------------------------------------
    async def pending(self, member_id: MemberId) -> dict[str, Any] | None:
        return await self._fresh(f"{PENDING_KEY}{int(member_id)}")

    async def set_pending(self, member_id: MemberId, value: dict[str, Any]) -> None:
        stamped = {**value, "at": self._clock.now().isoformat()}
        await self._set(f"{PENDING_KEY}{int(member_id)}", stamped)

    async def clear_pending(self, member_id: MemberId) -> None:
        await self._delete(f"{PENDING_KEY}{int(member_id)}")

    # -- a photo sent in chat ------------------------------------------------------------------
    async def photo(self, member_id: MemberId) -> dict[str, Any] | None:
        return await self._fresh(f"{PHOTO_KEY}{int(member_id)}")

    async def set_photo(self, member_id: MemberId, value: dict[str, Any]) -> None:
        await self._set(f"{PHOTO_KEY}{int(member_id)}", value)

    async def clear_photo(self, member_id: MemberId) -> None:
        await self._delete(f"{PHOTO_KEY}{int(member_id)}")

    def begin_photo_choice(self, member_id: MemberId) -> bool:
        """Claim the member's waiting photo for one tap; False while another tap holds it."""
        if int(member_id) in self._choosing:
            return False
        self._choosing.add(int(member_id))
        return True

    def end_photo_choice(self, member_id: MemberId) -> None:
        self._choosing.discard(int(member_id))

    # -- cleaning up (the member_removed and plant_purged subscribers; repeats do nothing more) --
    async def purge_member(self, member_id: MemberId) -> None:
        await self.clear_pending(member_id)
        await self.clear_photo(member_id)

    async def purge_plant(self, plant_id: PlantId) -> None:
        """Delete every waiting question or photo that names the plant."""
        wanted = int(plant_id)
        for key, value in (await self._handle.list(PENDING_KEY)).items():
            candidates = value.get("candidates") if isinstance(value, dict) else None
            if isinstance(candidates, list) and wanted in candidates:
                await self._delete(key)
        for key, value in (await self._handle.list(PHOTO_KEY)).items():
            if isinstance(value, dict) and value.get("plant_id") == wanted:
                await self._delete(key)

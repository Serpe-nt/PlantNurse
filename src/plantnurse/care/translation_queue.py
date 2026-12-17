"""Queue the English payload text of open tasks when a member starts reading another language (i18n.md 5 rule 5)."""

from __future__ import annotations

from plantnurse.care.deps import Deps
from plantnurse.domain import events as ev
from plantnurse.domain.enums import Language
from plantnurse.domain.errors import NotFound


class TranslationQueue:
    def __init__(self, deps: Deps) -> None:
        self.d = deps

    async def on_member_updated(self, event: ev.MemberUpdatedEvent) -> None:
        """A repeat is harmless: `request` skips texts that already have a row."""
        found = self.d.translations
        if found is None:
            return
        try:
            member = await self.d.users.member(event.member_id)
        except NotFound:
            return
        if member.removed_at is not None or member.language is Language.en:
            return
        texts: list[str] = []
        for plant in await self.d.inventory.plants():
            for occurrence in await self.d.tasks.open_for_plant(plant.id):
                text = (occurrence.payload or {}).get("text")
                if isinstance(text, str) and text and text not in texts:
                    texts.append(text)
        if texts:
            await found.request(member.language, texts)

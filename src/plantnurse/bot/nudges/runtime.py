"""What the nudges handlers share: the container's objects and the process-memory state.

The open sheet of a page, a bulk preview, the stale-button notice and a photo result are memory only
(bot-framework.md section 11): a restart drops them and the next render shows the list again.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from plantnurse.bot.container import BotRuntime
from plantnurse.bot.registry import BotRegistryImpl, registry_of
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.container import Container
from plantnurse.domain.actor import Actor, member_actor
from plantnurse.domain.bot_framework import BotDeps
from plantnurse.domain.enums import Language
from plantnurse.domain.ids import MemberId, OccurrenceId, PlantId
from plantnurse.domain.services import Evidence

Key = tuple[int, int]  # (chat_id, message_id)


@dataclass(frozen=True)
class Stale:
    """What a stale tap found: the task was already handled, or the advice changed."""

    kind: str  # "resolved" or "changed"
    text: str
    evidence: tuple[str, ...] = ()


@dataclass(frozen=True)
class PhotoResult:
    outcome: str  # better, same, worse, inconclusive or failed
    evidence: str
    hint: str | None


@dataclass(frozen=True)
class PhotoWait:
    occurrence_id: OccurrenceId
    message_id: int | None  # the nudge page showing the sheet; None on a Today screen
    since: datetime
    complete: bool  # the first photo completes the task; a retake only adds a photo


@dataclass
class Memory:
    sheets: dict[Key, OccurrenceId] = field(default_factory=dict)
    bulk: dict[Key, tuple[OccurrenceId, ...]] = field(default_factory=dict)
    stale: dict[tuple[int, OccurrenceId], Stale] = field(default_factory=dict)
    photos: dict[tuple[int, OccurrenceId], PhotoResult] = field(default_factory=dict)
    waits: dict[int, PhotoWait] = field(default_factory=dict)
    more: dict[Key, PlantId] = field(default_factory=dict)  # the More list a message is showing
    cadence_inflight: set[str] = field(
        default_factory=set
    )  # answer keys whose engine call is running
    notices: dict[Key, tuple[Language, str]] = field(
        default_factory=dict
    )  # the last notice on a page and the language it was drawn in, kept until the next tap there


class Nudges:
    """The sub-package's runtime, built once in register_bot; everything else is fetched at call time."""

    def __init__(self, container: Container) -> None:
        self.container = container
        self.mem = Memory()

    @property
    def deps(self) -> BotDeps:
        return self.container.get(BotRuntime).deps()

    @property
    def out(self) -> TelegramOut:
        return self.container.get(TelegramOut)

    @property
    def registry(self) -> BotRegistryImpl:
        return registry_of(self.container)

    async def viewer(self, member_id: MemberId) -> Actor:
        member = await self.deps.users.member(member_id)
        return member_actor(member.id, member.role)

    async def zone(self) -> str:
        return await self.deps.household.time_zone()

    async def language(self, actor: Actor) -> Language:
        """The language the actor's member reads: the one every copy for them is drawn in."""
        return await self.container.get(BotRuntime).language(actor)


def evidence_text(items: tuple[Evidence, ...]) -> tuple[str, ...]:
    return tuple(e.summary for e in items)


__all__: list[Any] = ["Memory", "Nudges", "PhotoResult", "PhotoWait", "Stale", "evidence_text"]

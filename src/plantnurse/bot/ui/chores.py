"""Changed chores of a plant: their words, the card line, and the read (care-rules.md 7.11)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from plantnurse.domain.bot_framework import BotDeps
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import ChoreCadence, TaskKind
from plantnurse.domain.errors import NotFound
from plantnurse.domain.ids import PlantId

CADENCE_WORD: Final[Mapping[ChoreCadence, str]] = {
    ChoreCadence.normal: "back to normal",
    ChoreCadence.half: "half as often",
    ChoreCadence.stopped: "stopped",
}
CHORE_ORDER: Final = {kind: i for i, kind in enumerate(TaskKind)}  # a stable order, the enum's


def chore_word(kind: TaskKind) -> str:
    """A chore as the bot words it in a sentence: "rotate", "clean leaves"."""
    return kind.value.replace("_", " ")


async def changed_chores(engine: Engine, plant_id: PlantId) -> dict[TaskKind, ChoreCadence]:
    """The plant's chores whose cadence is not normal, in enum order; none for a plant that is gone."""
    try:
        found = await engine.chore_cadences(plant_id)
    except NotFound:
        return {}
    return {
        k: c
        for k, c in sorted(found.items(), key=lambda kc: CHORE_ORDER[kc[0]])
        if c is not ChoreCadence.normal
    }


def chores_line(cadences: Mapping[TaskKind, ChoreCadence]) -> str | None:
    """ "Chores changed: rotate stopped, clean leaves half as often"; None when nothing changed."""
    if not cadences:
        return None
    parts = ", ".join(f"{chore_word(k)} {CADENCE_WORD[c]}" for k, c in cadences.items())
    return f"🔧 Chores changed: {parts}"


async def card_chores_line(deps: BotDeps, plant_id: PlantId) -> str | None:
    return chores_line(await changed_chores(deps.engine, plant_id))

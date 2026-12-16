"""Changed chores of a plant: their words, the card line, and the read (care-rules.md 7.11)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from plantnurse.bot.ui.copy import COPY, EN, cadence_word
from plantnurse.bot.ui.copy import chore_word as _chore_word
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import ChoreCadence, Language, TaskKind
from plantnurse.domain.errors import NotFound
from plantnurse.domain.ids import PlantId

CADENCE_WORD: Final[Mapping[ChoreCadence, str]] = {
    c: cadence_word(EN, c) for c in ChoreCadence
}  # English
CHORE_ORDER: Final = {kind: i for i, kind in enumerate(TaskKind)}  # a stable order, the enum's


def chore_word(kind: TaskKind, lang: Language = Language.en) -> str:
    """A chore as the bot words it in a sentence: "rotate", "clean leaves"."""
    return _chore_word(lang, kind)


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


def chores_line(
    cadences: Mapping[TaskKind, ChoreCadence], lang: Language = Language.en
) -> str | None:
    """ "Chores changed: rotate stopped, clean leaves half as often"; None when nothing changed."""
    if not cadences:
        return None
    parts = COPY.t(lang, "chores.joiner").join(
        COPY.t(lang, "chores.part", chore=_chore_word(lang, k), cadence=cadence_word(lang, c))
        for k, c in cadences.items()
    )
    return COPY.t(lang, "chores.line", parts=parts)

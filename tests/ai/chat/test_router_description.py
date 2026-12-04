"""The description the live router test sends must not resolve lexically (else no model call is made)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

from plantnurse.ai.router import Entry, _fuzzy, lexical, words
from plantnurse.domain.ids import PlantId
from tests.ai.live.test_chat_live import DESCRIPTION


def entry(plant_id: int, names: str, rooms: str) -> Entry:
    plant = cast(Any, SimpleNamespace(id=PlantId(plant_id)))
    return Entry(
        plant=plant, names=frozenset(names.split()), rooms=frozenset(rooms.split()), line=""
    )


ENTRIES = [
    entry(1, "basil ocimum basilicum", "kitchen"),
    entry(2, "fern", "hallway"),
]


def test_the_live_description_has_no_lexical_or_fuzzy_hit() -> None:
    assert lexical(DESCRIPTION, ENTRIES) == []
    for e in ENTRIES:
        assert _fuzzy(set(words(DESCRIPTION)), e.names) == 0.0
        assert _fuzzy(set(words(DESCRIPTION)), e.rooms) == 0.0


def test_the_nickname_sentence_still_resolves_lexically() -> None:
    assert lexical("how is basil", ENTRIES) == [PlantId(1)]

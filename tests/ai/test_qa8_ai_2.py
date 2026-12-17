"""QA8 batch 2 regressions: router words and roster, decision clamps."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast

from plantnurse.ai.router import ROSTER_LINE_CHARS, STOPWORDS, Entry, SqlRouter, lexical, words
from plantnurse.ai.schemas.decisions import clamp_decision
from plantnurse.domain.ai import DecisionOutput, ExtraTaskOut
from plantnurse.domain.enums import DecisionAction, TaskKind, Urgency
from plantnurse.domain.ids import PlantId, RoomId


async def _async(value: Any) -> Any:
    return value


def _router(plants: list[Any], rooms: list[Any]) -> Any:
    inventory = SimpleNamespace(rooms=lambda: _async(rooms), plants=lambda: _async(plants))
    ports = SimpleNamespace(inventory=inventory, species=None)
    clock = SimpleNamespace(now=lambda: datetime(2026, 1, 1, 9, 0, tzinfo=UTC))
    return SqlRouter(
        gateway=cast(Any, None),
        ports=cast(Any, ports),
        ledger=cast(Any, lambda: None),
        users=lambda: None,
        clock=cast(Any, clock),
    )


def _plant(pid: int, nickname: str, species: str | None = None, room: int | None = None) -> Any:
    placement = (
        None
        if room is None
        else SimpleNamespace(room_id=RoomId(room), spot_distance=None, spot_side=None)
    )
    return SimpleNamespace(
        id=PlantId(pid),
        nickname=nickname,
        species_name=species,
        species_key=None,
        placement=placement,
    )


async def test_a15_ukrainian_filler_in_a_nickname_does_not_route() -> None:
    rooms = [SimpleNamespace(id=RoomId(1), name="Балкон")]
    router = _router([_plant(1, "Пальма на балконі", room=1), _plant(2, "Кактус")], rooms)
    entries = await router._roster()
    assert lexical("на вулиці дощ", entries) == []
    assert lexical("полий пальма", entries) == [1]  # the real name word still routes
    assert {"на", "у", "в", "і", "й", "з", "та", "що", "як"} <= STOPWORDS


def _entry(pid: int, nickname: str, species: str) -> Entry:
    names = frozenset(w for w in words(f"{nickname} {species}") if w not in STOPWORDS)
    return Entry(SimpleNamespace(id=PlantId(pid)), names, frozenset(), nickname)  # type: ignore[arg-type]


def test_a16_a_care_word_never_matches_a_nickname_by_typo() -> None:
    entries = [_entry(1, "Walter", "Peace lily"), _entry(2, "Basil", "Ocimum basilicum")]
    assert lexical("should I water it", entries) == []
    assert lexical("walter needs it", entries) == [1]  # exact still works
    assert lexical("waltr is sad", entries) == [1]  # a real typo still matches


async def test_a17_long_names_keep_room_and_spot_in_the_roster_line() -> None:
    room = SimpleNamespace(id=RoomId(1), name="Living room")
    plant = _plant(
        1, "Grandmother Sansevieria Plant Number 3", "Dracaena trifasciata 'Hahnii' variegated", 1
    )
    plant.placement.spot_distance = SimpleNamespace(value="on_sill")
    plant.placement.spot_side = SimpleNamespace(value="left")
    line = (await _router([plant], [room])._roster())[0].line
    assert "Living room | on sill left" in line and len(line) <= ROSTER_LINE_CHARS


def _out(hint: str, note: str) -> DecisionOutput:
    return DecisionOutput(
        action=DecisionAction.water,
        due_in_days=0,
        urgency=Urgency.routine,
        amount_ml=100,
        technique_hint=hint,
        reason="Soil is dry.",
        confidence=0.9,
        review_in_days=3,
        extra_tasks=(ExtraTaskOut(kind=TaskKind.rotate, due_in_days=1, note=note),),
        status_suggestion=None,
        question=None,
    )


def test_a18_technique_hint_and_extra_note_are_clamped_and_counted() -> None:
    parsed, fields = clamp_decision()(_out("word " * 1000, "note " * 1000))
    assert isinstance(parsed, DecisionOutput)
    assert len(parsed.technique_hint or "") <= 300 and parsed.technique_hint.endswith("…")  # type: ignore[union-attr]
    assert len(parsed.extra_tasks[0].note) <= 300
    assert "technique_hint" in fields and "extra_tasks.note" in fields
    short, none = clamp_decision()(_out("Water slowly.", "turn it"))
    assert isinstance(short, DecisionOutput)
    assert none == () and short.technique_hint == "Water slowly."

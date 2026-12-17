"""QA round 8, AI batch 1: change note base, dossier interval and truncation count, batch ids, identify dupes."""

from __future__ import annotations

import asyncio
import re
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

import plantnurse.ai.chat as chat_mod
from plantnurse.ai.chat import SqlChat
from plantnurse.ai.dossier import fit, median_interval_days, render
from plantnurse.ai.errors import LayoutError
from plantnurse.ai.fence import drain_truncations
from plantnurse.ai.gateway import BatchItem, Gateway
from plantnurse.ai.identify import Identifier
from plantnurse.ai.sessions import Snapshot
from plantnurse.domain.enums import Route
from tests.ai import stubs


# -- A9 ---------------------------------------------------------------------------------------------
class _Dossier:
    def __init__(self, text: str, h: str) -> None:
        self.text, self.text_hash = text, h


class _Dossiers:
    current: _Dossier

    async def ensure(self, plant_id: int) -> _Dossier:
        return self.current


class _Inventory:
    async def plant(self, plant_id: int) -> SimpleNamespace:
        return SimpleNamespace(id=plant_id, care_state_revision=1)


async def test_change_note_diffs_against_what_the_model_was_last_told(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_guard(ports: object, clock: object, plant: object) -> SimpleNamespace:
        return SimpleNamespace(text="GUARD")

    monkeypatch.setattr(chat_mod, "build_guard", fake_guard)
    dossiers = _Dossiers()
    chat = SqlChat(
        conversations=None, summariser=None, guard_checker=None, gateway=None,  # type: ignore[arg-type]
        ports=SimpleNamespace(inventory=_Inventory()), dossiers=lambda: dossiers,  # type: ignore[arg-type,return-value]
        users=lambda: None, clock=None,  # type: ignore[arg-type]
    )  # fmt: skip
    a, b = "Pot: clay\nSize: 3", "Size: 3"
    snap = Snapshot(
        id="s", a={"version": "1", "text": "x"}, r={"version": "1", "text": "y"}, b=a, s=None,
        g="g", dossier_hash="hA", care_revision=1, known_dossier_hash="hA", known_care_revision=1,
    )  # fmt: skip
    plant = SimpleNamespace(id=7, care_state_revision=1)
    dossiers.current = _Dossier(b, "hB")  # turn 2: the pot line is gone
    note2, hb, _ = await chat._change_note(snap, plant)  # type: ignore[arg-type]
    assert note2 is not None and "no longer true:\nPot: clay" in note2
    snap.known_dossier_hash = hb  # what a successful turn stores
    dossiers.current = _Dossier(a, "hC")  # turn 3: it is back
    note3, hc, _ = await chat._change_note(snap, plant)  # type: ignore[arg-type]
    assert note3 is not None and "as they read now:\nPot: clay" in note3
    assert "no longer true" not in note3  # the old removal is not repeated
    snap.known_dossier_hash = hc
    assert Snapshot.from_json(snap.to_json()).dossier_texts == snap.dossier_texts


# -- A10 / A11 --------------------------------------------------------------------------------------
def _inputs(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "format": "dossier_v1", "nickname": "Fern", "species_key": None, "species_name": None,
        "species_confidence": None, "species_confirmed": False, "new_to_home_since": None,
        "profile": {"level": "generic", "reviewed": False, "light_class": "bright_indirect",
                    "sun_tolerance": "low", "watering_sensitivity": "finger_depth",
                    "humidity_need": "medium", "frost_tender": None, "crown_rot_prone": None},
        "room": "Kitchen", "light": None,
        "pot": {"medium": "soil", "size": "medium", "material": "plastic", "drainage": "yes",
                "saucer": None, "radiator": False, "outdoor": False},
        "status": "healthy", "open_issues": [], "health_digest": None, "interval_days": None,
        "check_kind": "finger_depth", "standing_instructions": None, "notes": [],
    }  # fmt: skip
    base.update(over)
    return base


def test_sub_day_interval_is_unknown_not_zero_days() -> None:
    t0 = datetime(2026, 3, 1, 8, tzinfo=UTC)
    assert median_interval_days([t0 + timedelta(hours=6 * i) for i in range(4)]) is None
    assert median_interval_days([t0, t0 + timedelta(days=7)]) == 7
    text = render(_inputs(interval_days=None), notes=0, digest_cap=600, standing_cap=600)
    assert "interval 0 days" not in text and "not enough watering history" in text


def test_fit_counts_only_the_truncations_of_the_stored_text() -> None:
    drain_truncations()
    text = fit(_inputs(notes=["&" * 600] * 3))  # each note escapes to 5x: oldest notes are dropped
    counted = drain_truncations()
    assert counted.get("note", 0) == len(re.findall(r"…</data>", text)) >= 1


# -- A12 --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("bad", ["abc\n", "abc\n\n", "\nabc"])
async def test_a_custom_id_with_a_newline_is_refused(gateway: Gateway, bad: str) -> None:
    route = Route.weekly_review
    with pytest.raises(LayoutError):
        await gateway.submit_batch(
            route, [BatchItem(bad, stubs.parts(route), stubs.binding(route))]
        )


# -- A13 --------------------------------------------------------------------------------------------
class _Species:
    def __init__(self, table: dict[str, str]) -> None:
        self.table = table

    async def resolve(self, name: str) -> str | None:
        return self.table.get(name.strip().lower())


def _cand(name: str, conf: float) -> SimpleNamespace:
    return SimpleNamespace(
        scientific_name=name, genus=name.split(" ")[0], common_name=None, confidence=conf,
        features_seen=(), look_alikes=(),
    )  # fmt: skip


def test_synonym_candidates_are_one_option() -> None:
    ident = object.__new__(Identifier)
    ident._species = _Species(  # type: ignore[assignment]
        {
            "sansevieria trifasciata": "dracaena trifasciata",
            "dracaena trifasciata": "dracaena trifasciata",
        }
    )
    ident._plantnet = None
    out = SimpleNamespace(
        identifiable=True,
        candidates=(_cand("Sansevieria trifasciata", 0.6), _cand("Dracaena trifasciata", 0.3)),
        health_observations=(), visible_problems=False, pot_estimate="unknown", photo_advice=None,
        view_types=(),
    )  # fmt: skip
    res = asyncio.run(ident._answer(None, (), None, out, "m", from_cache=False))  # type: ignore[arg-type]
    assert [(c.species_key, c.confidence) for c in res.candidates] == [
        ("dracaena trifasciata", 0.6)
    ]

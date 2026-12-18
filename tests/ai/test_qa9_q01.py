"""QA round 9, batch Q01 (ai): report display, species keys, and the change note of an upgraded session."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from typing import cast

from plantnurse.ai.report import render_report
from plantnurse.ai.species import SqlSpeciesKnowledge, normalise
from plantnurse.domain.ai import CacheWarning, CallSummary, LedgerQueries, RouteCacheReads
from plantnurse.domain.art import asset_kind
from plantnurse.domain.enums import Route
from plantnurse.domain.ids import AiCallId, MemberId
from plantnurse.domain.services import PlantFactsUpdate
from tests.ai.chat.conftest import HELPER, Rig, rig  # noqa: F401  (rig is a pytest fixture)
from tests.ai.conftest import db, fake, gateway, ledger, state  # noqa: F401  (fixtures the rig needs)
from tests.fakes.claude_client import ok

STRESS = "́"  # combining acute accent: no precomposed form after a Cyrillic letter


class _Queries:
    """A LedgerQueries stand-in: one cache row and its warning, one expensive call, nothing else."""

    def __init__(
        self, *, ratio: float, flagged: bool, top: list[CallSummary] | None = None
    ) -> None:
        self._ratio, self._flagged, self._top = ratio, flagged, top or []

    async def cache_reads(self, month: object) -> tuple[RouteCacheReads, ...]:
        prompt = 10_000
        return (
            RouteCacheReads(
                route=Route.chat,
                calls=25,
                prompt_tokens=prompt,
                cache_read_tokens=int(prompt * self._ratio),
                read_ratio=self._ratio,
                cache_write_5m_tokens=0,
                cache_write_1h_tokens=0,
            ),
        )

    async def cache_warnings(self, month: object) -> tuple[CacheWarning, ...]:
        return (
            CacheWarning(
                route=Route.chat,
                calls=25,
                measured_ratio=self._ratio,
                expected_min=0.6,
                flagged=self._flagged,
            ),
        )

    async def most_expensive_calls(self, period: object, limit: int) -> tuple[CallSummary, ...]:
        return tuple(self._top)

    def __getattr__(
        self, name: str
    ) -> Callable[..., Awaitable[tuple[()]]]:  # every other query: no rows
        async def empty(*args: object, **kwargs: object) -> tuple[()]:
            return ()

        return empty


def _queries(*, ratio: float, flagged: bool, top: list[CallSummary] | None = None) -> LedgerQueries:
    return cast(LedgerQueries, _Queries(ratio=ratio, flagged=flagged, top=top))


def _chat_line(text: str) -> str:
    return next(line for line in text.splitlines() if line.startswith("chat: calls"))


async def test_flagged_ratio_never_displays_at_or_above_its_minimum() -> None:
    text = await render_report(
        _queries(ratio=0.5996, flagged=True), date(2026, 12, 1), date(2026, 12, 31), "UTC"
    )
    line = _chat_line(text)
    assert "ratio 0.599 " in line and "expected >= 0.60  FLAGGED" in line, line


async def test_an_unflagged_ratio_keeps_the_plain_rounding() -> None:
    text = await render_report(
        _queries(ratio=0.6667, flagged=False), date(2026, 12, 1), date(2026, 12, 31), "UTC"
    )
    assert "ratio 0.667 " in _chat_line(text)


async def test_top_calls_are_shown_in_the_household_zone() -> None:
    call = CallSummary(
        ai_call_id=AiCallId(7),
        route=Route.chat,
        served_model="model",
        started_at=datetime(2026, 11, 30, 23, 30, tzinfo=UTC),
        plant_id=None,
        input_tokens=1,
        output_tokens=1,
        cost_micros=5,
    )
    text = await render_report(
        _queries(ratio=0.9, flagged=False, top=[call]),
        date(2026, 12, 1),
        date(2026, 12, 31),
        "Europe/Kyiv",
    )
    assert "#7 2026-12-01T01:30:00+02:00 " in text, text


def test_a_stress_mark_stays_inside_its_cyrillic_word() -> None:
    assert normalise("Ма" + STRESS + "ла") == normalise("Мала") == "мала"
    assert normalise("Ма" + STRESS + "ла Тестова") == "мала тестова"
    assert normalise("Сансев'є" + STRESS + "рія") == "сансевєрія"


def test_a_mark_after_a_latin_letter_or_a_space_is_dropped_too() -> None:
    assert normalise("Ficu" + STRESS + "s lyrata") == "ficus lyrata"
    assert normalise("Ficus " + STRESS + "lyrata") == "ficus lyrata"


def test_a_genus_synonym_cannot_push_a_species_key_past_64_characters() -> None:
    ks = SqlSpeciesKnowledge(db=None, gateway=None, clock=None)  # type: ignore[arg-type]
    ks._synonyms = {"zebrina": "tradescantia"}
    name = "zebrina " + "a" * 56
    assert len(normalise(name)) == 64
    key = asyncio.run(ks.resolve(name))
    assert key is not None and 1 <= len(key) <= 64, key
    asset_kind(f"species:{key}")  # the art grammar accepts it


async def test_a_1_0_0_session_moved_on_before_the_upgrade_restates_the_dossier(
    rig: Rig,  # noqa: F811
) -> None:
    """A snapshot without `dossier_texts` whose known hash is not the start hash: what the model was last told
    is gone, so the note restates the whole dossier instead of diffing it against the session-start text."""
    plant = await rig.plant("Fern", species_key="ficus lyrata")
    for text in ("First answer.", "Second answer.", "Third answer.", "Fourth answer."):
        rig.fake.script("chat", ok(text))
    await rig.final(HELPER, plant, "first question")
    await rig.services.inventory.update_facts(
        rig.admin, plant, PlantFactsUpdate(pot_diameter_cm=20.0)
    )
    await rig.final(HELPER, plant, "second question")
    conv = (await rig.conversations.of_member(MemberId(2)))[-1]
    state_ = dict(conv.state)
    live = dict(state_["live"])
    live.pop("dossier_texts", None)  # as 1.0.0 stored it
    state_["live"] = live
    await rig.conversations.save_state(
        conv.id, session_id=live["id"], state=state_, last_activity_at=conv.last_activity_at
    )
    await rig.services.inventory.update_facts(
        rig.admin, plant, PlantFactsUpdate(pot_diameter_cm=None)
    )
    await rig.final(HELPER, plant, "third question")
    note = rig.requests("chat")[2]["messages"][-1]["content"]
    assert "The dossier in full, as it reads now" in note, note
    assert "20 cm" not in note, note
    assert "Dossier lines no longer true:" not in note
    # the restated base is stored: the next change is a plain diff again
    await rig.services.inventory.update_facts(
        rig.admin, plant, PlantFactsUpdate(pot_diameter_cm=25.0)
    )
    await rig.final(HELPER, plant, "fourth question")
    later = rig.requests("chat")[3]["messages"][-1]["content"]
    assert "The dossier in full" not in later and "25 cm" in later, later

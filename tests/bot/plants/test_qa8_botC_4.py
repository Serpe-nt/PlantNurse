"""QA round 8, bot plant flows, batch 4: a dated stale-done line, the guarded feed strength on the card,
a card that fails to send, the rescue line once the plan cannot come."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from aiogram.methods import SendMessage

from plantnurse.bot.plants import readings
from plantnurse.bot.plants.copy import COPY
from plantnurse.bot.plants.readings import _stale_marker, stale_text
from plantnurse.bot.plants.triage import action_line
from plantnurse.domain.care_advisor import RecoveryEpisode
from plantnurse.domain.enums import (
    DecisionAction,
    DiagnosisAction,
    FeedAdvice,
    Language,
    RescueState,
    ResolvedVia,
    TaskKind,
    TaskState,
)
from plantnurse.domain.ids import MemberId, PlantId, ProtocolId
from plantnurse.domain.services import AlreadyResolved
from tests.bot.plants.conftest import ADMIN, Harness, flow_state
from tests.bot.plants.test_triage import cards, open_rescue_plan, open_triage
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import diagnose_output
from tests.fakes.telegram import bad_request

ZONE = "Europe/Kyiv"


def _advice(feed: FeedAdvice) -> Any:
    return SimpleNamespace(action=DecisionAction.water, feed=feed)


def _episode(plant_id: PlantId, rescue: RescueState) -> RecoveryEpisode:
    at = datetime(2026, 12, 1, tzinfo=UTC)
    return RecoveryEpisode(
        episode_id=ProtocolId(1),
        plant_id=plant_id,
        started_at=at,
        started_on=at.date(),
        hold_in_place_until=at.date(),
        rescue=rescue,
        rescue_plan_log_id=None,
        stall_clock_from=at,
        stall_due_on=at.date(),
        second_opinion_requested_at=None,
    )


def _deps(now: datetime) -> Any:
    async def time_zone() -> str:
        return ZONE

    return SimpleNamespace(
        household=SimpleNamespace(time_zone=time_zone), clock=SimpleNamespace(now=lambda: now)
    )


async def _marker(monkeypatch: pytest.MonkeyPatch, done: datetime, now: datetime) -> dict[str, Any]:
    async def name(deps: Any, member: Any, lang: Language) -> str:
        return "Anna"

    monkeypatch.setattr(readings, "member_name", name)
    result = AlreadyResolved.model_construct(
        by=MemberId(1), at=done, via=ResolvedVia.task, state=TaskState.done
    )
    occurrence = SimpleNamespace(kind=TaskKind.check, plant_id=PlantId(1), id=1)
    return await _stale_marker(_deps(now), result, occurrence, Language.en)  # type: ignore[arg-type]


async def test_a_week_old_stale_done_line_says_the_day(monkeypatch: pytest.MonkeyPatch) -> None:
    done = datetime(2026, 12, 10, 7, 12, tzinfo=UTC)
    now = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)
    text = stale_text(Language.en, await _marker(monkeypatch, done, now))
    assert text == "Anna already did this on Thu 10 Dec at 09:12."
    uk = stale_text(Language.uk, await _marker(monkeypatch, done, now))
    assert "10" in uk and "09:12" in uk


async def test_a_same_day_stale_done_line_keeps_the_time_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    done = datetime(2026, 12, 17, 7, 12, tzinfo=UTC)
    now = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)
    text = stale_text(Language.en, await _marker(monkeypatch, done, now))
    assert text == "Anna already did this at 09:12."


def test_the_half_strength_guard_is_shown_on_the_feed_line() -> None:
    half = _advice(FeedAdvice.half)
    for lang in (Language.en, Language.uk):
        assert action_line(DiagnosisAction.feed, "Feed the plant", half, lang) == COPY.t(
            lang, "line.half_feed"
        )
    full = _advice(FeedAdvice.full)
    assert action_line(DiagnosisAction.feed, "Feed the plant", full) == "Feed the plant"


async def test_a_card_that_fails_to_send_leaves_try_again_not_a_stuck_screen(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    h.ai.arrange.script("diagnose", ok(diagnose_output()))
    await open_triage(h, "monstera")
    await h.tap_and_pump(ADMIN, "Next")
    await h.tap_and_pump(ADMIN, "Wet")
    h.session.script_error(SendMessage, bad_request("boom"), chat_id=ADMIN)  # the card's send
    await h.tap_and_pump(ADMIN, "Diagnose now")
    assert await flow_state(h) is None
    assert not cards(h)
    assert COPY.t(Language.en, "tri.card_failed") in h.screen(ADMIN).text
    assert "diagnosis is above" not in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Try again")
    assert len(cards(h)) == 1


async def test_the_rescue_line_stops_promising_a_plan_that_cannot_come(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["fern"])

    async def episode(plant_id: PlantId, *, lang: Language = Language.en) -> Any:
        return _episode(plant_id, RescueState.unavailable)

    h.world.advisor.recovery_episode = episode  # type: ignore[method-assign]
    text = (await open_rescue_plan(h)).text
    assert "being prepared" not in text
    assert COPY.t(Language.en, "tri.rescue_unavailable", name="Fern") == text
    assert plant


async def test_a_requested_rescue_still_says_it_is_being_prepared(plants_harness: Harness) -> None:
    h = plants_harness

    async def episode(plant_id: PlantId, *, lang: Language = Language.en) -> Any:
        return _episode(plant_id, RescueState.requested)

    h.world.advisor.recovery_episode = episode  # type: ignore[method-assign]
    assert "being prepared" in (await open_rescue_plan(h)).text

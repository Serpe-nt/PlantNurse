"""QA round 9, batch Q06: a note cut from blanks, a card or answer part Telegram refuses, a cut-off answer."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from plantnurse.bot.chat import turn as turn_mod
from plantnurse.bot.chat.constants import NOTE_LIMIT
from plantnurse.bot.chat.copy import COPY
from plantnurse.bot.chat.htmlsplit import split_html
from plantnurse.bot.chat.suggestions import cut_note, send_suggestions
from plantnurse.bot.ui.out import SendResult, SendState
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import Suggestion, SymptomPayload
from plantnurse.domain.enums import ActorKind, Language, Route, SuggestionState, SymptomKind
from plantnurse.domain.ids import MemberId, PlantId, SuggestionId
from tests.bot.chat.conftest import ADMIN, ChatKit
from tests.bot.chat.test_streaming import start_chat
from tests.fakes.claude_client import max_tokens

ACTOR = Actor(ActorKind.admin, MemberId(1))


def card(sid: int) -> Suggestion:
    return Suggestion(
        suggestion_id=SuggestionId(sid),
        member_id=MemberId(1),
        plant_id=PlantId(3),
        kind="symptom",
        payload=SymptomPayload(symptom=SymptomKind.yellowing, note=None),
        state=SuggestionState.pending,
        created_at=datetime(2026, 12, 17, 12, 0, tzinfo=UTC),
        resolved_at=None,
    )


def test_cut_note_of_blanks_does_not_crash() -> None:
    for blanks in (" " * 2100, "\n " * 1500, " " * 5 + "x" * 2100):
        cut = cut_note(blanks)
        assert len(cut) <= NOTE_LIMIT and cut.endswith("…")


def test_cut_note_still_cuts_at_a_word() -> None:
    assert cut_note("word " * 1000).endswith("word…")
    assert cut_note("x" * 3000) == "x" * (NOTE_LIMIT - 1) + "…"


class FlakyOut:
    """Fails the sends listed in `failing`, by call number, the way an exhausted retry does."""

    def __init__(self, failing: set[int]) -> None:
        self.failing = failing
        self.texts: list[str] = []

    async def send(self, chat_id: int, view: Any, **_kw: Any) -> SendResult:
        index = len(self.texts)
        self.texts.append(view.text)
        if index in self.failing:
            return SendResult(state=SendState.failed, error="network")
        return SendResult(state=SendState.sent, message_id=100 + index)


async def test_a_card_telegram_refused_is_handed_back() -> None:
    out = FlakyOut({0})
    missed = await send_suggestions(
        None,  # type: ignore[arg-type]
        out,  # type: ignore[arg-type]
        1,
        ACTOR,
        [card(7), card(8)],
        Language.en,
    )
    assert [int(s.suggestion_id) for s in missed] == [7]
    assert len(out.texts) == 2  # the second card was still tried


class Map:
    async def record(self, *_args: Any) -> None:
        return None


async def deliver(out: FlakyOut, suggestions: tuple[Suggestion, ...] = ()) -> None:
    answer = " ".join(["Water"] * 1500)  # several Telegram messages long
    assert len(split_html(answer)) >= 2
    await turn_mod._deliver(
        SimpleNamespace(message_map=Map()),  # type: ignore[arg-type]
        out,  # type: ignore[arg-type]
        42,
        ACTOR,
        turn_mod.TurnTarget(PlantId(3)),
        answer,
        SimpleNamespace(message_id=7, suggestions=suggestions),  # type: ignore[arg-type]
        Language.en,
    )


async def test_a_failed_first_part_stops_the_answer_and_says_so() -> None:
    out = FlakyOut({0})
    await deliver(out)
    assert out.texts[-1] == COPY.t(Language.en, "line.cant_answer")
    assert len(out.texts) == 2  # the first part, then the notice: no tail without its head


async def test_a_failed_card_is_sent_again_after_the_answer() -> None:
    parts = len(split_html(" ".join(["Water"] * 1500)))
    out = FlakyOut({parts})  # the first card's first try
    await deliver(out, (card(7),))
    assert len(out.texts) == parts + 2
    assert out.texts[-1] == out.texts[-2]  # the same card, tried a second time


async def test_a_cut_off_answer_is_not_called_an_outage(kit: ChatKit) -> None:
    await start_chat(kit)
    kit.h.ai.arrange.script(Route.chat, max_tokens("The spot looks like"))

    await kit.say(ADMIN, "what is this spot?")

    message = kit.bot_messages(ADMIN)[-1]
    assert message.text == "I can't answer that one right now. Please try again."

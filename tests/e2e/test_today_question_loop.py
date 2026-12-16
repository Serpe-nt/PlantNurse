"""QA round 4: setup questions opened from the Today screen end, and a late tap says it was answered.

Alex opens the questions on Today one after another and answers every stage with its first real option.
The bot must never show a question again once it was answered, and must never show "Something went wrong".
The old buttons of a finished question, and the last tap delivered a second time, answer "already answered".
(Fixed in 3023989; kept as a regression.)
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from plantnurse.bot.plants.lazy import ALREADY_LINE
from plantnurse.bot.ui.constants import ERROR_LINE
from tests.e2e.care_nudges.helpers_1 import run_day
from tests.e2e.harness import Harness, Member, start_harness

NAV = {"🏠 Home", "📅 Today", "🌱 Add plant", "← Back", "📱 Open app"}
LATER = {
    "I don't know",
    "Not now",
    "Skip",
    "Finish later",
    "Cancel",
    "Type a height",
    "📏 Type the size",
}
BAD = (ERROR_LINE, "That item no longer exists", "out of date")
QUESTIONS = 4  # a few of the questions on Today are enough


def is_question(text: str) -> bool:
    """A setup-question screen ("❓ <b>Name</b> · Its spot"), not a closed action sheet."""
    return any(
        line.startswith("❓ <b>") and not line.endswith("· Answer a question")
        for line in text.splitlines()
    )


def no_error(m: Member) -> None:
    for message in m.received():
        assert not any(word in message.text for word in BAD), message.text


async def answer_stages(m: Member) -> list[tuple[int, str]]:
    """Answer the open question screen stage by stage; the (message, data) of each tap."""
    taps: list[tuple[int, str]] = []
    asked: set[str] = set()
    for _ in range(12):
        screen = m.screen()
        if not is_question(screen.text):
            return taps
        stage = "\n".join(line for line in screen.text.splitlines() if line)
        assert stage not in asked, f"the same question again: {stage!r}"
        asked.add(stage)
        options = [
            b
            for b in m.buttons(screen)
            if b.callback_data and b.text not in NAV and b.text not in LATER
        ]
        if not options:
            await m.send_text("18 x 16" if "pot's size" in screen.text else "60")
        else:
            assert options[0].callback_data is not None
            taps.append((screen.message_id, options[0].callback_data))
            await m.tap(screen, options[0].text)
        no_error(m)
    raise AssertionError("the question never ended")


@pytest.mark.parametrize("pause", [None, timedelta(minutes=3)], ids=["quick", "slow"])
async def test_questions_opened_from_today_end_and_late_taps_say_answered(
    tmp_path: Path, pause: timedelta | None
) -> None:
    async with start_harness(tmp_path) as h:
        await run_day(h, h.local(1).date())
        m = h.alex
        await m.send_text("/today")
        finished: list[list[tuple[int, str]]] = []
        for _ in range(QUESTIONS):
            button = next((b for b in m.buttons(m.screen()) if b.text.startswith("❓ ")), None)
            if button is None:
                await m.send_text("/today")
                button = next((b for b in m.buttons(m.screen()) if b.text.startswith("❓ ")), None)
                if button is None:
                    break
            await m.tap(m.screen(), button.text)
            taps = await answer_stages(m)
            assert taps, "the question showed no stage"
            finished.append(taps)
            if pause is not None:
                await h.advance_by(pause)
        assert finished, "Today listed no setup question"
        no_error(m)
        await late_taps(h, m, finished[0])


async def late_taps(h: Harness, m: Member, taps: list[tuple[int, str]]) -> None:
    """The buttons of a finished question, and its last tap again, change nothing and say so."""
    for _, data in taps:
        await m.tap_data(m.screen(), data)  # that message may be retired: the live one stands in
        assert not is_question(m.screen().text), m.screen().text
        no_error(m)
        assert ALREADY_LINE in m.screen().text
    await m.repeat()
    assert ALREADY_LINE in m.screen().text
    assert not is_question(m.screen().text), m.screen().text
    no_error(m)

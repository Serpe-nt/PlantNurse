"""QA7 lang_summaries_timing-1 and lang_summaries_inputs-1: every folded session carries its own date,
never the conversation's last activity."""

from __future__ import annotations

import re
from datetime import timedelta

from tests.ai.chat.conftest import HELPER, IDLE, Rig
from tests.fakes.claude_client import ok, unavailable
from tests.fakes.factories_edges import summarise_output

DATE = re.compile(r"SESSION DATE: (\d{4}-\d{2}-\d{2})")


async def parked_then_second_day(rig: Rig) -> str:
    """S1 on day 1 fails to summarise and is parked; S2 starts a day later. Returns S1's date."""
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("One."), repeat=True)
    await rig.final(HELPER, plant, "I watered it yesterday")
    day_one = rig.clock.now().date().isoformat()
    rig.clock.advance(timedelta(hours=24) + IDLE)
    rig.fake.script("summarise", unavailable())  # S1's summary fails in the turn path: it is parked
    await rig.final(HELPER, plant, "Second day question")
    return day_one


def summarise_text(rig: Rig) -> str:
    return str(rig.requests("summarise")[-1]["messages"][0]["content"][-1]["text"])


async def test_a_parked_session_folded_with_a_later_one_keeps_its_own_date(rig: Rig) -> None:
    day_one = await parked_then_second_day(rig)
    day_two = rig.clock.now().date().isoformat()
    assert day_one != day_two
    rig.fake.script("summarise", ok(summarise_output(summary="Both.")))
    await rig.idle()  # S2 goes stale: S1 and S2 are folded together
    text = summarise_text(rig)
    assert DATE.findall(text) == [day_one, day_two]
    assert text.index("I watered it yesterday") < text.index(f"SESSION DATE: {day_two}")
    assert text.index(f"SESSION DATE: {day_two}") < text.index("Second day question")


async def test_a_parked_session_retried_beside_a_live_one_keeps_its_own_date(rig: Rig) -> None:
    day_one = await parked_then_second_day(rig)
    rig.fake.script("summarise", ok(summarise_output(summary="Day one.")))
    await rig.chat.close_idle_sessions()  # S2 is live and fresh: only S1 is retried
    text = summarise_text(rig)
    assert DATE.findall(text) == [day_one] and "Second day question" not in text

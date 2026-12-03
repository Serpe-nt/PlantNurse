"""Acceptance 5 to 7: the guard check, refusals, fallbacks and outages of a chat turn, and what a turn
validates before its first event."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import pytest

from plantnurse.domain.ai import (
    FallbackNotice,
    GuardCheckOutput,
    TextDelta,
    TurnFinal,
    TurnRefused,
    TurnUnavailable,
)
from plantnurse.domain.enums import ChatRole, ReadingLevel
from plantnurse.domain.errors import NotFound, PermissionDenied, ValidationFailed
from plantnurse.domain.ids import AttachmentId, ChatMessageId, PlantId
from tests.ai.chat.conftest import HELPER, HELPER2, Rig, is_prefix
from tests.fakes.claude_client import (
    fallback,
    invalid,
    max_tokens,
    ok,
    refusal,
    unavailable,
)
from tests.fakes.factories_edges import summarise_output

WATER = "Note: the soil check says not to water yet."
FEED = "Note: feeding is on hold for this plant right now."


def verdict(water: bool = False, feed: bool = False) -> GuardCheckOutput:
    return GuardCheckOutput(contradicts_water_hold=water, contradicts_feed_hold=feed)


# -- the guard check ------------------------------------------------------------------------------
async def test_an_answer_that_advises_watering_against_a_hold_gets_the_correction_line(
    rig: Rig,
) -> None:
    plant = await rig.plant("Fern")
    await rig.hold(plant, "water")
    rig.fake.script("chat", ok("Give it a good drink today."))
    rig.fake.script("guard_check", ok(verdict(water=True)))
    final = await rig.final(HELPER, plant)
    assert final.text == "Give it a good drink today.\n" + WATER
    assert final.correction_appended is True
    check = rig.requests("guard_check")[0]
    sent = check["messages"][0]["content"][-1]["text"]
    assert (
        "Hold on water" in sent
        and '<data label="answer" source="model">Give it a good drink today.</data>' in sent
    )
    assert '<data label="evidence" source="user">' in sent
    assert [m["role"] for m in check["messages"]] == ["user"]  # no G, no dossier


async def test_a_compliant_answer_gets_no_line(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    await rig.hold(plant, "water")
    rig.fake.script("chat", ok("Let the soil dry first."))
    rig.fake.script("guard_check", ok(verdict()))
    final = await rig.final(HELPER, plant)
    assert final.text == "Let the soil dry first." and final.correction_appended is False
    assert rig.fake.calls("guard_check") == 1


@pytest.mark.parametrize("failure", [refusal(), max_tokens("{"), invalid("nope"), unavailable()])
async def test_a_failing_guard_check_appends_the_line_anyway(rig: Rig, failure: object) -> None:
    plant = await rig.plant("Fern")
    await rig.hold(plant, "water")
    rig.fake.script("chat", ok("Water it."))
    rig.fake.script("guard_check", failure)  # type: ignore[arg-type]
    final = await rig.final(HELPER, plant)
    assert final.text.endswith(WATER) and final.correction_appended is True


async def test_a_feeding_hold_has_its_own_line_and_both_holds_get_both(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    await rig.hold(plant, "feed")
    rig.fake.script("chat", ok("Feed it weekly."))
    rig.fake.script("guard_check", ok(verdict(feed=True)))
    final = await rig.final(HELPER, plant)
    assert final.text.endswith(FEED) and WATER not in final.text
    other = await rig.plant("Basil")
    await rig.hold(other, "water")
    await rig.hold(other, "feed")
    rig.fake.script("chat", ok("Water and feed."))
    rig.fake.script("guard_check", ok(verdict(water=True, feed=True)))
    both = await rig.final(HELPER, other)
    assert both.text.endswith(WATER + "\n" + FEED)


async def test_no_hold_means_no_guard_check_and_general_chat_never_checks(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("All good."))
    rig.fake.script("general_chat", ok("Plants like light."))
    await rig.final(HELPER, plant)
    await rig.final(HELPER, None, "general question")
    assert rig.fake.calls("guard_check") == 0


# -- refusals, fallbacks and outages --------------------------------------------------------------
async def test_a_mid_stream_refusal_discards_the_draft_and_keeps_it_out_of_the_replay(
    rig: Rig,
) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("Fine."))
    rig.fake.script("chat", refusal("general_harms", partial_text="A half written ans"))
    rig.fake.script("chat", ok("Fine again."))
    await rig.final(HELPER, plant, "first")
    events = await rig.say(HELPER, plant, "the refused one")
    assert isinstance(events[-1], TurnRefused) and events[-1].refusal_category == "general_harms"
    assert any(isinstance(e, TextDelta) for e in events)  # shown, so the caller must remove it
    await rig.final(HELPER, plant, "third")
    r1, _r2, r3 = rig.requests("chat")
    assert "the refused one" not in str(r3) and "half written" not in str(r3)
    assert [m["role"] for m in r3["messages"]] == ["user", "system", "assistant", "user"]
    assert is_prefix(r1, r3)
    rows = await rig.messages()
    flagged = [r for r in rows if r.refused]
    assert [(r.role, r.replay) for r in flagged] == [
        (ChatRole.user, False),
        (ChatRole.assistant, False),
    ]
    assert flagged[1].text == "A half written ans"


async def test_a_refused_first_turn_ends_the_session_without_a_summary(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", refusal())
    rig.fake.script("chat", ok("Hello."))
    events = await rig.say(HELPER, plant, "refused at once")
    assert isinstance(events[-1], TurnRefused)
    await rig.final(HELPER, plant, "second try")
    second = rig.requests("chat")[1]
    assert [m["role"] for m in second["messages"]] == ["user", "system"]
    assert "refused at once" not in str(second)
    assert rig.fake.calls("summarise") == 0


async def test_a_fallback_that_takes_over_mid_stream_keeps_the_partial_text(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    text = "A calm answer that starts on one model and ends on another one."
    rig.fake.script("chat", fallback("claude-sonnet-5", ok(text), mid_stream_after=20))
    rig.fake.script("summarise", ok(summarise_output(summary="They talked about the fern.")))
    rig.fake.script("chat", ok("A fresh start."))
    events = await rig.say(HELPER, plant, "tell me")
    final = events[-1]
    assert isinstance(final, TurnFinal)
    assert any(
        isinstance(e, FallbackNotice) and e.served_model == "claude-sonnet-5" for e in events
    )
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == text == final.text
    assert final.fallback_served and final.session_ended and final.served_model == "claude-sonnet-5"
    assert rig.fake.calls("summarise") == 1  # the session was summarised
    stored = [r for r in await rig.messages() if r.role is ChatRole.assistant]
    assert [(r.text, r.served_model, r.replay) for r in stored] == [(text, "claude-sonnet-5", True)]
    # the next message starts a new session with a new snapshot and the new summary
    await rig.final(HELPER, plant, "and now?")
    _first, second = rig.requests("chat")
    assert [m["role"] for m in second["messages"]] == ["user", "system"]
    assert "They talked about the fern." in str(second["messages"][0])
    assert "tell me" not in str(second)
    conv = await rig.conversations.get(final.conversation_id)
    assert conv is not None and conv.live is not None and conv.live["id"] != ""


async def test_a_failed_fallback_turn_summary_waits_for_the_job(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", fallback("claude-sonnet-5", ok("An answer from the fallback model.")))
    rig.fake.script("summarise", unavailable())
    rig.fake.script("summarise", ok(summarise_output(summary="Retried.")))
    final = await rig.final(HELPER, plant)
    conv = await rig.conversations.get(final.conversation_id)
    assert conv is not None and conv.rolling_summary is None and conv.live is None
    assert len(conv.pending) == 1  # parked: a new session may start, the summary waits
    await rig.chat.close_idle_sessions()  # the next run retries it
    again = await rig.conversations.get(final.conversation_id)
    assert again is not None and again.rolling_summary == "Retried." and again.pending == []


async def test_an_outage_and_a_truncated_answer_are_kind_results_and_never_replayed(
    rig: Rig,
) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("Good."))
    rig.fake.script("chat", max_tokens("cut off"))
    rig.fake.script("chat", ok("Good again."))
    await rig.final(HELPER, plant, "one")
    truncated = (await rig.say(HELPER, plant, "two"))[-1]
    assert isinstance(truncated, TurnUnavailable) and truncated.reason == "truncated"
    rig.fake.set_available(False)
    down = (await rig.say(HELPER, plant, "three"))[-1]
    assert isinstance(down, TurnUnavailable) and down.reason == "unavailable"
    rig.fake.set_available(True)
    await rig.final(HELPER, plant, "four")
    last = rig.requests("chat")[-1]
    assert [m["role"] for m in last["messages"]] == ["user", "system", "assistant", "user"]
    assert "two" not in str(last["messages"][3:]) and "three" not in str(last["messages"][3:])
    rows = await rig.messages()
    assert [(r.role.value, r.replay) for r in rows if not r.replay] == [
        ("user", False),
        ("assistant", False),
        ("user", False),
    ]


async def test_a_rejected_request_is_unavailable_too(rig: Rig) -> None:
    from tests.fakes.claude_client import rejected

    plant = await rig.plant("Fern")
    rig.fake.script("chat", rejected(400))
    assert isinstance((await rig.say(HELPER, plant))[-1], TurnUnavailable)


# -- validation ----------------------------------------------------------------------------------
async def test_a_turn_is_refused_before_its_first_event(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    other = await rig.plant("Basil")
    photo = await rig.photo(other)
    for who in (rig.actor("stranger"), rig.actor("system")):
        with pytest.raises(PermissionDenied):
            await rig.say(who, plant)
    with pytest.raises(NotFound):
        await rig.say(HELPER, PlantId(999_999))
    with pytest.raises(NotFound):
        await rig.say(HELPER, plant, "x", attachment=AttachmentId(999_999))
    with pytest.raises(ValidationFailed):
        await rig.say(HELPER, plant, "x", attachment=photo)  # a photo of another plant
    with pytest.raises(ValidationFailed):
        await rig.say(HELPER, None, "x", attachment=photo)  # a photo without a plant
    with pytest.raises(ValidationFailed):
        await rig.say(HELPER, plant, "   ")
    assert rig.requests("chat") == []


async def test_a_removed_member_cannot_chat(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    await rig.services.users.remove_member(rig.admin, HELPER2.member_id, purge_conversations=False)  # type: ignore[arg-type]
    with pytest.raises(PermissionDenied):
        await rig.say(HELPER2, plant)


async def test_each_member_has_their_own_session_and_the_conversations_are_shared_by_nobody(
    rig: Rig,
) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("For member two."))
    rig.fake.script("chat", ok("For member three."))
    a = await rig.final(HELPER, plant, "mine")
    b = await rig.final(HELPER2, plant, "yours")
    assert a.conversation_id != b.conversation_id
    second = rig.requests("chat")[1]
    assert "mine" not in str(second) and [m["role"] for m in second["messages"]] == [
        "user",
        "system",
    ]


async def test_a_session_idle_for_thirty_minutes_is_over_but_one_less_is_not(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("One."), repeat=True)
    rig.fake.script("summarise", ok(summarise_output()), repeat=True)
    await rig.final(HELPER, plant, "first")
    rig.clock.advance(timedelta(minutes=29))
    await rig.final(HELPER, plant, "second")
    assert rig.fake.calls("summarise") == 0
    rig.clock.advance(timedelta(minutes=30))
    await rig.final(HELPER, plant, "third")
    assert rig.fake.calls("summarise") == 1


# -- change notes ---------------------------------------------------------------------------------
async def test_a_reading_logged_during_the_stream_is_told_to_the_model_on_the_next_turn(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    plant = await rig.plant("Fern", species_key="ficus lyrata")
    rig.fake.script("chat", ok("One."), repeat=True)
    await rig.final(HELPER, plant, "first")
    stream = rig.gateway.stream

    async def reading_lands_mid_stream(*args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        await rig.reading(plant, ReadingLevel.dry)  # after the turn's request was built
        async for item in stream(*args, **kwargs):
            yield item

    with monkeypatch.context() as patch:
        patch.setattr(rig.gateway, "stream", reading_lands_mid_stream)
        await rig.final(HELPER, plant, "second")
    await rig.final(HELPER, plant, "third")
    _first, second, third = rig.requests("chat")
    assert [m["role"] for m in second["messages"]] == [
        "user",
        "system",
        "assistant",
        "user",
    ]  # not known yet
    roles = [m["role"] for m in third["messages"]]
    assert roles == ["user", "system", "assistant", "user", "assistant", "user", "system"]
    assert "care entries or readings changed" in third["messages"][-1]["content"]
    assert is_prefix(second, third)
    await rig.final(HELPER, plant, "fourth")  # told once: no second note
    assert [m["role"] for m in rig.requests("chat")[3]["messages"]].count("system") == 2


async def test_the_change_note_names_the_changed_dossier_lines_and_not_the_whole_dossier(
    rig: Rig,
) -> None:
    plant = await rig.plant("Fern", species_key="ficus lyrata")
    rig.fake.script("chat", ok("One."), repeat=True)
    await rig.final(HELPER, plant, "first")
    await rig.services.notes.add(rig.admin, plant, "new note about the draught", source="card")
    await rig.final(HELPER, plant, "second")
    note = rig.requests("chat")[1]["messages"][-1]["content"]
    assert "the plant's dossier changed" in note
    assert '<data label="note" source="user">new note about the draught</data>' in note
    assert "Species digest" not in note and "Pot and medium" not in note  # unchanged lines stay out
    assert "Guarded advice" in note


# -- answers --------------------------------------------------------------------------------------
async def test_answer_text_only_serves_an_answer_that_was_replayed(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("Use <b>bright</b> light."))
    rig.fake.script("chat", max_tokens("a cut off dra"))
    final = await rig.final(HELPER, plant, "one")
    assert await rig.chat.answer_text(final.message_id, HELPER) == "Use bright light."
    await rig.say(HELPER, plant, "two")  # truncated: its draft is stored with replay = False
    drafts = [r for r in await rig.messages() if r.role is ChatRole.assistant and not r.replay]
    assert [d.text for d in drafts] == ["a cut off dra"] and not drafts[0].refused
    with pytest.raises(NotFound):
        await rig.chat.answer_text(ChatMessageId(drafts[0].id), HELPER)

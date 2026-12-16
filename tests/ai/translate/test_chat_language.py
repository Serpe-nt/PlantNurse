"""Chat in the asker's language (i18n.md 5 rules 1 and 9): the opening G line, the snapshot's language, the
change note that keeps the byte-prefix rule, the corrections in Ukrainian and English rolling summaries."""

from __future__ import annotations

import json
import re
from typing import Any

from plantnurse.ai.copy import AI
from plantnurse.ai.guard_check import FEED_CORRECTION, WATER_CORRECTION
from plantnurse.ai.summarise import Summariser
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import GuardCheckOutput
from plantnurse.domain.enums import Language
from tests.ai.chat.conftest import ADMIN, HELPER, Rig, is_prefix
from tests.ai.translate.conftest import UK
from tests.fakes.claude_client import ok, refusal

LINE_UK = "Reply in Ukrainian."
LINE_EN = "Reply in English."
NOTE_UK = "Update: the member's language changed. " + LINE_UK
NOTE_EN = "Update: the member's language changed. " + LINE_EN


async def set_language(rig: Rig, who: Actor, language: Language) -> None:
    await rig.services.users.set_language(who, language)


def last(body: dict[str, object]) -> dict[str, str]:
    messages = body["messages"]
    assert isinstance(messages, list)
    return messages[-1]  # type: ignore[no-any-return]


# --- the opening G and the snapshot ---------------------------------------------------------------
async def test_a_ukrainian_asker_gets_the_reply_line_in_the_opening_g(rig: Rig) -> None:
    await set_language(rig, HELPER, UK)
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("Fine."))
    await rig.final(HELPER, plant)
    (body,) = rig.requests("chat")
    opening = body["messages"][1]
    assert opening["role"] == "system" and opening["content"].endswith("\n" + LINE_UK)
    assert opening["content"].count(LINE_UK) == 1


async def test_an_english_asker_never_sees_a_language_line_and_the_stored_session_is_unchanged(
    rig: Rig,
) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("Fine."))
    await rig.final(HELPER, plant)
    (body,) = rig.requests("chat")
    assert "Reply in" not in json.dumps(body)
    conv = await rig.conversations.get_or_create(HELPER.member_id, plant)  # type: ignore[arg-type]
    assert conv.live is not None and "lang" not in conv.live


async def test_the_snapshot_records_the_language_and_the_general_chat_gets_the_line(
    rig: Rig,
) -> None:
    await set_language(rig, HELPER, UK)
    rig.fake.script("general_chat", ok("Water when dry."))
    await rig.final(HELPER, None, "How often should I water?")
    (body,) = rig.requests("general_chat")
    assert body["messages"][1]["content"].endswith("\n" + LINE_UK)
    conv = await rig.conversations.get_or_create(HELPER.member_id, None)  # type: ignore[arg-type]
    assert conv.live is not None and conv.live["lang"] == "uk"


# --- the change note -----------------------------------------------------------------------------
async def test_a_changed_language_adds_one_note_and_every_request_stays_a_prefix(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    for _ in range(4):
        rig.fake.script("chat", ok("Answer."))
    await rig.final(HELPER, plant, "one")
    await set_language(rig, HELPER, UK)
    await rig.final(HELPER, plant, "two")
    await rig.final(HELPER, plant, "three")  # no new note: the model was told
    await set_language(rig, HELPER, Language.en)
    await rig.final(HELPER, plant, "four")
    one, two, three, four = rig.requests("chat")
    assert LINE_UK not in json.dumps(one)
    assert last(two) == {"role": "system", "content": NOTE_UK}
    assert [m["role"] for m in two["messages"][-2:]] == ["user", "system"]
    assert last(three)["role"] == "user" and json.dumps(three).count(NOTE_UK) == 1
    assert last(four) == {"role": "system", "content": NOTE_EN}
    assert is_prefix(one, two) and is_prefix(two, three) and is_prefix(three, four)
    conv = await rig.conversations.get_or_create(HELPER.member_id, plant)  # type: ignore[arg-type]
    assert (
        conv.live is not None and "lang" not in conv.live
    )  # back in English: nothing extra stored


async def test_the_language_line_joins_the_plant_change_note_in_one_system_message(
    rig: Rig,
) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("One."))
    rig.fake.script("chat", ok("Two."))
    await rig.final(HELPER, plant, "one")
    await rig.services.notes.add(rig.admin, plant, "Moved to the shelf.", source="card")
    await set_language(rig, HELPER, UK)
    await rig.final(HELPER, plant, "two")
    _, two = rig.requests("chat")
    note = last(two)
    assert note["role"] == "system" and note["content"].startswith("Update:")
    assert note["content"].endswith("\n" + NOTE_UK)
    assert [m["role"] for m in two["messages"][-3:]] == ["assistant", "user", "system"]


async def test_the_general_chat_gets_the_note_too(rig: Rig) -> None:
    rig.fake.script("general_chat", ok("One."))
    rig.fake.script("general_chat", ok("Two."))
    await rig.final(HELPER, None, "one")
    await set_language(rig, HELPER, UK)
    await rig.final(HELPER, None, "two")
    one, two = rig.requests("general_chat")
    assert last(two) == {"role": "system", "content": NOTE_UK} and is_prefix(one, two)


async def test_a_failed_turn_leaves_the_note_to_be_sent_again(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("One."))
    rig.fake.script("chat", refusal())
    rig.fake.script("chat", ok("Three."))
    await rig.final(HELPER, plant, "one")
    await set_language(rig, HELPER, UK)
    await rig.say(HELPER, plant, "two")
    await rig.final(HELPER, plant, "three")
    _, refused, third = rig.requests("chat")
    assert last(refused) == {"role": "system", "content": NOTE_UK}
    assert last(third) == {"role": "system", "content": NOTE_UK}
    assert json.dumps(third).count(NOTE_UK) == 1


async def test_a_session_started_in_ukrainian_needs_no_note_and_one_for_a_switch_back(
    rig: Rig,
) -> None:
    await set_language(rig, HELPER, UK)
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("One."))
    rig.fake.script("chat", ok("Two."))
    await rig.final(HELPER, plant, "one")
    await set_language(rig, HELPER, Language.en)
    await rig.final(HELPER, plant, "two")
    one, two = rig.requests("chat")
    assert LINE_EN not in json.dumps(one)
    assert last(two) == {"role": "system", "content": NOTE_EN}


# --- the corrections ------------------------------------------------------------------------------
async def test_the_correction_comes_in_the_askers_language(rig: Rig) -> None:
    await set_language(rig, HELPER, UK)
    plant = await rig.plant("Fern")
    await rig.hold(plant, "water")
    rig.fake.script("chat", ok("Water it now."))
    rig.fake.script(
        "guard_check",
        ok(GuardCheckOutput(contradicts_water_hold=True, contradicts_feed_hold=False)),
    )
    final = await rig.final(HELPER, plant, "Should I water it?")
    assert final.correction_appended
    assert final.text.endswith("\n" + AI.t(UK, "guard.water"))
    assert WATER_CORRECTION not in final.text


async def test_the_correction_of_an_english_asker_is_the_old_text(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    await rig.hold(plant, "water")
    rig.fake.script("chat", ok("Water it now."))
    rig.fake.script(
        "guard_check",
        ok(GuardCheckOutput(contradicts_water_hold=True, contradicts_feed_hold=False)),
    )
    final = await rig.final(ADMIN, plant, "Should I water it?")
    assert final.text.endswith("\n" + WATER_CORRECTION)


async def test_a_failed_check_corrects_every_hold_in_ukrainian_water_first(rig: Rig) -> None:
    await set_language(rig, HELPER, UK)
    plant = await rig.plant("Fern")
    await rig.hold(plant, "water")
    await rig.hold(plant, "feed")
    rig.fake.script("chat", ok("Feed and water."))
    rig.fake.script("guard_check", refusal())  # the non-model path
    final = await rig.final(HELPER, plant, "What now?")
    assert final.text.endswith(AI.t(UK, "guard.water") + "\n" + AI.t(UK, "guard.feed"))
    (check,) = rig.requests("guard_check")
    assert "Reply in" not in json.dumps(check)  # the check itself is English


def test_the_correction_catalog_has_both_languages_and_no_latin_letters() -> None:
    assert AI.t(Language.en, "guard.water") == WATER_CORRECTION
    assert AI.t(Language.en, "guard.feed") == FEED_CORRECTION
    for key in sorted(AI.keys()):
        text = AI.t(UK, key)
        assert text and not re.search("[A-Za-z]", text), key


# --- rolling summaries stay English ---------------------------------------------------------------
def assert_summary_asked_in_english(body: dict[str, Any]) -> None:
    """The summarise prompt (v2) itself says English, whoever the member is; no per-request line."""
    text = json.dumps(body, ensure_ascii=False)
    assert "in English, whatever language the member wrote in" in text
    assert "language the member used" not in text and "WRITE THE SUMMARY" not in text


async def test_a_ukrainian_members_summary_is_asked_for_in_english(rig: Rig) -> None:
    await set_language(rig, HELPER, UK)
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("Fine."))
    await rig.final(HELPER, plant)
    summariser = Summariser(
        conversations=rig.conversations,
        gateway=rig.gateway,
        ports=rig.ports,
        clock=rig.clock,
    )
    conv = await rig.conversations.get_or_create(HELPER.member_id, plant)  # type: ignore[arg-type]
    from tests.fakes.factories_edges import summarise_output

    rig.fake.script("summarise", ok(summarise_output(summary="They asked about the fern.")))
    assert await summariser.close(conv) == "ok"
    (body,) = rig.requests("summarise")
    assert_summary_asked_in_english(body)


async def test_an_english_members_summary_request_asks_for_english(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("Fine."))
    await rig.final(HELPER, plant)
    from tests.fakes.factories_edges import summarise_output

    rig.fake.script("summarise", ok(summarise_output(summary="They asked about the fern.")))
    await rig.idle()
    (body,) = rig.requests("summarise")
    assert_summary_asked_in_english(body)


def test_an_old_stored_session_without_a_language_reads_as_english() -> None:
    from plantnurse.ai.sessions import Snapshot

    snapshot = Snapshot(
        id="abc", a={"version": "shared_v1", "text": "A"}, r={"version": "chat_v1", "text": "R"},
        b=None, s=None, g="G", dossier_hash=None, care_revision=None,
        known_dossier_hash=None, known_care_revision=None,
    )  # fmt: skip
    stored = snapshot.to_json()
    assert "lang" not in stored and Snapshot.from_json(stored).lang == "en"
    assert Snapshot.from_json({**stored, "lang": "uk"}).to_json()["lang"] == "uk"

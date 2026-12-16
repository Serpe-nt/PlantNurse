"""Every chat screen and message drawn for a Ukrainian reader (i18n.md section 3, brief I1-bot-plants).

The chat's own texts come from its catalog; the model's answers are written in the asker's language by the
ai package and are shown as they are, so the sweep never reads them.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from plantnurse.bot.chat.callbacks import AskCb
from plantnurse.bot.chat.copy import COPY
from plantnurse.bot.ui.text import rendered_length
from plantnurse.domain.ai import RouterOutput, TextDelta, TurnRefused
from plantnurse.domain.enums import CareKind, Language, Route, SuggestionKind
from tests.bot.chat.conftest import ADMIN, HELPER, ChatKit
from tests.bot.chat.test_answers import drainage_no, final_text, propose, suggestion
from tests.bot.snapshots.test_ukrainian import leaks, members_in_ukrainian, names_in
from tests.fakes.claude_client import ok

UKR = Language.uk
CYRILLIC = re.compile("[А-ЩЬЮЯҐЄІЇа-щьюяґєії]")
PLACEHOLDER = re.compile(r"\{[a-z_]+\}")


def t(key: str, **params: Any) -> str:
    return COPY.t(UKR, key, **params)


@pytest.fixture
async def ukit(make_kit: Callable[..., Awaitable[ChatKit]]) -> ChatKit:
    kit = await make_kit()
    await members_in_ukrainian(kit.h, ADMIN)  # the admin reads Ukrainian, the helper English
    return kit


async def sweep(kit: ChatKit, *messages: Any, extra: set[str] | None = None) -> list[str]:
    """The Latin words left in the given bot messages (text and buttons) once names are taken out."""
    names = await names_in(kit.h) | (extra or set())
    found: list[str] = []
    for message in messages:
        found += leaks(message.text, names)
        for button in kit.buttons_of(message):
            found += leaks(button.text, names)
        assert CYRILLIC.search(message.text), message.text
    return found


async def test_the_header_the_answer_buttons_and_the_leave_line_are_in_ukrainian(
    ukit: ChatKit,
) -> None:
    kit = ukit
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("monstera")).pack())
    header = kit.bot_messages(ADMIN)[-1]
    assert header.text == t("line.header", name="Monstera")
    kit.h.ai.arrange.script(Route.chat, ok("Відповідь моделі."))
    await kit.say(ADMIN, "що з нею?")
    answer = kit.bot_messages(ADMIN)[-1]
    assert answer.text == "Відповідь моделі."  # the model's text is shown as written
    assert t("label.save") in [b.text for b in kit.buttons_of(answer)]
    await kit.tap(ADMIN, answer, t("label.save"))
    saved = next(m for m in kit.bot_messages(ADMIN) if m.message_id == answer.message_id)
    assert t("label.saved") in [b.text for b in kit.buttons_of(saved)]
    await kit.tap(ADMIN, header, t("label.leave"))
    left = next(m for m in kit.bot_messages(ADMIN) if m.message_id == header.message_id)
    assert left.text == t("line.left", name="Monstera")
    assert not await sweep(kit, header, left)


async def test_the_pick_list_the_general_button_and_the_about_line_are_in_ukrainian(
    make_kit: Callable[..., Awaitable[ChatKit]],
) -> None:
    kit = await make_kit(household=False)
    h = kit.h
    await h.add_plants(["Fern one", "Fern two", "Fern three"])
    await members_in_ukrainian(h, ADMIN)
    h.ai.arrange.script(Route.chat, ok("Добре."))
    await kit.open_home(ADMIN)
    await kit.say(ADMIN, "the fern looks sad")
    pick = kit.bot_messages(ADMIN)[-1]
    assert pick.text == t("line.pick")
    await kit.tap(ADMIN, pick, "Fern three")
    assert kit.bot_messages(ADMIN)[-1].text.startswith(t("line.about", name="Fern three"))
    # the router unsure: the general button is offered; an older list is retired in Ukrainian
    h.ai.arrange.script(
        Route.router, ok(RouterOutput(choice="ask", plant_number=None)), repeat=True
    )
    await kit.say(ADMIN, "first question")
    old = kit.bot_messages(ADMIN)[-1]
    await kit.say(ADMIN, "second question")
    ask = kit.bot_messages(ADMIN)[-1]
    assert t("label.general") in [b.text for b in kit.buttons_of(ask)]
    await kit.tap(ADMIN, old, "Fern one")
    stale = next(m for m in kit.bot_messages(ADMIN) if m.message_id == old.message_id)
    assert stale.text == t("line.stale_pick")
    names = {"Fern one", "Fern two", "Fern three"}
    assert not await sweep(kit, pick, ask, stale, extra=names)


async def test_a_refusal_and_an_outage_are_in_ukrainian(ukit: ChatKit) -> None:
    kit = ukit
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("basil")).pack())
    kit.script = [
        TextDelta(kind="delta", text="partial"),
        TurnRefused(kind="refused", refusal_category=None),
    ]
    await kit.say(ADMIN, "hi")
    refused = kit.bot_messages(ADMIN)[-1]
    assert refused.text == t("line.refused")
    kit.h.ai.arrange.unavailable()
    await kit.say(ADMIN, "hi again")
    outage = kit.bot_messages(ADMIN)[-1]
    assert outage.text == t("line.outage")
    assert not await sweep(kit, refused, outage)


async def test_the_photo_offer_and_its_follow_up_lines_are_in_ukrainian(ukit: ChatKit) -> None:
    kit = ukit
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("monstera")).pack())
    kit.h.session.album(ADMIN, 2, caption="що це?")
    await kit.settle()
    offer = kit.bot_messages(ADMIN)[-1]
    assert offer.text == t("line.photo_offer", name="Monstera")
    assert [b.text for b in kit.buttons_of(offer)] == [t("label.diagnose"), t("label.ask_photo")]
    kit.h.ai.arrange.script(Route.chat, ok("Це бруньки."))
    await kit.tap(ADMIN, offer, t("label.ask_photo"))
    lines = [m.text for m in kit.bot_messages(ADMIN)]
    assert any(t("line.one_photo") in line for line in lines)
    assert not await sweep(kit, offer)


async def test_suggestion_cards_and_their_outcomes_are_in_ukrainian(ukit: ChatKit) -> None:
    kit = ukit
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("monstera")).pack())
    await propose(kit, "alex", "monstera", drainage_no(), ADMIN)
    offer = kit.bot_messages(ADMIN)[-1]
    assert offer.text == t("sug.update", phrase=t("fact.drainage_no"))
    assert [b.text for b in kit.buttons_of(offer)] == [t("label.confirm"), t("label.dismiss")]
    await kit.tap(ADMIN, offer, t("label.confirm"))
    done = next(m for m in kit.bot_messages(ADMIN) if m.message_id == offer.message_id)
    assert done.text == t("sug.updated", phrase=t("fact.drainage_no"))
    assert not await sweep(kit, offer, done)


async def test_a_dismissed_card_the_care_entry_and_the_admin_only_line(ukit: ChatKit) -> None:
    from plantnurse.domain.ai import CareEntryPayload

    kit = ukit
    await members_in_ukrainian(kit.h, HELPER)
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("monstera")).pack())
    today = kit.h.clock.now().date()
    entry = suggestion(
        SuggestionKind.care_entry,
        payload=CareEntryPayload(care_kind=CareKind.water, happened_on=today, note=None),
    )
    await propose(kit, "alex", "monstera", entry, ADMIN)
    offer = kit.bot_messages(ADMIN)[-1]
    assert t("verb.water") in offer.text  # "you" is the polite plural of the whole sentence
    await kit.tap(ADMIN, offer, t("label.dismiss"))
    dismissed = next(m for m in kit.bot_messages(ADMIN) if m.message_id == offer.message_id)
    assert dismissed.text.startswith(t("sug.dismissed", phrase="").rstrip(" ."))
    # a helper may not confirm a fact: the card says so and offers only Dismiss
    await kit.open_home(HELPER)
    await kit.press(HELPER, AskCb(plant_id=kit.plant("monstera")).pack())
    await propose(kit, "anna", "monstera", drainage_no(), HELPER)
    card = kit.bot_messages(HELPER)[-1]
    assert t("line.admin_only") in card.text
    assert [b.text for b in kit.buttons_of(card)] == [t("label.dismiss")]
    assert not await sweep(kit, offer, dismissed, card)


async def test_a_long_ukrainian_answer_is_split_within_the_limit(ukit: ChatKit) -> None:
    kit = ukit
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("basil")).pack())
    body = "\n\n".join(f"Абзац {i}: " + "листок " * 300 + "🌿" * 10 for i in range(5))
    assert rendered_length(body) > 8000
    kit.script = [final_text(kit, body)]
    before = len(kit.sent(ADMIN))
    await kit.say(ADMIN, "розкажіть усе")
    parts = kit.sent(ADMIN)[before:]
    assert len(parts) >= 3 and all(rendered_length(p.text or "") <= 4096 for p in parts)


async def test_an_english_reader_in_the_same_household_keeps_english(ukit: ChatKit) -> None:
    kit = ukit
    await kit.open_home(HELPER)
    await kit.press(HELPER, AskCb(plant_id=kit.plant("monstera")).pack())
    assert kit.bot_messages(HELPER)[-1].text == "Talking about Monstera. Send a message or a photo."
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("monstera")).pack())
    assert kit.bot_messages(ADMIN)[-1].text == t("line.header", name="Monstera")


LATIN_ALLOWED = ("Pl@ntNet",)


def test_every_chat_text_differs_between_the_languages() -> None:
    tables = COPY._tables
    same = [k for k in tables[Language.en] if tables[Language.en][k] == tables[Language.uk][k]]
    assert same == [], same


def test_the_ukrainian_chat_texts_hold_no_latin_words_outside_the_placeholders() -> None:
    bad: dict[str, list[str]] = {}
    for key in COPY.keys():  # noqa: SIM118 (a Catalog is not a mapping)
        entry = COPY._tables[Language.uk][key]
        for text in [entry] if isinstance(entry, str) else list(entry.values()):
            words = re.findall(r"[A-Za-z]+", PLACEHOLDER.sub(" ", text))
            if words:
                bad.setdefault(key, []).extend(words)
    assert not bad, bad

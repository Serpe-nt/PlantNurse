"""I1 end to end: two members in two languages (i18n.md section 8, rules 3 and 5)."""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date, timedelta
from typing import Any

from aiogram.methods import (
    DeleteMyCommands,
    EditMessageCaption,
    EditMessageMedia,
    SendPhoto,
    SetChatMenuButton,
    SetMyCommands,
)
from aiogram.types import MenuButtonDefault
from sqlalchemy import select

from plantnurse.ai.translatable import texts_of
from plantnurse.bot.screens.today import TEXT_BUDGET
from plantnurse.db.models.ai import TranslationRow
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.ai import TranslateItem, TranslateOutput
from plantnurse.domain.art import DISCLOSURE_TEXT
from plantnurse.domain.enums import (
    CheckKind,
    Language,
    PhotoSource,
    ReadingLevel,
    TaskKind,
    TaskOrigin,
)
from plantnurse.domain.ids import OperationId
from plantnurse.domain.services import NewOccurrence, SettingsUpdate
from tests.e2e.care_nudges.helpers_2 import jump_to, read, seed_healthy, world
from tests.e2e.harness import Harness, Member, cyrillic
from tests.e2e.lang_helpers import CYRILLIC, latin_offenders, sent_to
from tests.e2e.system.helpers_2 import add_plant, big_jpeg, long_name, script_species, utf16
from tests.e2e.system.test_h_two_person_run import script_ai
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import diagnose_output

Factory = Callable[..., AbstractAsyncContextManager[Harness]]
DAY1, DAY2 = date(2026, 12, 1), date(2026, 12, 2)
KEYS = ["monstera", "rosemary", "pelargonium", "fern"]


async def set_language(h: Harness, key: str, language: Language) -> None:
    member = h.anna if key == "anna" else h.alex
    await h.services.users.set_language(await h.actor_of(member), language)


async def language_of(h: Harness, member: Member) -> Language:
    found = await h.services.users.member_by_telegram_id(member.telegram_id)
    assert found is not None
    return found.language


def alerts(texts: list[str], word: str) -> list[str]:
    return [t for t in texts if word in t]


async def test_two_members_two_languages_through_a_care_day(e2e_factory: Factory) -> None:
    async with world(e2e_factory, KEYS) as h:
        alex, anna = h.alex, h.anna
        await set_language(h, "anna", Language.uk)
        for key in ("monstera", "rosemary", "pelargonium"):
            await seed_healthy(h, key)
        await h.advance_by(timedelta(hours=1))

        # an urgent alert (frost on the balcony) reaches each member in their own language
        assert alerts(sent_to(h, alex), "Frost warning")
        assert alerts(sent_to(h, anna), "Попередження про заморозки")
        assert not alerts(sent_to(h, anna), "Frost warning")
        assert not alerts(sent_to(h, alex), "Попередження")

        # the care message of the morning
        await jump_to(h, h.local(DAY2, 5, 59))
        await h.advance_to(h.local(DAY2, 8, 5))
        alex_page = (await h.care_message_pages(alex, DAY2))[0]
        anna_page = (await h.care_message_pages(anna, DAY2))[0]
        assert "Plant round" in alex.text_of(alex_page)
        assert "Догляд за рослинами" in anna.text_of(anna_page)
        assert not CYRILLIC.search(alex.text_of(alex_page))

        # Anna marks the watering done, in Ukrainian; Alex's copy says so in English
        await anna.tap_item(anna_page, "Monstera", "полити")
        await anna.tap(anna_page, "Полито")
        assert "виконано (Anna, 08:05)" in anna.text_of(anna_page)
        assert "Monstera</b> - done by Anna at 08:05" in alex.text_of(alex_page)
        assert not CYRILLIC.search(alex.text_of(alex_page))

        # Alex does the quarter turn, in English; Anna's copy says so in Ukrainian
        await alex.tap_item(alex_page, "Rosemary", "quarter turn")
        await alex.tap(alex_page, "Done")
        assert "Rosemary</b> - done by Alex at" in alex.text_of(alex_page)
        assert "Rosemary</b> — виконано (Alex," in anna.text_of(anna_page)

        # the evening reminder, each in their language
        await h.advance_to(h.local(DAY2, 19, 5))
        assert "Evening reminder" in alex.screen().text
        assert "Вечірнє нагадування" in anna.screen().text

        # Alex saw English throughout, Anna Ukrainian with no word of English but names, units and OK
        assert not [t for t in sent_to(h, alex) if CYRILLIC.search(t)]
        assert latin_offenders(sent_to(h, anna)) == {}


async def test_anna_switches_to_ukrainian_and_alex_stays_english(e2e: Harness) -> None:
    h = e2e
    alex, anna = h.alex, h.anna
    await anna.send_text("/home")
    assert "Due today" in anna.screen().text
    await anna.tap(anna.screen(), "My nudges")
    await anna.tap(anna.screen(), "Language")
    await anna.tap(anna.screen(), "Українська")
    assert await language_of(h, anna) is Language.uk
    assert await language_of(h, alex) is Language.en

    # her next screens and commands
    await anna.send_text("/today")
    assert "Сьогодні" in anna.screen().text and "Today" not in anna.screen().text
    await anna.send_text("/home")
    assert "На сьогодні" in anna.screen().text

    def per_chat(kind: type[Any], chat: int) -> list[Any]:
        return [
            c
            for c in h.session.calls
            if isinstance(c, kind)
            and chat
            in (
                getattr(c, "chat_id", None),
                getattr(c.scope, "chat_id", None) if hasattr(c, "scope") else None,
            )
        ]

    (commands,) = per_chat(SetMyCommands, anna.telegram_id)
    assert [c.command for c in commands.commands] == ["start", "home", "today", "add", "help"]
    assert all(CYRILLIC.search(c.description) for c in commands.commands)
    (menu,) = per_chat(SetChatMenuButton, anna.telegram_id)
    assert menu.menu_button.text == "Відкрити застосунок"

    # Alex's stay English: no commands of his own, at most the default button (startup resets
    # every English chat, QA round 6), his screens English
    assert not per_chat(SetMyCommands, alex.telegram_id)
    assert all(
        isinstance(c.menu_button, MenuButtonDefault)
        for c in per_chat(SetChatMenuButton, alex.telegram_id)
    )
    await alex.send_text("/home")
    assert "Due today" in alex.screen().text
    await alex.tap(alex.screen(), "Settings")
    assert "Language: English" in alex.screen().text
    assert not [t for t in sent_to(h, alex) if CYRILLIC.search(t) and "Українська" not in t]

    # and back: her own list and button are dropped, the bot-wide English ones show again
    await anna.tap(anna.screen(), "Мої нагадування")
    await anna.tap(anna.screen(), "Мова")
    await anna.tap(anna.screen(), "English")
    assert per_chat(DeleteMyCommands, anna.telegram_id)
    await anna.send_text("/home")
    assert "Due today" in anna.screen().text


# -- translations: a saved diagnosis is queued, the job translates it, the next draw shows it -------------

TRIAGE = {
    Language.en: ("Triage", "Fern", "Next", "Cannot check now", "Diagnose now"),
    Language.uk: ("Огляд", "Fern", "Далі", "Зараз перевірити не можу", "Діагностувати"),
}


async def triage_fern(member: Member, language: Language) -> str:
    """Run the Triage flow on the fern to a diagnosis; the text of the card it sends."""
    start, plant, nxt, no_check, go = TRIAGE[language]
    await member.send_text("/home")
    await member.tap(member.screen(), start)
    await member.tap(member.screen(), plant)
    await member.tap(member.screen(), nxt)
    await member.tap(member.screen(), no_check)
    await member.tap(member.screen(), go)
    summary = shown(diagnose_output().content.summary)
    return next(
        m.text
        for m in reversed(member.received())
        if summary in shown(m.text) or cyrillic(summary) in shown(m.text)
    )


def shown(text: str) -> str:
    return text.replace("&amp;", "&")


async def test_a_diagnosis_is_translated_once_and_the_next_draw_is_ukrainian(
    e2e_factory: Factory,
) -> None:
    async with e2e_factory(load=False) as h:
        alex, anna = h.alex, h.anna
        script_ai(h)
        await h.load_household(only=["fern"])
        await set_language(h, "anna", Language.uk)
        summary = diagnose_output().content.summary
        # the "model" of the translate route answers the queued texts, in the order they were queued
        sources = texts_of(diagnose_output())
        h.ai.script(
            "translate",
            ok(
                TranslateOutput(
                    items=tuple(
                        TranslateItem(id=n, text=cyrillic(text))
                        for n, text in enumerate(sources, start=1)
                    )
                )
            ),
        )

        # Anna's first card: saved, queued for Ukrainian, nothing translated yet, so the English text shows
        first = await triage_fern(anna, Language.uk)
        assert summary in shown(first)
        queued = await h.query(select(TranslationRow))
        assert (
            queued
            and {r.language for r in queued} == {Language.uk}
            and all(r.text is None for r in queued)
        )
        assert h.ai.calls("translate") == 0

        # the job runs: one request translates what was queued
        await h.advance_by(timedelta(seconds=130))
        assert h.ai.calls("translate") == 1
        sent = json.dumps(h.claude.requests[-1].body, ensure_ascii=False)
        assert all(text in sent for text in sources)  # English went out, as it was written
        done = await h.query(select(TranslationRow))
        assert all(r.text and CYRILLIC.search(r.text) for r in done)

        # her next draw is Ukrainian; Alex's stays English and no translate call is made for him
        second = await triage_fern(anna, Language.uk)
        assert cyrillic(summary) in shown(second) and summary not in shown(second)
        english = await triage_fern(alex, Language.en)
        assert summary in shown(english)
        assert not [t for t in sent_to(h, alex) if CYRILLIC.search(t)]
        assert h.ai.calls("translate") == 1


async def test_an_english_only_household_makes_no_translate_call(e2e_factory: Factory) -> None:
    async with e2e_factory(load=False) as h:
        script_ai(h)
        await h.load_household(only=["fern"])
        await triage_fern(h.alex, Language.en)
        await triage_fern(h.anna, Language.en)
        await h.advance_by(timedelta(minutes=10))
        assert h.ai.calls("translate") == 0
        assert not await h.query(select(TranslationRow))


# -- a stale completion: the advice evidence is in the reader's language --------------------------------


async def test_a_stale_watering_tap_shows_the_evidence_in_the_readers_language(
    e2e_factory: Factory,
) -> None:
    async with world(e2e_factory, ["monstera"]) as h:
        alex, anna = h.alex, h.anna
        await set_language(h, "anna", Language.uk)
        await seed_healthy(h, "monstera")
        await h.advance_by(timedelta(hours=1))
        await jump_to(h, h.local(DAY2, 5, 59))
        await h.advance_to(h.local(DAY2, 8, 5))
        alex_page = (await h.care_message_pages(alex, DAY2))[0]
        anna_page = (await h.care_message_pages(anna, DAY2))[0]
        # both open the watering's sheet; then the engine stops advising a watering (a finger test says moist)
        await anna.tap_item(anna_page, "Monstera", "полити")
        await alex.tap_item(alex_page, "Monstera", "water")
        done_anna = next(b.callback_data for b in anna.buttons(anna_page) if "Полито" in b.text)
        done_alex = next(b.callback_data for b in alex.buttons(alex_page) if "Watered" in b.text)
        await read(h, alex, "monstera", CheckKind.finger_depth, ReadingLevel.moist)
        assert done_anna and done_alex
        await anna.tap_data(anna_page, done_anna)
        await alex.tap_data(alex_page, done_alex)
        a, b = anna.text_of(anna_page), alex.text_of(alex_page)
        assert (
            "Порада змінилася" in a
            and "Ґрунт вологий" in a
            and "Уже полито мною" in str(anna.buttons(anna_page))
        )
        assert latin_offenders([a, *(x.text for x in anna.buttons(anna_page))]) == {}
        assert "The advice has changed" in b and "Soil reported moist" in b
        assert not CYRILLIC.search(b + str(alex.buttons(alex_page)))


async def test_the_art_disclosure_in_settings_is_ukrainian(e2e_factory: Factory) -> None:
    async with e2e_factory(meta_api_key="dummy-not-a-secret") as h:
        alex = h.alex  # Settings, Art is the admin's screen
        await set_language(h, "alex", Language.uk)
        await h.services.household.update_settings(
            await h.admin_actor(), SettingsUpdate(art_on=True)
        )
        await alex.send_text("/home")
        await alex.tap(alex.screen(), "Налаштування")
        await alex.tap(alex.screen(), "🖼")
        screen = alex.screen().text
        assert DISCLOSURE_TEXT[Language.uk] in screen and CYRILLIC.search(screen)
        assert latin_offenders([screen]) == {}


# -- Telegram limits in Ukrainian -------------------------------------------------------------------------

MESSAGE_LIMIT, CAPTION_LIMIT = 4096, 1024


async def test_the_limits_hold_in_ukrainian_for_the_care_message_today_and_the_card(
    e2e_factory: Factory,
) -> None:
    """Fourteen water items with 38-character emoji names, all claimed by a member with a 64-unit emoji name
    (the English test of system/test_n_consistency.py), read by two members in two languages."""
    async with e2e_factory(load=False) as h:
        alex, anna = h.alex, h.anna
        script_species(h)
        await h.load_household(only=[])
        await set_language(h, "anna", Language.uk)
        await h.services.users.touch_profile(alex.telegram_id, "🌿🪴🌱🍃🌵🌸🌼🌻" * 4)
        actor = await h.actor_of(alex)
        made = []
        for i in range(14):
            plant = await add_plant(
                h, long_name(i), "living_room", 0.5 + (i % 8) * 0.5, 1.0 + i // 8
            )
            made.append(
                await h.services.tasks.create(
                    SYSTEM,
                    NewOccurrence(
                        plant_id=plant,
                        kind=TaskKind.water,
                        origin=TaskOrigin.recurrence,
                        due_on=DAY1,
                        earliest_on=DAY1 - timedelta(days=7),
                        latest_on=DAY1,
                        idempotency_key=f"e2e:i1:{i}",
                    ),
                )
            )
        await h.advance_to(h.local(DAY1, 7, 30), exact=False)
        await h.advance_to(h.local(DAY1, 8, 0), exact=False)
        for occ in made:
            await h.services.tasks.claim(actor, occ.id)
        await h.settle()
        for member, claim in ((alex, "is on it"), (anna, "цим займається")):
            pages = await h.care_message_pages(member, DAY1)
            sizes = [utf16(p.text) for p in pages]
            assert len(pages) >= 4 and max(sizes) > 1000, sizes
            assert all(s <= MESSAGE_LIMIT for s in sizes), sizes
            assert sum(p.text.count(claim) for p in pages) == 14, claim
            today = await member.today()
            texts = [today]
            while any(b.text in ("Next →", "Далі →") for b in member.buttons(member.screen())):
                await member.tap(member.screen(), "→")
                texts.append(member.screen().text)
            assert len(texts) >= 2, [utf16(t) for t in texts]
            assert all(utf16(t) <= MESSAGE_LIMIT for t in texts), [utf16(t) for t in texts]
            assert all(utf16(t) > TEXT_BUDGET - 500 for t in texts[:-1]), [utf16(t) for t in texts]
        # the plant card with its photo: the caption is the card, limited to 1,024 units
        admin = await h.admin_actor()
        await h.services.photos.add(
            admin,
            made[0].plant_id,
            big_jpeg(800, 600, gps=False),
            source=PhotoSource.timeline,
            operation_id=OperationId("i1:photo"),
        )
        await anna.send_text("/home")
        await anna.tap(anna.screen(), "Рослини")
        await anna.tap(anna.screen(), "00")
        for _ in range(10):  # the first open of a plant asks its missing facts
            if not any(b.text == "Не зараз" for b in anna.buttons(anna.screen())):
                break
            await anna.tap(anna.screen(), "Не зараз")
        captions = [
            c.caption
            for c in h.session.calls
            if isinstance(c, SendPhoto | EditMessageCaption)
            and c.chat_id == anna.telegram_id
            and c.caption
        ] + [
            c.media.caption
            for c in h.session.calls
            if isinstance(c, EditMessageMedia) and c.chat_id == anna.telegram_id and c.media.caption
        ]
        assert captions and all(utf16(c) <= CAPTION_LIMIT for c in captions), [
            utf16(c) for c in captions
        ]
        assert any("Далі" in c for c in captions), captions[-1]
        assert not CYRILLIC.search("".join(sent_to(h, alex)).replace("Українська", ""))
        for member in (alex, anna):
            assert all(
                utf16(m.text) <= MESSAGE_LIMIT for m in h.session.messages(member.telegram_id)
            )

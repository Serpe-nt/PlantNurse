"""Scenario N (T1, T6): the messages stay consistent under edits.

Four plants with 38-character names that are mostly emoji, each with a due item, give a care message of
several pages. Everything is asserted on the recorded Telegram traffic and the database: items stay on the
page they were sent on, every page keeps editing as "done by" and claim lines arrive, a forced "message is too
long" falls back to the compact form, a message deleted in Telegram does not stop the others, Today, both
chats and the history agree, a navigation screen that is no longer the latest message is replaced (deleted
under 47 hours, stubbed after), and nothing sent is longer than Telegram allows.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from aiogram.methods import (
    EditMessageCaption,
    EditMessageMedia,
    EditMessageText,
    SendMessage,
    SendPhoto,
)

from plantnurse.bot.screens.today import TEXT_BUDGET
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    CareKind,
    HeightPreset,
    PhotoSource,
    TaskKind,
    TaskOrigin,
    TaskResponse,
)
from plantnurse.domain.ids import OperationId, PlantId
from plantnurse.domain.nudges import NudgeStore
from plantnurse.domain.services import CompletionInput, NewOccurrence, PlacementInput
from tests.e2e.harness import Harness
from tests.e2e.system.helpers_2 import (
    HarnessFactory,
    add_plant,
    big_jpeg,
    long_name,
    script_species,
    traffic_hash,
    utf16,
)
from tests.fakes.telegram import RecordedMessage, bad_request

DAY1 = date(2026, 12, 1)
ITEM = re.compile(r"^(\d+)\. ", re.MULTILINE)
MESSAGE_LIMIT, CAPTION_LIMIT = 4096, 1024
STUB = "Menu moved below."


def numbers(page: RecordedMessage) -> list[int]:
    return [int(n) for n in ITEM.findall(page.text)]


def line_of(page: RecordedMessage, number: int) -> str:
    return next(line for line in page.text.splitlines() if line.startswith(f"{number}. "))


def names_on(page: RecordedMessage, names: dict[int, str]) -> set[int]:
    """The plants (by ID) whose bold names are on a page."""
    return {pid for pid, name in names.items() if f"<b>{name}</b>" in page.text}


SCREEN_STARTS = (
    "🌿 <b>PlantNurse</b>",
    "📅 <b>Today</b>",
)  # Home and Today: the live navigation screens


def navigation(h: Harness, chat: int) -> list[RecordedMessage]:
    """The live navigation screens in a chat (not the care message pages, not a question)."""
    return [
        m
        for m in h.session.messages(chat)
        if m.from_bot and m.rows and m.text.startswith(SCREEN_STARTS)
    ]


async def test_consistency(e2e_factory: HarnessFactory) -> None:
    async with e2e_factory(load=False) as h:
        alex, anna = h.alex, h.anna
        script_species(h)
        await h.load_household(only=[])
        a_actor, b_actor, admin = (
            await h.actor_of(alex),
            await h.actor_of(anna),
            await h.admin_actor(),
        )
        tasks, store, inventory = (
            h.services.tasks,
            h.container.get(NudgeStore),
            h.services.inventory,
        )
        plants: list[PlantId] = []
        made = []
        for i in range(4):
            plants.append(await add_plant(h, long_name(i), "living_room", 0.5 + i * 0.5, 1.0))
            made.append(
                await tasks.create(
                    SYSTEM,
                    NewOccurrence(
                        plant_id=plants[i],
                        kind=TaskKind.water if i % 2 == 0 else TaskKind.rotate,
                        origin=TaskOrigin.recurrence,
                        due_on=DAY1,
                        earliest_on=DAY1 - timedelta(days=7),
                        latest_on=DAY1,
                        idempotency_key=f"e2e:n:{i}",
                    ),
                )
            )
        water_a, rotate_b, water_c, rotate_d = made
        names = {int(p): long_name(i) for i, p in enumerate(plants)}
        await h.advance_to(h.local(DAY1, 7, 30), exact=False)
        await h.advance_to(h.local(DAY1, 8, 0), exact=False)

        async def revision(plant: PlantId) -> int:
            return (await inventory.plant(plant)).care_state_revision

        # 1. Items stay on the page they were sent on; every page edits as "done by" and claims arrive -----
        first = {m.key: await h.care_message_pages(m) for m in (alex, anna)}
        assert len(first["alex"]) >= 2, "long names and reasons need several pages"
        assert [p.text for p in first["alex"]] == [
            p.text for p in first["anna"]
        ]  # one message, two chats
        every = [n for p in first["alex"] for n in numbers(p)]
        assert every == list(range(1, len(every) + 1))  # each item once, in order, none lost
        (nudge,) = await store.nudges_on(DAY1)
        pinned = {
            p.message_id: p for p in await store.pages(nudge.id) if p.chat_id == alex.telegram_id
        }
        for page in first["alex"]:  # what a page shows is what was pinned to it
            assert names_on(page, names) == {int(x) for x in pinned[page.message_id].plant_ids}
        where = {n: p.message_id for p in first["alex"] for n in numbers(p)}
        await tasks.complete(
            a_actor,
            rotate_b.id,
            await revision(plants[1]),
            CompletionInput(response=TaskResponse.done),
            operation_id=OperationId("n:rotate-b"),
        )
        await tasks.claim(b_actor, water_a.id)
        await h.settle()
        for member in (alex, anna):
            pages = await h.care_message_pages(member)
            assert [p.message_id for p in pages] == [p.message_id for p in first[member.key]]
            assert {n: p.message_id for p in pages for n in numbers(p)} == where  # no item moved
            text = "\n".join(p.text for p in pages)
            assert "done by Alex" in text and "Anna is on it" in text
            assert all(utf16(p.text) <= MESSAGE_LIMIT for p in pages)
        assert (await h.care_message_pages(alex))[0].text == (await h.care_message_pages(anna))[
            0
        ].text

        # 2. A forced "message is too long": that page re-renders compact, the other pages do not --------
        pages = await h.care_message_pages(anna)
        target = next(p for p in pages if names[int(plants[2])] in p.text and "💧" in p.text)
        h.session.script_error(
            EditMessageText,
            bad_request("Bad Request: message is too long"),
            chat_id=anna.telegram_id,
        )
        await tasks.claim(a_actor, water_c.id)  # one change: one re-render of that page
        await h.settle()
        compact = next(
            m for m in await h.care_message_pages(anna) if m.message_id == target.message_id
        )
        full = next(
            m for m in await h.care_message_pages(alex) if m.message_id == target.message_id
        )
        n_c = next(n for n in numbers(compact) if names[int(plants[2])] in line_of(compact, n))
        assert (
            line_of(compact, n_c) == f"{n_c}. {names[int(plants[2])]} - Alex is on it"
        )  # no mark, no bold
        assert line_of(full, n_c).startswith(
            f"{n_c}. 💧 <b>{names[int(plants[2])]}</b>"
        )  # Alex's copy is full
        assert "Alex is on it" in full.text
        assert any(
            "done by Alex at 08:00" in m.text for m in await h.care_message_pages(alex)
        )  # full lines keep the time
        assert "done by Alex at" not in compact.text  # the compact form drops the time as well
        rest = [m for m in await h.care_message_pages(anna) if m.message_id != target.message_id]
        alex_texts = {m.message_id: m.text for m in await h.care_message_pages(alex)}
        assert all(m.text == alex_texts[m.message_id] for m in rest)

        # 3. A message deleted in Telegram, a shelf-height change: Today, both chats and the history agree ---
        everyone = await h.care_message_pages(anna)
        gone = everyone[0]
        await h.container.bot.delete_message(anna.telegram_id, gone.message_id)
        await tasks.complete(
            a_actor,
            rotate_d.id,
            await revision(plants[3]),
            CompletionInput(response=TaskResponse.done),
            operation_id=OperationId("n:rotate-d"),
        )
        placement = (await inventory.placements(plants[0]))[-1]
        await inventory.place(
            admin,
            plants[0],
            PlacementInput(
                room_id=placement.room_id,
                x_m=placement.x_m,
                y_m=placement.y_m,
                height_preset=HeightPreset.shelf,
            ),
        )
        await h.settle()
        assert gone.message_id not in {
            m.message_id for m in h.session.messages(anna.telegram_id)
        }  # not re-sent
        alive = [m for m in await _pages_alive(h, anna, nudge.id, store)]
        assert [m.message_id for m in alive] == [
            p.message_id for p in everyone[1:]
        ]  # the others went on
        for page in alive:  # and they show what Alex's copies show
            assert page.text == h.alex.current_by_id(page.message_id).text
        assert "done by Alex" in "\n".join(p.text for p in alive)
        today_alex, today_anna = await alex.today(), await anna.today()
        assert today_alex == today_anna  # one Today for both
        for i in (1, 3):
            assert (
                f"Rotate · <b>{names[int(plants[i])]}</b>" not in today_alex
            )  # done: off the list
        assert f"Water · <b>{names[int(plants[0])]}</b>" in today_alex  # still to do, claimed
        for i in (1, 3):  # the history: one rotation each, by Alex, once
            entries = [
                e for e in await h.services.care.entries(plants[i]) if e.kind is CareKind.rotate
            ]
            assert len(entries) == 1 and entries[0].member_id == a_actor.member_id
        shelf = await inventory.placements(plants[0])
        assert [p.height_preset for p in shelf[-2:]] == [HeightPreset.table, HeightPreset.shelf]
        assert (
            shelf[-1].canopy_height_m > shelf[-2].canopy_height_m
        )  # the new height is on the record, the old kept

        # 4. A navigation screen that is no longer the latest message is replaced --------------------------
        await alex.send_text("/home")
        first_screen = alex.screen()
        assert first_screen.rows and len(navigation(h, alex.telegram_id)) == 1
        await alex.send_text("hello there")  # anything sent after it (the bot asks which plant)
        await alex.send_text("/home")
        assert first_screen.message_id not in {
            m.message_id for m in h.session.messages(alex.telegram_id)
        }
        (live,) = navigation(h, alex.telegram_id)  # one live screen
        assert (
            live.message_id > first_screen.message_id
            and alex.screen().message_id == live.message_id
        )
        h.clock.advance(
            timedelta(hours=50)
        )  # a screen older than 47 hours can no longer be deleted
        await alex.send_text("/today")
        stub = alex.current_by_id(live.message_id)
        assert stub.text == STUB and stub.rows == ()  # edited to a stub, no buttons
        (today_screen,) = navigation(h, alex.telegram_id)
        assert today_screen.message_id > live.message_id

        # 5. Nothing is longer than Telegram allows, and the bot's captions neither -------------------------
        photo = await h.services.photos.add(
            admin,
            plants[0],
            big_jpeg(800, 600, gps=False),
            source=PhotoSource.timeline,
            operation_id=OperationId("n:photo"),
        )
        assert photo.plant_id == plants[0]
        await alex.send_text("/home")
        await alex.tap(alex.screen(), "Plants")
        await alex.tap(alex.screen(), "00")  # the first plant: a question first
        await alex.tap(alex.screen(), "Not now")  # then its card, with its photo
        texts = [
            c.text
            for c in h.session.calls
            if isinstance(c, SendMessage | EditMessageText) and c.text
        ]
        captions = [
            c.caption
            for c in h.session.calls
            if isinstance(c, SendPhoto | EditMessageCaption) and c.caption
        ]
        captions += [
            c.media.caption
            for c in h.session.calls
            if isinstance(c, EditMessageMedia) and c.media.caption
        ]
        assert texts and all(utf16(t) <= MESSAGE_LIMIT for t in texts), max(utf16(t) for t in texts)
        assert captions and all(
            utf16(c) <= CAPTION_LIMIT for c in captions
        )  # the plant card's caption
        for member in (alex, anna):
            assert all(
                utf16(m.text) <= (CAPTION_LIMIT if m.photo else MESSAGE_LIMIT)
                for m in h.session.messages(member.telegram_id)
            )
        h.assert_callbacks_answered_once()
        h.assert_logs_clean_of_members()
        print("TRAFFIC N", traffic_hash(h))


async def _pages_alive(h: Harness, member, nudge_id, store):  # type: ignore[no-untyped-def]
    present = {m.message_id: m for m in h.session.messages(member.telegram_id)}
    return [
        present[p.message_id]
        for p in await store.pages(nudge_id)
        if p.chat_id == member.telegram_id and p.message_id in present
    ]


async def test_pages_near_the_limit(e2e_factory: HarnessFactory) -> None:
    """Fourteen water items with 38-character emoji names, all claimed by a member with a 64-unit emoji name.

    A care-message page is sized for each item's worst state (a done line and a claim line with 64-unit names
    on top of the open lines), so a real page stays well under 4,096 units by design: the best a real page
    reaches here is about 1,160. Today has no such reserve, and with this many items it comes to about 3,975
    units, so Today pages: a page ends at 30 item buttons or at TEXT_BUDGET (3,200 units), whichever comes first
    (bot-framework.md section 11), and Next walks the rest.
    """
    async with e2e_factory(load=False) as h:
        alex = h.alex
        script_species(h)
        await h.load_household(only=[])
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
                        idempotency_key=f"e2e:n2:{i}",
                    ),
                )
            )
        await h.advance_to(h.local(DAY1, 7, 30), exact=False)
        await h.advance_to(h.local(DAY1, 8, 0), exact=False)
        for occ in made:
            await h.services.tasks.claim(actor, occ.id)
        await h.settle()
        pages = await h.care_message_pages(alex)
        sizes = [utf16(p.text) for p in pages]
        assert len(pages) >= 4 and max(sizes) > 1000, sizes  # many pages, each well filled
        assert all(s <= MESSAGE_LIMIT for s in sizes)
        assert (
            sum(p.text.count("is on it") for p in pages) == 14
        )  # every claim shows, on its own page
        today = await alex.today()
        texts = [today]
        while any(b.text == "Next →" for b in alex.buttons(alex.screen())):
            await alex.tap(alex.screen(), "Next →")
            texts.append(alex.screen().text)
        assert len(texts) >= 2, [utf16(t) for t in texts]  # the 14 items do not fit one page
        assert all(utf16(t) <= MESSAGE_LIMIT for t in texts), [utf16(t) for t in texts]
        # An item entry (a line, a claim note with a 64-unit name) is well under 500 units, and a page ends
        # only when the next entry would pass TEXT_BUDGET, so every page but the last is within 500 of it.
        assert all(utf16(t) > TEXT_BUDGET - 500 for t in texts[:-1]), [utf16(t) for t in texts]
        for i in range(
            14
        ):  # every water item exactly once over the pages (a plant has other items too)
            assert sum(t.count(f"💧 Water · <b>{long_name(i)}</b>") for t in texts) == 1, (
                i,
                [utf16(t) for t in texts],
            )
        assert "more in Plants" not in "".join(texts)
        for member in (alex, h.anna):
            assert all(
                utf16(m.text) <= MESSAGE_LIMIT for m in h.session.messages(member.telegram_id)
            )
        print("TRAFFIC N2", traffic_hash(h))

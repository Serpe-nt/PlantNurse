"""QA round 5 regressions of the bot package (findings render-queue-1 .. people-1), recorded transport and harness."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import EditMessageCaption, EditMessageText, SendMessage, SendPhoto
from aiogram.types import Chat, Message, PhotoSize

from plantnurse.bot.flows.setup_city import DOWN_NOTICE
from plantnurse.bot.registry import registry_of
from plantnurse.bot.ui.callbacks import _base
from plantnurse.bot.ui.constants import STALE_BUTTON_LINE
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.config import DEFAULTS
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.bot_framework import PhotoRef, View
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import HeightSource, TaskKind, TaskOrigin, UrgentAlertKind
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import PlantId
from plantnurse.domain.nudges import FrostPayload, UrgentAlerts
from plantnurse.domain.services import NewOccurrence, NewPlant
from tests.e2e.care_nudges.helpers_2 import jump_to, open_items, seed_healthy, world
from tests.e2e.care_nudges.test_b_balcony import DAY1, balcony
from tests.e2e.harness import Harness, start_harness

Factory = Callable[..., AbstractAsyncContextManager[Harness]]
CHAT = 42


# -- render-queue-1: a text edit of a photo message is a caption edit, limited to 1,024 units ----------


class _Bot:
    def __init__(self) -> None:
        self.calls: list[object] = []

    async def __call__(self, method: object, request_timeout: object = None) -> object:
        self.calls.append(method)
        now = datetime.now(UTC)
        chat = Chat(id=CHAT, type="private")
        if isinstance(method, SendPhoto):
            photo = [PhotoSize(file_id="f", file_unique_id="u", width=1, height=1)]
            return Message(message_id=10, date=now, chat=chat, photo=photo)
        if isinstance(method, SendMessage):
            return Message(message_id=11, date=now, chat=chat)
        if isinstance(method, EditMessageCaption) and len(method.caption or "") > 1024:
            raise TelegramBadRequest(method=method, message="message caption is too long")
        return True


class _Store:
    async def read_record(self, chat_id: int, kind: str) -> None:
        return None

    async def write_record(self, chat_id: int, kind: str, data: object) -> None:
        return None


class _Settings:
    tg_button_styles = False


class _Clock:
    def now(self) -> datetime:
        return datetime.now(UTC)

    async def sleep_until(self, at: datetime) -> None:
        await asyncio.sleep(max(0.0, (at - self.now()).total_seconds()))

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


async def test_caption_edit_is_checked_against_the_caption_limit() -> None:
    bot = _Bot()
    out = TelegramOut(bot, _Clock(), _Settings(), _Store())  # type: ignore[arg-type]
    await out.send(CHAT, View(text="photo line", photo=PhotoRef(file_id="f")))
    with pytest.raises(ValidationFailed):
        out.edit(CHAT, 10, View(text="a" * 1500), was_photo=True)
    assert not [c for c in bot.calls if isinstance(c, EditMessageCaption)]
    # within the caption limit it is sent; the same text on a text message is not a caption
    assert await out.edit(CHAT, 10, View(text="a" * 1000), was_photo=True) is not None
    msg = await out.send(CHAT, View(text="plain"))
    await out.edit(CHAT, msg.message_id or 0, View(text="b" * 1500), was_photo=False)
    assert [len(c.text or "") for c in bot.calls if isinstance(c, EditMessageText)] == [1500]


# -- rooms-windows-1: after a refused name the next typed text is the name -----------------------------


async def test_a_refused_room_name_is_asked_again_as_typed_text(tmp_path: Path) -> None:
    async with start_harness(tmp_path) as h:
        m = h.alex
        await m.send_text("/home")
        await m.tap(m.screen(), "Rooms")
        await m.tap(m.screen(), "Add room")
        await m.tap(m.screen(), "Type another name")
        await m.send_text("x" * 60)
        # QA8: the name is checked the moment it is typed, before any type or size question
        assert "too long" in m.screen().text, m.screen().text
        assert "Indoor room" not in "".join(b.text for b in m.buttons(m.screen()))
        await m.send_text("Kitchen two")  # straight away, no button first
        await m.tap(m.screen(), "🛋 Indoor room")
        n = [b for b in m.buttons(m.screen()) if b.text.startswith("N ·")]
        await m.tap(m.screen(), n[0].text)
        await m.tap(m.screen(), "Small")
        await m.tap(m.screen(), "Open sky")
        assert "Kitchen two is ready" in m.screen().text, m.screen().text


# -- weather-1: the outage notice offers only what the screen has ---------------------------------------


def test_the_city_outage_notice_offers_no_skip() -> None:
    assert "skip" not in DOWN_NOTICE.lower()
    assert "cancel" in DOWN_NOTICE.lower()  # the one button the city screen has


# -- occurrences-1: "snoozed to" only while the day is still ahead --------------------------------------

DAY2, DAY3, DAY4 = date(2026, 12, 2), date(2026, 12, 3), date(2026, 12, 4)


async def _morning(h: Harness, day: date) -> None:
    await jump_to(h, h.local(day, 5, 59))
    await h.advance_to(h.local(day, 8, 5))


@pytest.mark.parametrize("later", [DAY3, DAY4])
async def test_a_snoozed_item_on_or_after_its_day_does_not_say_snoozed(
    e2e_factory: Factory, later: date
) -> None:
    async with world(e2e_factory, ["monstera", "calathea"]) as h:
        await seed_healthy(h, "monstera")
        await h.advance_by(timedelta(hours=1))
        (watering,) = await open_items(h, "monstera", TaskKind.water)
        await _morning(h, DAY2)
        page = (await h.care_message_pages(h.alex, DAY2))[0]
        await h.alex.tap_item(page, "Monstera", "water")
        await h.alex.tap(page, "Snooze to tomorrow")
        assert "snoozed to Thu 3 Dec" in h.alex.text_of(page)  # still ahead: the line is right
        await _morning(h, later)
        assert (await h.services.tasks.get(watering.id)).snoozed_until == DAY3
        pages = await h.care_message_pages(h.alex, later)
        text = "\n".join(h.alex.text_of(p) for p in pages)
        assert "Monstera" in text and "snoozed to" not in text, text


# -- photos-1: an outage is not "the photo was unclear" ---------------------------------------------------


async def test_an_unavailable_comparison_says_it_could_not_compare(tmp_path: Path) -> None:
    async with start_harness(tmp_path) as h:
        alex = h.alex
        today = h.local(0).date()
        await h.services.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=PlantId(h.ids["monstera"]),
                kind=TaskKind.photo_request,
                origin=TaskOrigin.photo_request,
                due_on=today,
                earliest_on=today,
                latest_on=today,
                idempotency_key="qa5:photo",
            ),
        )
        await h.advance_to(h.local(0, 8, 0))
        pages = await h.care_message_pages(alex)
        page = next(p for p in pages if "photo" in alex.text_of(p).lower())
        await alex.tap_item(page, "Monstera", "photo")
        await alex.tap(page, "Send photo")
        await alex.send_photo()  # first photo: nothing to compare with
        await alex.tap(page, "Retake")
        h.ai.unavailable()
        await alex.send_photo()
        text = alex.text_of(page)
        assert "could not tell from this photo" not in text, text
        assert "could not compare it just now" in text, text
        assert "Retake" in [b.text for b in alex.buttons(page)] or any(
            "Retake" in b.text for b in alex.buttons(page)
        )


# -- urgent-alerts-1: never "-0 °C" ------------------------------------------------------------------------


async def test_a_frost_minimum_just_below_zero_reads_zero(e2e_factory: Factory) -> None:
    async with e2e_factory(load=False) as h:
        ids = await balcony(h)
        await h.container.get(UrgentAlerts).raise_alert(
            "frost:qa5",
            UrgentAlertKind.frost,
            (PlantId(ids["basil"]),),
            FrostPayload(
                forecast_min_c=-0.4, species_min_c=10.0, first_cold_hour=h.local(DAY1, 23, 0)
            ),
        )
        await h.advance_by(timedelta(seconds=DEFAULTS.tick_seconds))
        texts = [m.text for m in h.alex.received() if "Frost warning" in m.text]
        assert texts and "down to 0 °C" in texts[0] and "-0" not in texts[0], texts


# -- plant-card-1: an archived plant's card offers nothing that is then refused ---------------------------


async def test_an_archived_plants_card_hides_check_soil_and_diagnose(tmp_path: Path) -> None:
    async with start_harness(tmp_path) as h:
        anna = h.anna
        await anna.send_text("/start")
        await anna.tap(anna.screen(), "Plants")
        pl = anna.screen()
        await anna.tap(pl, next(b.text for b in anna.buttons(pl) if "Basil" in b.text))
        card = anna.screen()
        before = [b.text for b in anna.buttons(card)]
        assert "👆 Check soil" in before and "🩺 Diagnose" in before
        await h.services.inventory.archive(await h.admin_actor(), PlantId(h.ids["basil"]))
        await anna.tap(card, "Light")
        await anna.tap(anna.screen(), "Back")
        after = [b.text for b in anna.buttons(anna.screen())]
        assert "👆 Check soil" not in after and "🩺 Diagnose" not in after, after
        assert "📝 Log care" not in after


# -- inventory-1: a move keeps an unentered height an estimate ----------------------------------------------


async def test_moving_a_plant_keeps_its_default_height(e2e_factory: Factory) -> None:
    async with e2e_factory(load=False) as h:
        await h.load_household(only=["monstera"])
        admin, inv = await h.admin_actor(), h.services.inventory
        rooms = await inv.rooms()
        plant = await inv.create_plant(admin, NewPlant(room_id=rooms[0].id, nickname="Probe"))
        before = await inv.placement_at(plant.id, h.clock.now())
        assert before is not None and before.height_source is HeightSource.default
        alex = h.alex
        await alex.send_text("/start")
        await alex.tap(alex.screen(), "Plants")
        pl = alex.screen()
        await alex.tap(pl, next(b.text for b in alex.buttons(pl) if "Probe" in b.text))
        for _ in range(10):  # the first open of a new plant asks its missing facts
            if not any(b.text == "Not now" for b in alex.buttons(alex.screen())):
                break
            await alex.tap(alex.screen(), "Not now")
        await alex.tap(alex.screen(), "Edit")
        await alex.tap(alex.screen(), "Move to another room")
        await alex.tap(alex.screen(), rooms[1].name)
        after = await inv.placement_at(plant.id, h.clock.now())
        assert after is not None and after.room_id == rooms[1].id
        assert after.height_source is HeightSource.default
        assert after.canopy_height_m == before.canopy_height_m


# -- add-plant-1: a very long typed name is turned back, not an error --------------------------------------


async def test_a_pathologically_long_species_name_is_refused_kindly(tmp_path: Path) -> None:
    async with start_harness(tmp_path) as h:
        m = h.alex
        await m.send_text("/add")
        await m.tap(m.screen(), "📝 Add without a photo")
        await m.send_text("🌿" * 2040)
        text = m.screen().text
        assert "Something went wrong" not in text and "shorter name" in text, text[:200]
        await m.send_text("Monstera")  # the flow is still waiting for a name
        assert "Where does Monstera live" in m.screen().text


# -- today-1: every due item stays reachable ---------------------------------------------------------------


async def test_today_pages_its_due_items(tmp_path: Path) -> None:
    async with start_harness(tmp_path) as h:
        day = h.local(1).date()
        plants = await h.services.inventory.plants()
        for p in plants:
            for kind in list(TaskKind)[:6]:
                await h.services.tasks.create(
                    SYSTEM,
                    NewOccurrence(
                        plant_id=p.id,
                        kind=kind,
                        origin=TaskOrigin.recurrence,
                        due_on=day,
                        earliest_on=day - timedelta(days=1),
                        latest_on=day,
                        idempotency_key=f"qa5:t:{int(p.id)}:{kind.value}",
                    ),
                )
        await h.advance_to(h.local(1, 9, 0))
        await h.settle()
        m = h.alex
        await m.send_text("/today")
        buttons = 0
        for _ in range(20):
            screen = m.screen()
            assert "Open Plants to see them" not in screen.text
            items = [b.text for b in m.buttons(screen) if "·" in b.text and b.callback_data]
            buttons += len(items)
            assert len(items) <= 30
            nxt = [b for b in m.buttons(screen) if b.text.startswith("Next")]
            if not nxt:
                break
            await m.tap(screen, "Next →")
        else:
            raise AssertionError("never reached the last page")
        due = [o for o in await h.services.tasks.due_on(day) if o.on_today_list(day)]
        assert len(due) > 30
        assert buttons == len(due)  # every due item had a button on some page


# -- home-nav-1 / web-today-1: Upcoming looks ahead only -----------------------------------------------------


async def test_upcoming_repeats_nothing_from_the_due_list(e2e: Harness) -> None:
    """The demo household has plants due today that are also in every later care day's plant list."""
    a = e2e.alex
    await a.send_text("/start")
    await a.tap(a.screen(), "📅 Today")
    text = a.screen().text
    due, _, upcoming = text.partition("<b>Upcoming</b>")
    assert upcoming, text
    due_names = {
        ln.rsplit("<b>", 1)[1].split("</b>")[0]
        for ln in due.splitlines()
        if "·" in ln and "<b>" in ln
    }
    assert len(due_names) >= 5  # the fixture really has due plants
    listed = {ln[2:].split(":", 1)[0] for ln in upcoming.splitlines() if ln.startswith("• ")}
    assert listed and not (due_names & listed), (due_names & listed, text)
    # the next care day is after today, and counts only plants that are not already listed above
    up = await e2e.container.get(Engine).upcoming(e2e.local(0).date())
    names = {int(p.id): p.nickname for p in await e2e.services.inventory.plants()}
    day = next(d for d in up.days if d.day > e2e.local(0).date() and d.is_care_day)
    fresh = [p for p in day.plant_ids if names[int(p)] not in due_names]
    assert len(fresh) < len(day.plant_ids)  # some plants of that day are due today
    head = next(ln for ln in upcoming.splitlines() if ln.startswith("Next care day"))
    assert f"· {len(fresh)} plant" in head and head.startswith(
        "Next care day: " + day.day.strftime("%a ").replace(" 0", " ")
    ), (head, len(fresh))


# -- callback-data-1: an id too large for any row is a stale button, not an error ---------------------------


def _id_field(annotation: object) -> bool:
    base = _base(annotation)
    return base is int


async def test_a_forged_huge_id_in_any_registered_callback_is_a_stale_button(
    e2e: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    m = e2e.alex
    await m.send_text("/start")
    caplog.set_level(logging.ERROR)
    factories = [
        f
        for f in registry_of(e2e.container).entries("callbacks")
        if any(_id_field(i.annotation) for i in f.model_fields.values())
    ]
    assert len(factories) >= 20
    failed: list[str] = []
    for factory in factories:
        prefix = factory.__prefix__
        values = [
            "9" * 22 if _id_field(i.annotation) else "0" for i in factory.model_fields.values()
        ]
        data = ":".join([prefix, *values])
        await m.tap_data(m.screen(), data)
        if STALE_BUTTON_LINE not in m.screen().text:
            failed.append(prefix)
    assert not failed, failed
    assert not [r for r in caplog.records if r.getMessage() == "update failed"]


@pytest.mark.parametrize(
    "data", ["cgo:cc:99999999999999999999999999", "pwt:10000000000000000000000:1:0"]
)
async def test_a_forged_huge_id_is_a_stale_button(
    e2e: Harness, caplog: pytest.LogCaptureFixture, data: str
) -> None:
    m = e2e.alex
    await m.send_text("/start")
    caplog.set_level(logging.ERROR)
    await m.tap_data(m.screen(), data)
    assert STALE_BUTTON_LINE in m.screen().text, m.screen().text
    assert not [r for r in caplog.records if r.getMessage() == "update failed"]


# -- people-1: the admin gets their Telegram name -----------------------------------------------------------


async def test_the_admin_is_shown_by_their_telegram_name(tmp_path: Path) -> None:
    async with start_harness(tmp_path, load=False) as h:
        alex = h.alex
        await alex.send_text("/home")
        await alex.tap(alex.screen(), "Settings")
        await alex.tap(alex.screen(), "Members")
        assert "Alex (you)" in alex.screen().text, alex.screen().text

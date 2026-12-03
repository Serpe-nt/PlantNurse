"""A test sub-package: registers every slot kind the framework offers, with no change to the framework."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

from aiogram import F, Router
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery, Message

from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotExtensions,
    Button,
    CardAction,
    ChecklistEntry,
    HomeMenuEntry,
    NoParams,
    PhotoBatch,
    PhotoFallbackEntry,
    PhotoRef,
    RoomAction,
    RoomParams,
    Screen,
    ScreenContext,
    StartPayloadEntry,
    TextFallbackEntry,
    TodayAction,
    TodayAnnotationsEntry,
    View,
)
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.services import Occurrence, Plant

EVENTS: list[tuple[str, str]] = []
ANNOTATION: list[str] = ["Anna is on it"]  # what the Today annotation says
DIRECT_ON: list[bool] = [False]  # when set, photos go straight to the router handler


class TCb(CallbackData, prefix="tcb"):
    plant_id: PlantId


class PhotoScreen(Screen[NoParams]):
    name = "tphoto"
    code = "tph"
    params_model = NoParams

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        return View(text="photo screen", photo=PhotoRef(file_id="file-photo-1"))


class TextScreen(Screen[NoParams]):
    name = "ttext"
    code = "ttx"
    params_model = NoParams

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        return View(text="text screen", rows=((Button(label="Go", callback_data="zzz:1"),),))


class LongCaptionScreen(Screen[NoParams]):
    name = "tlong"
    code = "tlg"
    params_model = NoParams

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        return View(text="x" * 1100, photo=PhotoRef(file_id="file-photo-2"))


class RoomToolScreen(Screen[RoomParams]):
    name = "troom"
    code = "trm"
    params_model = RoomParams

    async def render(self, ctx: ScreenContext, params: RoomParams) -> View:
        return View(text=f"room tool {params.room_id}")


class AdminScreen(Screen[NoParams]):
    name = "tadminonly"
    code = "tad"
    params_model = NoParams
    admin_only = True

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        EVENTS.append(("admin_render", ""))
        return View(text="admin screen")


async def _lines(ctx: ScreenContext) -> tuple[str, ...]:
    return ("Setup step missing: test",)


async def _annotate(
    ctx: ScreenContext, occurrences: tuple[Occurrence, ...]
) -> Mapping[OccurrenceId, str]:
    return {o.id: ANNOTATION[0] for o in occurrences}


async def _on_payload(message: Message, *, start_arg: str, actor: Actor, **data: Any) -> None:
    EVENTS.append(("payload", start_arg))
    out: TelegramOut = data["out"]
    await out.send(message.chat.id, View(text="payload handled"), persist=False)


async def _text_late(message: Message, **data: Any) -> bool:
    EVENTS.append(("text_fallback_20", message.text or ""))
    return False


async def _text_early(message: Message, **data: Any) -> bool:
    EVENTS.append(("text_fallback_10", message.text or ""))
    return message.text == "claim me"


async def _photo_fallback(batch: PhotoBatch, **data: Any) -> bool:
    EVENTS.append(("batch", str(len(batch.messages))))
    return True


def register_bot(ext: BotExtensions) -> None:
    router = Router(name="tpkg")

    @router.message(F.text.startswith("slow"))
    async def slow(message: Message) -> None:
        EVENTS.append(("start", message.text or ""))
        await asyncio.sleep(0.01)
        EVENTS.append(("end", message.text or ""))

    @router.message(F.text.startswith("boom"))
    async def boom(message: Message) -> None:
        raise RuntimeError("boom")

    @router.message(lambda m: DIRECT_ON[0] and bool(m.photo))
    async def direct(message: Message) -> None:
        EVENTS.append(("direct", str(message.message_id)))

    @router.message(F.text == "ping")
    async def ping(message: Message, out: TelegramOut) -> None:
        await out.send(message.chat.id, View(text="pong"))

    @router.callback_query(TCb.filter())
    async def archive(
        query: CallbackQuery, callback_data: TCb, actor: Actor, nav: Navigator, **data: Any
    ) -> None:
        EVENTS.append(("archive_attempt", str(callback_data.plant_id)))
        await data["deps"].inventory.archive(actor, callback_data.plant_id)
        await nav.refresh()

    ext.routers.add(router)
    ext.callbacks.add(TCb)
    for screen in (
        PhotoScreen(),
        TextScreen(),
        LongCaptionScreen(),
        AdminScreen(),
        RoomToolScreen(),
    ):
        ext.screens.add(screen)
    ext.home_menu.add(HomeMenuEntry(key="tphoto", label="Photo screen", screen="tphoto", order=100))
    ext.home_menu.add(HomeMenuEntry(key="ttext", label="Text screen", screen="ttext", order=101))
    ext.home_menu.add(HomeMenuEntry(key="tlong", label="Long caption", screen="tlong", order=102))
    ext.home_menu.add(
        HomeMenuEntry(
            key="tadmin", label="Admin only", screen="tadminonly", order=110, admin_only=True
        )
    )
    ext.home_checklist.add(ChecklistEntry(key="tcheck", order=5, lines=_lines))
    ext.today_annotations.add(TodayAnnotationsEntry(key="tnote", order=1, annotate=_annotate))
    ext.card_actions.add(
        CardAction(
            key="tarchive",
            label="Archive (admin)",
            order=100,
            callback=lambda plant: TCb(plant_id=plant.id).pack(),
            visible=lambda ctx, plant: ctx.actor.is_admin,
        )
    )
    ext.card_actions.add(
        CardAction(
            key="tnote",
            label="Everyone action",
            order=101,
            callback=lambda plant: TCb(plant_id=plant.id).pack(),
        )
    )
    ext.text_fallbacks.add(TextFallbackEntry(key="tlate", priority=20, handle=_text_late))
    ext.text_fallbacks.add(TextFallbackEntry(key="tearly", priority=10, handle=_text_early))
    ext.photo_fallbacks.add(PhotoFallbackEntry(key="tphotos", priority=10, handle=_photo_fallback))
    ext.room_actions.add(RoomAction(key="troom", label="Room tool", order=1, screen="troom"))
    ext.today_actions.add(TodayAction(key="ttoday", label="Today tool", order=1, screen="ttext"))
    ext.start_payload.add(StartPayloadEntry(prefix="tst_", handler=_on_payload))


__all__ = ["EVENTS", "Plant"]

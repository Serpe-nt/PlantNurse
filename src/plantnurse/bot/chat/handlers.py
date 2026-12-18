"""Callback handlers of the chat sub-package: Ask, Leave, picks, Save to notes, suggestions, photos."""

from __future__ import annotations

import logging
from typing import Any

from aiogram import Router
from aiogram.exceptions import TelegramAPIError
from aiogram.methods import EditMessageReplyMarkup
from aiogram.types import CallbackQuery

from plantnurse.bot.chat.callbacks import (
    AskCb,
    GeneralCb,
    LeaveCb,
    PageCb,
    PhotoCb,
    PickCb,
    SaveCb,
    SugCb,
)
from plantnurse.bot.chat.copy import COPY
from plantnurse.bot.chat.photos import on_photo_choice
from plantnurse.bot.chat.routing import active_plant, answer_about, pick_plants, pick_view
from plantnurse.bot.chat.store import ChatStore
from plantnurse.bot.chat.suggestions import (
    apply_suggestion,
    can_confirm,
    cut_note,
    phrase,
    suggestion_view,
)
from plantnurse.bot.ui.copy import line
from plantnurse.bot.ui.keyboard import to_markup
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.bot.ui.text import esc
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import BotDeps, Button, ScreenContext, View
from plantnurse.domain.enums import Language
from plantnurse.domain.errors import (
    Conflict,
    NotFound,
    PermissionDenied,
    Refused,
    ValidationFailed,
)
from plantnurse.domain.ids import ChatMessageId, PlantId, SuggestionId

logger = logging.getLogger(__name__)


def header_view(plant_name: str, plant_id: PlantId, lang: Language = Language.en) -> View:
    return View(
        text=COPY.t(lang, "line.header", name=esc(plant_name)),
        rows=(
            (
                Button(
                    label=COPY.t(lang, "label.leave"),
                    callback_data=LeaveCb(plant_id=plant_id).pack(),
                ),
            ),
        ),
    )


async def set_buttons(
    out: TelegramOut, deps: BotDeps, chat_id: int, message_id: int, row: tuple[Button, ...]
) -> None:
    """Replace the keyboard of one message (its text stays)."""
    markup = to_markup((row,), styles=deps.settings.tg_button_styles)
    try:
        await out.call(
            chat_id,
            EditMessageReplyMarkup(chat_id=chat_id, message_id=message_id, reply_markup=markup),
        )
    except (
        TelegramAPIError
    ) as exc:  # "not modified" and a vanished message both leave nothing to do
        logger.info("keyboard not changed", extra={"error_type": type(exc).__name__})


def build_router(store: ChatStore) -> Router:
    router = Router(name="chat")

    @router.callback_query(AskCb.filter())
    async def on_ask(
        query: CallbackQuery,
        callback_data: AskCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        out: TelegramOut,
        nav: Navigator,
    ) -> None:
        assert actor.member_id is not None
        try:
            plant = await deps.inventory.plant(callback_data.plant_id)
        except NotFound:
            plant = None
        if plant is None or plant.archived_at is not None:
            await nav.refresh(notice=line(ctx.lang, "gone"))
            return
        await store.set_active(actor.member_id, plant.id)
        await out.send(query.from_user.id, header_view(plant.nickname, plant.id, ctx.lang))

    @router.callback_query(LeaveCb.filter())
    async def on_leave(
        query: CallbackQuery,
        callback_data: LeaveCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        out: TelegramOut,
    ) -> None:
        assert actor.member_id is not None and query.message is not None
        if await store.active(actor.member_id) == callback_data.plant_id:
            await store.clear_active(actor.member_id)  # an old header never clears a newer choice
        waiting_photo = await store.photo(actor.member_id)
        if waiting_photo and waiting_photo.get("plant_id") == int(callback_data.plant_id):
            await store.clear_photo(
                actor.member_id
            )  # a question about the photo ends with the chat
        try:
            name = (await deps.inventory.plant(callback_data.plant_id)).nickname
        except NotFound:
            name = COPY.t(ctx.lang, "word.plant")
        await out.edit(
            query.from_user.id,
            query.message.message_id,
            View(text=COPY.t(ctx.lang, "line.left", name=esc(name))),
        )

    async def waiting(
        query: CallbackQuery, actor: Actor, out: TelegramOut, lang: Language
    ) -> dict[str, Any] | None:
        """The question this pick list belongs to; an old list is retired and None returned."""
        assert actor.member_id is not None and query.message is not None
        pending = await store.pending(actor.member_id)
        # an id of 0: the list was posted but Telegram never said where, so any tap on a list is its own
        if pending is None or pending.get("message_id") not in (0, query.message.message_id):
            await out.edit(
                query.from_user.id,
                query.message.message_id,
                View(text=COPY.t(lang, "line.stale_pick")),
            )
            return None
        return pending

    @router.callback_query(PickCb.filter())
    async def on_pick(
        query: CallbackQuery,
        callback_data: PickCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        out: TelegramOut,
    ) -> None:
        pending = await waiting(query, actor, out, ctx.lang)
        if pending is None or query.message is None or actor.member_id is None:
            return
        chat_id = query.from_user.id
        await store.clear_pending(actor.member_id)
        await out.delete(chat_id, query.message.message_id)
        await answer_about(
            deps=deps, out=out, store=store, actor=actor, chat_id=chat_id,
            plant_id=callback_data.plant_id, text=str(pending["text"]), lang=ctx.lang,
        )  # fmt: skip

    @router.callback_query(GeneralCb.filter())
    async def on_general(
        query: CallbackQuery, actor: Actor, ctx: ScreenContext, deps: BotDeps, out: TelegramOut
    ) -> None:
        pending = await waiting(query, actor, out, ctx.lang)
        if pending is None or query.message is None or actor.member_id is None:
            return
        chat_id = query.from_user.id
        await store.clear_pending(actor.member_id)
        await out.delete(chat_id, query.message.message_id)
        await answer_about(
            deps=deps, out=out, store=store, actor=actor, chat_id=chat_id,
            plant_id=None, text=str(pending["text"]), lang=ctx.lang,
        )  # fmt: skip

    @router.callback_query(PageCb.filter())
    async def on_page(
        query: CallbackQuery,
        callback_data: PageCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        out: TelegramOut,
    ) -> None:
        pending = await waiting(query, actor, out, ctx.lang)
        if pending is None or query.message is None:
            return
        plants = await pick_plants(deps, pending["candidates"])
        view = pick_view(
            plants, callback_data.page, general=bool(pending["general"]), lang=ctx.lang
        )
        await out.edit(query.from_user.id, query.message.message_id, view)

    @router.callback_query(SaveCb.filter())
    async def on_save(
        query: CallbackQuery,
        callback_data: SaveCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        out: TelegramOut,
    ) -> None:
        assert query.message is not None
        try:
            text = await deps.chat.answer_text(ChatMessageId(callback_data.answer_id), actor)
            await deps.notes.add(actor, callback_data.plant_id, cut_note(text), source="chat")
            label = COPY.t(ctx.lang, "label.saved")
        except (NotFound, PermissionDenied, ValidationFailed):
            label = COPY.t(ctx.lang, "label.not_saved")
        done = Button(label=label, callback_data="cnp")
        await set_buttons(out, deps, query.from_user.id, query.message.message_id, (done,))

    @router.callback_query(SugCb.filter())
    async def on_suggestion(
        query: CallbackQuery,
        callback_data: SugCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        out: TelegramOut,
    ) -> None:
        assert query.message is not None and actor.member_id is not None
        lang = ctx.lang
        chat_id, message_id = query.from_user.id, query.message.message_id
        waiting_now = {
            int(s.suggestion_id): s for s in await deps.chat.pending_suggestions(actor.member_id)
        }
        s = waiting_now.get(callback_data.suggestion_id)
        if s is None:
            await out.edit(chat_id, message_id, View(text=COPY.t(lang, "line.suggestion_done")))
            return
        sid = SuggestionId(callback_data.suggestion_id)
        if callback_data.act == "d":
            await deps.chat.resolve_suggestion(sid, False, actor)
            dismissed = COPY.t(lang, "sug.dismissed", phrase=esc(phrase(s, lang)))
            await out.edit(chat_id, message_id, View(text=dismissed))
            return
        problem: str | None = None
        if not await can_confirm(deps, actor, s):
            problem = COPY.t(lang, "line.admin_only")
        else:
            try:
                await apply_suggestion(deps, actor, s)
            except PermissionDenied:
                problem = COPY.t(lang, "line.admin_only")
            except (ValidationFailed, Conflict, NotFound, Refused):
                problem = COPY.t(lang, "line.suggestion_failed")
        if problem is not None:
            view = await suggestion_view(deps, actor, s, lang)
            asked = COPY.t(lang, "sug.update", phrase=esc(phrase(s, lang)))
            await out.edit(
                chat_id,
                message_id,
                View(text=f"{asked}\n{problem}", rows=(view.rows[0][-1:],)),
            )
            return
        await deps.chat.resolve_suggestion(sid, True, actor)
        updated = COPY.t(lang, "sug.updated", phrase=esc(phrase(s, lang)))
        await out.edit(chat_id, message_id, View(text=updated))

    @router.callback_query(PhotoCb.filter())
    async def on_photo(
        query: CallbackQuery,
        callback_data: PhotoCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        out: TelegramOut,
        nav: Navigator,
    ) -> None:
        await on_photo_choice(
            query,
            callback_data,
            actor=actor,
            lang=ctx.lang,
            deps=deps,
            out=out,
            nav=nav,
            store=store,
        )

    return router


__all__ = ["active_plant", "build_router", "cut_note", "header_view"]

"""Routing a text to a plant: the reply context, the Router's outcomes and the plant pick lists."""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Sequence
from typing import Any

from aiogram.types import Message

from plantnurse.bot.chat.callbacks import GeneralCb, PageCb, PickCb
from plantnurse.bot.chat.copy import COPY
from plantnurse.bot.chat.store import ChatStore, is_fresh
from plantnurse.bot.chat.turn import TurnTarget, about_line, serve_turn
from plantnurse.bot.ui.copy import line
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.bot.ui.paging import page_row, paginate
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import (
    Ask,
    MappedReply,
    Pick,
    Resolved,
    RouteRequest,
    UnmappedReply,
)
from plantnurse.domain.bot_framework import BotDeps, Button, ScreenContext, View
from plantnurse.domain.enums import Language
from plantnurse.domain.errors import NotFound
from plantnurse.domain.ids import AttachmentId, MemberId, PlantId
from plantnurse.domain.services import Plant

logger = logging.getLogger(__name__)


async def active_plant(store: ChatStore, deps: BotDeps, member_id: MemberId) -> Plant | None:
    """The member's active plant, or None (a plant that is gone or archived is forgotten)."""
    plant_id = await store.active(member_id)
    if plant_id is None:
        return None
    try:
        plant = await deps.inventory.plant(plant_id)
    except NotFound:
        plant = None
    if plant is None or plant.archived_at is not None:
        await store.clear_active(member_id)
        return None
    return plant


async def reply_context(
    deps: BotDeps, chat_id: int, message: Message
) -> MappedReply | UnmappedReply | None:
    """What the replied-to message is about: MessageMap's plant, else the plants a care message showed."""
    replied = message.reply_to_message
    if replied is None:
        return None
    mapped = await deps.message_map.lookup(chat_id, replied.message_id)
    if mapped is not None:
        return MappedReply(kind="mapped", plant_id=mapped)
    page = await deps.nudge_store.page_at(chat_id, replied.message_id)
    return UnmappedReply(kind="unmapped", shown_plant_ids=page.plant_ids if page else ())


async def answer_about(
    *,
    deps: BotDeps,
    out: TelegramOut,
    store: ChatStore,
    actor: Actor,
    chat_id: int,
    plant_id: PlantId | None,
    text: str,
    lang: Language,
    attachment_id: AttachmentId | None = None,
) -> None:
    """Serve one turn about a plant (named when it is not the active one) or the general assistant."""
    assert actor.member_id is not None
    target = TurnTarget(None)
    if plant_id is not None:
        try:
            plant = await deps.inventory.plant(plant_id)
        except NotFound:
            await out.send(chat_id, View(text=line(lang, "gone")))
            return
        if (
            plant.archived_at is not None
        ):  # a stale pick, photo or reply: an archived plant is not asked about
            await out.send(chat_id, View(text=line(lang, "gone")))
            return
        active = await store.active(actor.member_id)
        named = about_line(plant.nickname, lang) if plant.id != active else None
        target = TurnTarget(plant.id, named)
    served = await serve_turn(
        deps=deps,
        out=out,
        actor=actor,
        chat_id=chat_id,
        target=target,
        text=text,
        lang=lang,
        attachment_id=attachment_id,
    )
    if not served and plant_id is not None and await store.active(actor.member_id) == plant_id:
        # only a plant that is gone or archived is forgotten; a vanished photo is not the plant's fault
        await active_plant(store, deps, actor.member_id)


def pick_view(plants: Sequence[Plant], page: int, *, general: bool, lang: Language) -> View:
    """Tap-to-pick list, eight a page; `general` adds the way out to the general assistant."""
    shown = paginate(plants, page)
    rows: list[tuple[Button, ...]] = [
        (Button(label=p.nickname, callback_data=PickCb(plant_id=p.id).pack()),) for p in shown.items
    ]
    nav = page_row(shown, lambda n: PageCb(page=n).pack(), lang)
    if nav:
        rows.append(nav)
    if general:
        rows.append(
            (Button(label=COPY.t(lang, "label.general"), callback_data=GeneralCb().pack()),)
        )
    return View(text=COPY.t(lang, "line.pick"), rows=tuple(rows))


async def pick_plants(deps: BotDeps, candidates: Sequence[int] | None) -> list[Plant]:
    """The plants of a pick list: the candidates in order, or the whole roster."""
    if candidates is None:
        return list(await deps.inventory.plants())
    found: list[Plant] = []
    for plant_id in candidates:
        try:
            plant = await deps.inventory.plant(PlantId(plant_id))
        except NotFound:
            continue
        if plant.archived_at is None:
            found.append(plant)
    return found


async def offer_pick(
    *,
    deps: BotDeps,
    out: TelegramOut,
    store: ChatStore,
    member_id: MemberId,
    chat_id: int,
    text: str,
    candidates: Sequence[int] | None,
    general: bool,
    lang: Language,
) -> None:
    """Show the pick list and keep the question until a plant is chosen."""
    plants = await pick_plants(deps, candidates)
    sent = await out.send(chat_id, pick_view(plants, 0, general=general, lang=lang))
    await store.set_pending(
        member_id,
        {
            "text": text,
            "candidates": None if candidates is None else list(candidates),
            "general": general,
            "message_id": sent.message_id or 0,
        },
    )


def text_fallback(store: ChatStore) -> Any:
    """The text fallback entry (priority 10): every text outside a flow goes to the Router."""

    async def handle(
        message: Message, *, actor: Actor, ctx: ScreenContext, deps: BotDeps, out: TelegramOut
    ) -> bool:
        lang = ctx.lang
        text = message.text or ""
        if actor.member_id is None or not text.strip() or text.startswith("/"):
            return False
        member, chat_id = actor.member_id, message.chat.id
        stash = await store.photo(member)
        if stash and stash.get("awaiting") and is_fresh(stash, deps.clock.now()):
            await store.clear_photo(member)  # the text is the question about the photo
            plant_id = PlantId(int(stash["plant_id"]))
            attachment_id: AttachmentId | None = None
            with contextlib.suppress(NotFound):  # a deleted photo: the question still stands
                photo = await deps.photos.attachment(AttachmentId(int(stash["attachment_id"])))
                attachment_id = photo.id
            await answer_about(
                deps=deps,
                out=out,
                store=store,
                actor=actor,
                chat_id=chat_id,
                plant_id=plant_id,
                text=text,
                lang=lang,
                attachment_id=attachment_id,
            )
            return True
        active = await active_plant(store, deps, member)
        outcome = await deps.plant_router.route(
            RouteRequest(
                member_id=member,
                text=text,
                active_plant_id=active.id if active else None,
                reply=await reply_context(deps, chat_id, message),
            )
        )
        if isinstance(outcome, Resolved):
            await answer_about(
                deps=deps,
                out=out,
                store=store,
                actor=actor,
                chat_id=chat_id,
                plant_id=outcome.plant_id,
                text=text,
                lang=lang,
            )
        elif isinstance(outcome, Pick | Ask):
            await offer_pick(
                deps=deps,
                out=out,
                store=store,
                member_id=member,
                chat_id=chat_id,
                text=text,
                candidates=outcome.candidates if isinstance(outcome, Pick) else None,
                general=isinstance(outcome, Ask),
                lang=lang,
            )
        else:  # General: the general assistant, not mapped to a plant
            await answer_about(
                deps=deps,
                out=out,
                store=store,
                actor=actor,
                chat_id=chat_id,
                plant_id=None,
                text=text,
                lang=lang,
            )
        return True

    return handle

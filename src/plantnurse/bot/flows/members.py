"""Members and invites (admin): the member list, invite links, pending invites and removing a member.

Removal itself is the Users service's; the bot's part is on the member_removed event: clear that member's
flow storage, end their chat sessions and stub every keyboard message in their chat.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from enum import StrEnum
from typing import Final
from zoneinfo import ZoneInfo

from aiogram import Router
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery

from plantnurse.bot.container import BotRuntime
from plantnurse.bot.flows.copy import COPY
from plantnurse.bot.flows.setup_common import cancel_button
from plantnurse.bot.registry import registry_of
from plantnurse.bot.screens import grid
from plantnurse.bot.storage import clear_chat
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.links import start_link
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import fmt_time
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    BotExtensions,
    Button,
    ButtonIntent,
    NoParams,
    Screen,
    ScreenContext,
    ScreenParams,
    View,
)
from plantnurse.domain.enums import Language, Role
from plantnurse.domain.errors import NotFound, Refused, ValidationFailed
from plantnurse.domain.events import MemberRemovedEvent
from plantnurse.domain.ids import InviteId, MemberId
from plantnurse.i18n import fmt_date

logger = logging.getLogger(__name__)

INVITE_PREFIX: Final = "inv_"  # the start payload of an invite link (bot-framework.md section 6.3)
INVITE_LINE: Final = COPY.t(
    Language.en, "members.invite_line"
)  # English; screens draw it per reader
REMOVED_STUB: Final = COPY.t(Language.en, "members.removed_stub")
DONE_PREFIX: Final = "member_removed_done:"  # package_state key prefix, one per handled event
MAX_PENDING_SHOWN: Final = 8  # a keyboard holds at most 100 buttons; eight invites is plenty
ROLE_WORD: Final = {r: COPY.t(Language.en, f"members.role.{r.value}") for r in Role}  # English


class RemoveStep(StrEnum):
    confirm = "confirm"
    chats = "chats"


class MemberRemoveParams(ScreenParams):
    member_id: int
    step: RemoveStep = RemoveStep.confirm


class InviteNew(CallbackData, prefix="fiv"):
    """Ask the Users service for a new invite and send its link."""


class InviteRevoke(CallbackData, prefix="fir"):
    invite_id: int


class MemberRemoveDo(CallbackData, prefix="fmd"):
    member_id: int
    purge: bool  # also delete that member's chat transcripts and summaries


class MembersScreen(Screen[NoParams]):
    name = "members"
    code = "fm"
    params_model = NoParams
    admin_only = True

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        reg = registry_of(self._c)
        users = ctx.deps.users
        zone = await ctx.deps.household.time_zone()
        lang = ctx.lang
        lines = [COPY.t(lang, "members.title")]
        removable: list[Button] = []
        for m in await users.members():
            lines.append(
                COPY.t(
                    lang,
                    "members.row",
                    name=esc(m.display_name),
                    you=COPY.t(lang, "members.you") if m.id == ctx.actor.member_id else "",
                    role=COPY.t(lang, f"members.role.{m.role.value}"),
                )
            )
            if m.id != ctx.actor.member_id:  # nobody is offered Remove for themselves
                removable.append(
                    screen_button(
                        reg,
                        COPY.t(lang, "members.remove", name=m.display_name),
                        "member_remove",
                        MemberRemoveParams(member_id=m.id),
                        intent=ButtonIntent.destructive,
                    )
                )
        pending = await users.pending_invites(ctx.actor)
        if pending:
            lines.append(COPY.t(lang, "members.waiting"))
        revoke: list[Button] = []
        for invite in pending[:MAX_PENDING_SHOWN]:
            when = invite.expires_at.astimezone(ZoneInfo(zone))
            stamp = COPY.t(
                lang,
                "members.stamp",
                date=fmt_date(lang, when.date()),
                time=fmt_time(invite.expires_at, zone),
            )
            lines.append(COPY.t(lang, "members.invite_row", stamp=stamp))
            revoke.append(
                Button(
                    label=COPY.t(lang, "members.revoke", stamp=stamp),
                    intent=ButtonIntent.destructive,
                    callback_data=InviteRevoke(invite_id=invite.id).pack(),
                )
            )
        if len(pending) > MAX_PENDING_SHOWN:
            lines.append(COPY.t(lang, "members.more", n=len(pending) - MAX_PENDING_SHOWN))
        invite_button = Button(
            label=COPY.t(lang, "members.invite"),
            intent=ButtonIntent.main,
            callback_data=InviteNew().pack(),
        )
        rows = ((invite_button,), *((b,) for b in revoke), *grid(removable, 1))
        return View(text="\n".join(lines), rows=rows)


class MemberRemoveScreen(Screen[MemberRemoveParams]):
    name = "member_remove"
    code = "fmr"
    params_model = MemberRemoveParams
    admin_only = True

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: MemberRemoveParams) -> View:
        reg = registry_of(self._c)
        member = await ctx.deps.users.member(MemberId(params.member_id))
        lang = ctx.lang
        name = esc(member.display_name)
        if member.id == ctx.actor.member_id or member.removed_at is not None:
            what = COPY.t(lang, "members.self" if member.removed_at is None else "members.already")
            return View(text=f"👥 {what}", rows=((cancel_button(lang),),), back=False)
        if params.step is RemoveStep.confirm:
            text = COPY.t(lang, "members.confirm", name=name)
            go = screen_button(
                reg,
                COPY.t(lang, "members.remove", name=member.display_name),
                "member_remove",
                MemberRemoveParams(member_id=params.member_id, step=RemoveStep.chats),
                intent=ButtonIntent.destructive,
            )
            return View(text=text, rows=((go,), (cancel_button(lang),)), back=False)
        text = COPY.t(lang, "members.chats", name=name)
        rows = (
            (
                Button(
                    label=COPY.t(lang, "members.delete_chats"),
                    intent=ButtonIntent.destructive,
                    callback_data=MemberRemoveDo(member_id=params.member_id, purge=True).pack(),
                ),
            ),
            (
                Button(
                    label=COPY.t(lang, "members.keep_chats"),
                    callback_data=MemberRemoveDo(member_id=params.member_id, purge=False).pack(),
                ),
            ),
            (cancel_button(lang),),
        )
        return View(text=text, rows=rows, back=False)


def removed_subscriber(container: Container) -> Callable[[MemberRemovedEvent], Awaitable[None]]:
    """bot.flows.member_removed: tolerant of a repeat (every step ends in the same state)."""

    state = container.state_for("bot")
    done_key = f"{DONE_PREFIX}{{}}"

    async def handle(event: MemberRemovedEvent) -> None:
        marker = None if event.event_id is None else done_key.format(event.event_id)
        if marker is not None:
            async with container.db.session() as session:
                if await state.get(session, marker) is not None:
                    return  # this delivery was handled before
        rt = container.get(BotRuntime)
        chat_id = event.telegram_user_id
        stubs = await rt.out.keyboard_messages(chat_id)  # the out record survives clear_chat
        await clear_chat(container, chat_id, event.member_id)
        try:
            await rt.deps().chat.end_member_sessions(event.member_id, event.purge_conversations)
        except NotFound:
            logger.info("member unknown to chat", extra={"member_id": int(event.member_id)})
        try:
            language = (await rt.deps().users.member(event.member_id)).language
        except NotFound:
            language = Language.en
        gone = View(text=COPY.t(language, "members.removed_stub"), rows=(), back=False)
        for record in stubs:  # queued, not awaited: the render queue coalesces and paces them
            rt.out.edit(chat_id, record.message_id, gone, was_photo=record.photo)
        if marker is not None:  # keyed by the event, not the member: a person can be removed again
            async with container.db.transaction() as session:
                await state.set(session, marker, {"member_id": int(event.member_id)})

    return handle


def register(ext: BotExtensions) -> None:
    router = Router(name="flows_members")
    container = ext.container

    @router.callback_query(InviteNew.filter())
    async def on_invite(
        query: CallbackQuery,
        nav: Navigator,
        out: TelegramOut,
        actor: Actor,
        deps: BotDeps,
        ctx: ScreenContext,
    ) -> None:
        lang = ctx.lang
        invite = await deps.users.create_invite(actor)
        try:
            link = start_link(deps.settings, f"{INVITE_PREFIX}{invite.code}")
        except ValidationFailed:  # a code outside the start-parameter grammar is never shown
            await nav.refresh(notice=COPY.t(lang, "members.link_bad"))
            return
        text = COPY.t(
            lang,
            "members.invite_text",
            link=esc(link),
            line=COPY.t(lang, "members.invite_line"),
        )
        copy = Button(label=COPY.t(lang, "members.copy"), intent=ButtonIntent.main, copy_text=link)
        await out.send(ctx.chat_id, View(text=text, rows=((copy,),), back=False))
        await nav.refresh()

    @router.callback_query(InviteRevoke.filter())
    async def on_revoke(
        query: CallbackQuery,
        callback_data: InviteRevoke,
        nav: Navigator,
        actor: Actor,
        deps: BotDeps,
        ctx: ScreenContext,
    ) -> None:
        try:
            await deps.users.revoke_invite(actor, InviteId(callback_data.invite_id))
        except Refused:
            await nav.refresh(notice=COPY.t(ctx.lang, "members.invite_gone"))
            return
        await nav.refresh(notice=COPY.t(ctx.lang, "members.revoked"))

    @router.callback_query(MemberRemoveDo.filter())
    async def on_remove(
        query: CallbackQuery,
        callback_data: MemberRemoveDo,
        nav: Navigator,
        actor: Actor,
        deps: BotDeps,
        ctx: ScreenContext,
    ) -> None:
        member = await deps.users.member(MemberId(callback_data.member_id))
        try:
            await deps.users.remove_member(
                actor, member.id, purge_conversations=callback_data.purge
            )
        except Refused as exc:
            note = COPY.t(ctx.lang, "members.self" if exc.code == "self" else "members.already")
            await nav.back(notice=note)
            return
        await nav.back(notice=COPY.t(ctx.lang, "members.removed", name=member.display_name))

    ext.routers.add(router)
    for factory in (InviteNew, InviteRevoke, MemberRemoveDo):
        ext.callbacks.add(factory)
    ext.screens.add(MembersScreen(container))
    ext.screens.add(MemberRemoveScreen(container))
    container.events.subscribe(
        MemberRemovedEvent, "bot.flows.member_removed", removed_subscriber(container)
    )

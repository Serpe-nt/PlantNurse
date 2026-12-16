"""The core routers (commands, core callbacks, fallbacks) and the startup hook.

The foundation owns the Bot, the Dispatcher and the polling loop (app.md section 5); this module only adds
handlers to the dispatcher and one startup hook (bot-framework.md section 1).
"""

from __future__ import annotations

import inspect
import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import TYPE_CHECKING, Any

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.methods import DeleteMyCommands, SetChatMenuButton, SetMyCommands
from aiogram.types import (
    BotCommand,
    BotCommandScopeAllPrivateChats,
    BotCommandScopeChat,
    CallbackQuery,
    ChatMemberUpdated,
    MenuButtonDefault,
    MenuButtonWebApp,
    Message,
    WebAppInfo,
)

from plantnurse.bot.container import BotRuntime
from plantnurse.bot.middlewares.actor import start_argument
from plantnurse.bot.ui.albums import AlbumCollector
from plantnurse.bot.ui.callbacks import BACK_DATA, NOOP_DATA, unpack_screen_params
from plantnurse.bot.ui.copy import COPY, line
from plantnurse.bot.ui.links import app_url
from plantnurse.bot.ui.nav import Navigator
from plantnurse.domain.bot_framework import BOT_COMMANDS, NoParams, PhotoBatch, ScreenContext
from plantnurse.domain.enums import Language
from plantnurse.domain.errors import NotFound
from plantnurse.domain.events import PlantPurgedEvent

if TYPE_CHECKING:
    from plantnurse.container import Container

logger = logging.getLogger(__name__)
HANDLER_KEYS = ("actor", "ctx", "deps", "nav", "out", "albums", "state")
COMMAND_SCREENS = {"home": "home", "today": "today", "add": "add_plant", "help": "help"}


def call_with_data(
    fn: Callable[..., Awaitable[Any]], *args: Any, data: Mapping[str, Any], **kwargs: Any
) -> Awaitable[Any]:
    """Call a slot handler with the handler data it declares (everything when it takes **kwargs)."""
    params = inspect.signature(fn).parameters
    wants_all = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    extra = {k: data[k] for k in HANDLER_KEYS if k in data and (wants_all or k in params)}
    return fn(*args, **extra, **kwargs)


async def _open_or_home(nav: Navigator, name: str, lang: Language) -> None:
    if nav.has_screen(name):
        await nav.open(name)
    else:
        await nav.home(notice=line(lang, "unavailable"))


def _is_photo(message: Message) -> bool:
    document = message.document
    return bool(message.photo) or (
        document is not None and (document.mime_type or "").startswith("image/")
    )


def core_router(rt: BotRuntime) -> Router:
    """Commands and the core callback forms (included first)."""
    router = Router(name="core")

    @router.message(Command("start"))
    async def on_start(message: Message, nav: Navigator, state: FSMContext, **data: Any) -> None:
        arg = start_argument(message.text)
        if arg is not None:
            for entry in rt.registry.entries("start_payload"):
                if arg.startswith(entry.prefix):
                    logger.info("start payload", extra={"prefix": entry.prefix})
                    await call_with_data(
                        entry.handler,
                        message,
                        data={**data, "nav": nav, "state": state},
                        start_arg=arg[len(entry.prefix) :],
                    )
                    return
        await state.clear()
        resolver = rt.registry.single("start_screen")
        ref = None
        if resolver is not None:
            try:
                ref = await resolver(data["ctx"])
            except Exception as exc:
                logger.error("start screen failed", extra={"error_type": type(exc).__name__})
        if ref is not None and nav.has_screen(ref.name):
            await nav.open(ref.name, ref.params)
        else:
            await nav.open("home")

    @router.message(Command(*COMMAND_SCREENS))
    async def on_command(
        message: Message, nav: Navigator, state: FSMContext, ctx: ScreenContext
    ) -> None:
        text = (message.text or "").lstrip("/").split(maxsplit=1)[0].split("@", 1)[0]
        await state.clear()
        await _open_or_home(nav, COMMAND_SCREENS[text], ctx.lang)

    @router.callback_query(F.data.startswith("cgo:"))
    async def on_open(query: CallbackQuery, nav: Navigator, ctx: ScreenContext) -> None:
        parts = (query.data or "").split(":")
        screen = rt.registry.screen_by_code(parts[1]) if len(parts) > 1 else None
        if screen is None:
            if rt.settings.env in ("dev", "test"):
                raise NotFound(entity="screen", id=parts[1] if len(parts) > 1 else "")
            await nav.refresh(notice=line(ctx.lang, "stale_button"))
            return
        try:
            params = unpack_screen_params(screen.params_model, parts[2:])
        except ValueError:
            await nav.refresh(notice=line(ctx.lang, "stale_button"))
            return
        await nav.open(screen.name, params)

    @router.callback_query(F.data == BACK_DATA)
    async def on_back(query: CallbackQuery, nav: Navigator) -> None:
        await nav.back()

    @router.callback_query(F.data.startswith("cun:"))
    async def on_unavailable(query: CallbackQuery, nav: Navigator) -> None:
        if query.message is not None:
            await nav.unavailable((query.data or "").split(":", 1)[1], query.message.message_id)

    @router.callback_query(F.data == NOOP_DATA)
    async def on_noop(query: CallbackQuery) -> None:
        return None

    @router.my_chat_member()
    async def on_my_chat_member(update: ChatMemberUpdated) -> None:
        return None  # a member blocked or unblocked the bot: nothing to do (groups never get here)

    return router


def fallback_router(rt: BotRuntime) -> Router:
    """What nothing else took (included last): stale buttons, loose text and loose photos."""
    router = Router(name="fallback")

    @router.callback_query()
    async def on_stale(query: CallbackQuery, nav: Navigator, ctx: ScreenContext) -> None:
        await nav.refresh(notice=line(ctx.lang, "stale_button"))

    @router.message(_is_photo)
    async def on_photo(
        message: Message,
        nav: Navigator,
        state: FSMContext,
        albums: AlbumCollector,
        ctx: ScreenContext,
        **data: Any,
    ) -> None:
        batch: PhotoBatch | None = await albums.collect(message)
        if batch is None:  # another part of the same album answers for all of it
            return
        if await state.get_state() is not None:
            await nav.refresh(notice=line(ctx.lang, "flow_hint"))
            return
        for entry in rt.registry.entries("photo_fallbacks"):
            if await call_with_data(
                entry.handle,
                batch,
                data={**data, "ctx": ctx, "nav": nav, "state": state, "albums": albums},
            ):
                return
        await nav.refresh(notice=line(ctx.lang, "photo_pointer"))

    @router.message(F.text)
    async def on_text(
        message: Message, nav: Navigator, state: FSMContext, ctx: ScreenContext, **data: Any
    ) -> None:
        if await state.get_state() is not None:
            await nav.refresh(notice=line(ctx.lang, "flow_hint"))
            return
        for entry in rt.registry.entries("text_fallbacks"):
            if await call_with_data(
                entry.handle, message, data={**data, "ctx": ctx, "nav": nav, "state": state}
            ):
                return
        await nav.open("home")

    return router


def commands_in(lang: Language) -> list[BotCommand]:
    """The command list in one language; English is the contract's own constant."""
    return [
        BotCommand(command=c.command, description=COPY.t(lang, f"cmd.{c.command}"))
        for c in BOT_COMMANDS
    ]


async def apply_member_menu(rt: BotRuntime, chat_id: int, lang: Language) -> None:
    """Set one member's private-chat commands and menu button in their language (i18n.md section 6.2).

    Bot API: setMyCommands with BotCommandScopeChat and setChatMenuButton with chat_id both work in a
    private chat. English drops the chat's own list and button, so the bot-wide English ones show.
    A failure is logged and never stops the language change.
    """
    if rt.settings.telegram_offline:
        return
    english = lang is Language.en
    scope = BotCommandScopeChat(chat_id=chat_id)
    try:
        if english:
            await rt.out.call(chat_id, DeleteMyCommands(scope=scope))
        else:
            await rt.out.call(chat_id, SetMyCommands(commands=commands_in(lang), scope=scope))
    except Exception as exc:  # the menu is a convenience; the language is already saved
        logger.error("member commands failed", extra={"error_type": type(exc).__name__})
    url = app_url(rt.settings)
    if url is None:
        return
    # its own try: a failed command call must not leave the old language's button in the chat
    try:
        button = (
            MenuButtonDefault()
            if english
            else MenuButtonWebApp(text=COPY.t(lang, "menu.button"), web_app=WebAppInfo(url=url))
        )
        await rt.out.call(chat_id, SetChatMenuButton(chat_id=chat_id, menu_button=button))
    except Exception as exc:
        logger.error("member menu button failed", extra={"error_type": type(exc).__name__})


def startup_hook(container: Container) -> Callable[[], Awaitable[None]]:
    """The command list for private chats and, with a Mini App URL, the menu button (section 1.3).

    Every member's chat then gets its language's list and button (English drops the chat's own).
    """

    async def hook() -> None:
        if container.settings.telegram_offline:
            return
        commands = [BotCommand(command=c.command, description=c.description) for c in BOT_COMMANDS]
        try:
            await container.bot(
                SetMyCommands(commands=commands, scope=BotCommandScopeAllPrivateChats())
            )
        except Exception as exc:
            logger.error("setMyCommands failed", extra={"error_type": type(exc).__name__})
        url = app_url(container.settings)
        if url is not None:
            try:
                await container.bot(
                    SetChatMenuButton(
                        menu_button=MenuButtonWebApp(text="Open app", web_app=WebAppInfo(url=url))
                    )
                )
            except Exception as exc:
                logger.error("setChatMenuButton failed", extra={"error_type": type(exc).__name__})
        try:
            rt = container.get(BotRuntime)
            members = await rt.deps().users.members()
        except Exception as exc:
            logger.error("members not read", extra={"error_type": type(exc).__name__})
            return
        for member in members:  # English too: a failed switch back to English is repaired here
            await apply_member_menu(rt, member.telegram_user_id, member.language)

    return hook


def purge_subscriber(container: Container) -> Callable[[PlantPurgedEvent], Awaitable[None]]:
    """bot.core.plant_purged: forget the card's first-open key and every active plant that names it."""

    async def handle(event: PlantPurgedEvent) -> None:
        handle_ = container.state_for("bot")
        plant_id = int(event.plant_id)
        active = await handle_.list("active_plant:")
        stale = [
            key
            for key, value in active.items()
            if isinstance(value, dict) and value.get("plant_id") == plant_id
        ]
        async with container.db.transaction() as session:
            await handle_.delete(session, f"card_opened:{plant_id}")
            for key in stale:
                await handle_.delete(session, key)

    return handle


__all__ = [
    "NoParams",
    "apply_member_menu",
    "core_router",
    "fallback_router",
    "purge_subscriber",
    "startup_hook",
]

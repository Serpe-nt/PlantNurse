"""Language (every member): pick English or Ukrainian; the bot then draws this member's screens in it."""

from __future__ import annotations

from aiogram import Router
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery

from plantnurse.bot.container import BotRuntime
from plantnurse.bot.flows.copy import COPY
from plantnurse.bot.ui.nav import Navigator
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    BotExtensions,
    Button,
    ButtonIntent,
    NoParams,
    Screen,
    ScreenContext,
    View,
)
from plantnurse.domain.enums import Language
from plantnurse.domain.errors import PermissionDenied

LANGUAGES = (Language.en, Language.uk)  # the pick order; each is named in its own language


class LangSet(CallbackData, prefix="flg"):
    """Set the tapping member's own language."""

    lang: Language


def language_line(lang: Language) -> str:
    """'Language: English' / 'Мова: Українська', for the screens that lead to the picker."""
    return COPY.t(lang, "lang.current", name=COPY.t(lang, f"lang.name.{lang.value}"))


class LanguageScreen(Screen[NoParams]):
    name = "language"
    code = "fl"
    params_model = NoParams

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        if ctx.actor.member_id is None:
            raise PermissionDenied("language", ctx.actor.kind)
        lang = ctx.lang
        rows = tuple(
            (
                Button(
                    label=f"{'✓ ' if option is lang else ''}{COPY.t(lang, f'lang.name.{option.value}')}",
                    intent=ButtonIntent.main if option is lang else ButtonIntent.neutral,
                    callback_data=LangSet(lang=option).pack(),
                ),
            )
            for option in LANGUAGES
        )
        text = f"{COPY.t(lang, 'lang.title')}\n{language_line(lang)}\n{COPY.t(lang, 'lang.pick')}"
        return View(text=text, rows=rows)


def register(ext: BotExtensions) -> None:
    router = Router(name="flows_language")
    container = ext.container

    @router.callback_query(LangSet.filter())
    async def on_set(
        query: CallbackQuery,
        callback_data: LangSet,
        nav: Navigator,
        actor: Actor,
        deps: BotDeps,
    ) -> None:
        from plantnurse.bot.runner import apply_member_menu  # the runner imports the registry

        if actor.member_id is None:
            raise PermissionDenied("set_language", actor.kind)
        new = callback_data.lang
        await deps.users.set_language(actor, new)
        await apply_member_menu(container.get(BotRuntime), query.from_user.id, new)
        await nav.back(notice=COPY.t(new, "lang.saved", name=COPY.t(new, f"lang.name.{new.value}")))

    ext.routers.add(router)
    ext.callbacks.add(LangSet)
    ext.screens.add(LanguageScreen())

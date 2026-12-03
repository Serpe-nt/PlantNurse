"""My nudges (every member): the member's own two switches."""

from __future__ import annotations

from enum import StrEnum
from typing import Final

from aiogram import Router
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery

from plantnurse.bot.ui.nav import Navigator
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    BotExtensions,
    Button,
    ButtonIntent,
    HomeMenuEntry,
    NoParams,
    Screen,
    ScreenContext,
    View,
)
from plantnurse.domain.errors import PermissionDenied

NUDGE_LINE: Final = "The bot writes only when something needs doing."


class Switch(StrEnum):
    care = "care"
    alerts = "alerts"


class NudgeSet(CallbackData, prefix="fnv"):
    """Set one of the tapping member's own switches to a given value."""

    which: Switch
    on: bool


def _word(on: bool) -> str:
    return "on" if on else "off"


class MyNudgesScreen(Screen[NoParams]):
    name = "my_nudges"
    code = "fn"
    params_model = NoParams

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        if ctx.actor.member_id is None:
            raise PermissionDenied("my_nudges", ctx.actor.kind)
        member = await ctx.deps.users.member(ctx.actor.member_id)
        text = (
            "🔔 <b>My nudges</b>\n"
            f"{NUDGE_LINE}\n\n"
            f"Care messages: <b>{_word(member.care_messages_on)}</b>\n"
            "Covers care messages, evening reminders and the quiet-week note.\n\n"
            f"Urgent alerts: <b>{_word(member.urgent_alerts_on)}</b>\n"
            "Frost, heat and the like."
        )
        care_on, alerts_on = member.care_messages_on, member.urgent_alerts_on
        rows = (
            (
                Button(
                    label=f"{'🔕 Turn off' if care_on else '🔔 Turn on'} care messages",
                    intent=ButtonIntent.neutral if care_on else ButtonIntent.main,
                    callback_data=NudgeSet(which=Switch.care, on=not care_on).pack(),
                ),
            ),
            (
                Button(
                    label=f"{'🔕 Turn off' if alerts_on else '🔔 Turn on'} urgent alerts",
                    intent=ButtonIntent.neutral if alerts_on else ButtonIntent.main,
                    callback_data=NudgeSet(which=Switch.alerts, on=not alerts_on).pack(),
                ),
            ),
        )
        return View(text=text, rows=rows)


def register(ext: BotExtensions) -> None:
    router = Router(name="flows_my_nudges")

    @router.callback_query(NudgeSet.filter())
    async def on_set(
        query: CallbackQuery,
        callback_data: NudgeSet,
        nav: Navigator,
        actor: Actor,
        deps: BotDeps,
    ) -> None:
        if actor.member_id is None:
            raise PermissionDenied("set_switches", actor.kind)
        await deps.users.set_switches(
            actor,
            actor.member_id,
            care_messages=callback_data.on if callback_data.which is Switch.care else None,
            urgent_alerts=callback_data.on if callback_data.which is Switch.alerts else None,
        )
        await nav.refresh()

    ext.routers.add(router)
    ext.callbacks.add(NudgeSet)
    ext.screens.add(MyNudgesScreen(ext.container))
    ext.home_menu.add(
        HomeMenuEntry(key="my_nudges", label="🔔 My nudges", screen="my_nudges", order=70)
    )

"""Settings, Spend alert (admin): the monthly amount after which the admin is told. Off by default."""

from __future__ import annotations

from decimal import Decimal

from aiogram import Router
from aiogram.types import CallbackQuery

from plantnurse.bot.insights.callbacks import SpendCb, SpendChoice
from plantnurse.bot.insights.constants import NOT_ALLOWED_LINE, SPEND_PRESETS
from plantnurse.bot.ui.nav import Navigator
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
    SettingsSection,
    View,
)
from plantnurse.domain.services import SettingsUpdate

CHOICES = {
    SpendChoice.d5: SPEND_PRESETS[0],
    SpendChoice.d10: SPEND_PRESETS[1],
    SpendChoice.d20: SPEND_PRESETS[2],
    SpendChoice.d50: SPEND_PRESETS[3],
}


class SpendScreen(Screen[NoParams]):
    name = "spend_alert"
    code = "ik"
    params_model = NoParams
    admin_only = True

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        deps = ctx.deps
        settings = await deps.household.settings()
        current = settings.spend_soft_threshold_usd
        spent = await deps.ledger.month_to_date_spend(await deps.household.time_zone())
        lines = [
            "💸 <b>Spend alert</b>",
            "I tell you once when this month's AI cost passes the amount you pick.",
            f"Now: {'off' if current is None else f'${current:.0f} a month'}",
            f"This month so far: ${spent.cost_micros / 1_000_000:.2f}",
        ]
        buttons = [
            Button(
                label=f"{'✓ ' if current == Decimal(CHOICES[c]) else ''}${CHOICES[c]} a month",
                callback_data=SpendCb(choice=c).pack(),
            )
            for c in CHOICES
        ]
        off = Button(
            label=f"{'✓ ' if current is None else ''}Off",
            intent=ButtonIntent.neutral,
            callback_data=SpendCb(choice=SpendChoice.off).pack(),
        )
        return View(text="\n".join(lines), rows=(tuple(buttons[:2]), tuple(buttons[2:]), (off,)))


def build_router() -> Router:
    router = Router(name="insights_spend")

    @router.callback_query(SpendCb.filter())
    async def on_spend(
        query: CallbackQuery, callback_data: SpendCb, actor: Actor, deps: BotDeps, nav: Navigator
    ) -> None:
        if not actor.is_admin:  # a button this member never saw
            await nav.refresh(notice=NOT_ALLOWED_LINE)
            return
        amount = (
            None
            if callback_data.choice is SpendChoice.off
            else Decimal(CHOICES[callback_data.choice])
        )
        await deps.household.update_settings(actor, SettingsUpdate(spend_soft_threshold_usd=amount))
        await nav.refresh(notice="Saved.")

    return router


def register(ext: BotExtensions) -> None:
    ext.screens.add(SpendScreen(ext.container))
    ext.callbacks.add(SpendCb)
    ext.routers.add(build_router())
    ext.settings_sections.add(
        SettingsSection(key="spend", label="💸 Spend alert", order=75, screen="spend_alert")
    )

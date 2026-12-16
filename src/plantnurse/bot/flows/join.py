"""Joining by invite link (/start inv_<code>) and the three-screen welcome tour."""

from __future__ import annotations

import logging
from enum import StrEnum
from typing import Final

from aiogram.types import Message

from plantnurse.bot.flows.copy import COPY
from plantnurse.bot.flows.members import INVITE_PREFIX
from plantnurse.bot.insights.help import tour_view
from plantnurse.bot.registry import registry_of
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.copy import COPY as UI
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.bot.ui.text import esc
from plantnurse.container import Container
from plantnurse.domain import limits
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    BotExtensions,
    Button,
    ButtonIntent,
    Screen,
    ScreenContext,
    ScreenParams,
    StartPayloadEntry,
    View,
)
from plantnurse.domain.enums import ActorKind, Language
from plantnurse.domain.errors import Refused

logger = logging.getLogger(__name__)

REFUSAL: Final = COPY.t(Language.en, "join.refusal")  # English: a stranger has no language yet


class TourStep(StrEnum):
    what = "what"
    care = "care"
    nudges = "nudges"


class TourParams(ScreenParams):
    step: TourStep = TourStep.what


class WelcomeTourScreen(Screen[TourParams]):
    name = "welcome_tour"
    code = "fw"
    params_model = TourParams

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: TourParams) -> View:
        """The three tour screens are the Help tour's (insights), with the joining member's buttons."""
        reg = registry_of(self._c)
        lang = ctx.lang
        steps = list(TourStep)
        index = steps.index(params.step)
        rows: tuple[tuple[Button, ...], ...]
        if index < len(steps) - 1:
            nxt = screen_button(
                reg,
                UI.t(lang, "nav.next"),
                "welcome_tour",
                TourParams(step=steps[index + 1]),
                intent=ButtonIntent.main,
            )
            rows = ((nxt,),)
        else:
            rows = (
                (screen_button(reg, COPY.t(lang, "join.nudges"), "my_nudges"),),
                (screen_button(reg, COPY.t(lang, "join.home"), "home", intent=ButtonIntent.main),),
            )
        return await tour_view(ctx.deps, index, rows, back=False, lang=lang)


def register(ext: BotExtensions) -> None:
    async def on_invite(
        message: Message,
        *,
        start_arg: str,
        actor: Actor,
        deps: BotDeps,
        nav: Navigator,
        out: TelegramOut,
    ) -> None:
        user = message.from_user
        if user is None:
            return
        if actor.kind is not ActorKind.none:
            await nav.open("home")  # a current member who opens a link lands on Home
            return
        name = (user.full_name or COPY.t(Language.en, "join.default_name"))[
            : limits.MEMBER_DISPLAY_NAME
        ]
        try:
            member = await deps.users.redeem_invite(start_arg, user.id, name)
        except Refused as exc:  # used, expired, revoked, unknown: one refusal, nothing stored
            logger.info("invite refused", extra={"code": exc.code})
            await out.send(message.chat.id, View(text=REFUSAL), persist=False)
            return
        await out.member_seen(message.chat.id)
        await nav.with_actor(await deps.users.resolve(user.id)).open("welcome_tour")
        admin = await deps.users.admin()
        notice = View(text=COPY.t(admin.language, "join.notice", name=esc(member.display_name)))
        await out.send(admin.telegram_user_id, notice)

    ext.screens.add(WelcomeTourScreen(ext.container))
    ext.start_payload.add(StartPayloadEntry(prefix=INVITE_PREFIX, handler=on_invite))

"""Onboarding (admin, resumable): welcome, city, first room, first plant, invite the household.

Each step is derived from what the household already has (Household.setup_status) plus the admin's own
progress record (welcomed, skipped steps, done), so leaving and coming back, a restart or a plain /start
all continue at the first step still open.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Final

from aiogram import Router
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery

from plantnurse.bot.flows.copy import COPY
from plantnurse.bot.flows.members import InviteNew
from plantnurse.bot.flows.setup_city import CityEnter
from plantnurse.bot.flows.setup_common import (
    cancel_button,
    read_progress,
    require_admin,
    write_progress,
)
from plantnurse.bot.registry import registry_of
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.nav import Navigator
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    BotExtensions,
    Button,
    ButtonIntent,
    ChecklistEntry,
    NoParams,
    Screen,
    ScreenContext,
    ScreenRef,
    View,
)
from plantnurse.domain.enums import Language

STEP_COUNT: Final = 4  # city, room, plant, members


class Step(StrEnum):
    welcome = "welcome"
    city = "city"
    room = "room"
    plant = "plant"
    members = "members"


class OnbStep(CallbackData, prefix="fob"):
    """Pass a step: Let's start, Skip for now, Next or Finish."""

    step: Step


def _pass(lang: Language, key: str, step: Step, *, main: bool = False) -> Button:
    return Button(
        label=COPY.t(lang, key),
        intent=ButtonIntent.main if main else ButtonIntent.neutral,
        callback_data=OnbStep(step=step).pack(),
    )


async def pending_step(container: Container, deps: BotDeps, chat_id: int) -> Step | None:
    """The first step still open, or None when onboarding is finished."""
    progress = await read_progress(container, chat_id)
    status = await deps.household.setup_status()
    skipped = set(progress.get("skipped", ()))
    if not progress.get("welcomed"):
        return Step.welcome
    if not status.has_location and Step.city not in skipped:
        return Step.city
    if not status.has_room and Step.room not in skipped:
        return Step.room
    if not status.has_plant and Step.plant not in skipped:
        return Step.plant
    return None if progress.get("done") else Step.members


class OnboardingScreen(Screen[NoParams]):
    name = "onboarding"
    code = "fo"
    params_model = NoParams
    admin_only = True

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        reg = registry_of(self._c)
        lang = ctx.lang
        step = await pending_step(self._c, ctx.deps, ctx.chat_id)
        head = COPY.t(lang, "onb.head")
        leave = (cancel_button(lang),)
        if step is None:
            return View(text=COPY.t(lang, "onb.done", head=head), rows=(), back=False)
        if step is Step.welcome:
            text = COPY.t(lang, "onb.welcome", head=head)
            return View(
                text=text,
                rows=((_pass(lang, "onb.start", step, main=True),), leave),
                back=False,
            )
        count = {Step.city: 1, Step.room: 2, Step.plant: 3, Step.members: 4}[step]
        head = COPY.t(lang, "onb.step", head=head, n=count, total=STEP_COUNT)
        skip = (_pass(lang, "onb.skip", step),)
        if step is Step.city:
            text = COPY.t(lang, "onb.city", head=head)
            search = Button(
                label=COPY.t(lang, "onb.enter_city"),
                intent=ButtonIntent.main,
                callback_data=CityEnter().pack(),
            )
            return View(text=text, rows=((search,), skip, leave), back=False)
        if step is Step.room:
            text = COPY.t(lang, "onb.room", head=head)
            add = screen_button(
                reg, COPY.t(lang, "onb.add_room"), "room_setup", intent=ButtonIntent.main
            )
            return View(text=text, rows=((add,), skip, leave), back=False)
        if step is Step.plant:
            if reg.screen("add_plant") is None:
                text = COPY.t(lang, "onb.plant_home", head=head)
                return View(
                    text=text, rows=((_pass(lang, "onb.next", step, main=True),), leave), back=False
                )
            text = COPY.t(lang, "onb.plant", head=head)
            add = screen_button(
                reg, COPY.t(lang, "onb.add_plant"), "add_plant", intent=ButtonIntent.main
            )
            return View(text=text, rows=((add,), skip, leave), back=False)
        text = COPY.t(lang, "onb.household", head=head)
        invite = Button(label=COPY.t(lang, "members.invite"), callback_data=InviteNew().pack())
        return View(
            text=text,
            rows=((invite,), (_pass(lang, "onb.finish", step, main=True),), leave),
            back=False,
        )


async def start_screen(container: Container, ctx: ScreenContext) -> ScreenRef | None:
    """Plain /start: onboarding for the admin while setup is missing, otherwise Home."""
    if not ctx.actor.is_admin:
        return None
    progress = await read_progress(container, ctx.chat_id)
    if progress.get("done"):
        return None
    status = await ctx.deps.household.setup_status()
    if status.has_location and status.has_room and status.has_plant:
        return None
    return ScreenRef(name="onboarding")


async def checklist_lines(container: Container, ctx: ScreenContext) -> tuple[str, ...]:
    """Home: what setup still lacks (admin only)."""
    if not ctx.actor.is_admin:
        return ()
    status = await ctx.deps.household.setup_status()
    progress = await read_progress(container, ctx.chat_id)
    lang = ctx.lang
    missing = []
    if not status.has_location:
        missing.append(COPY.t(lang, "onb.todo.city"))
    if not status.has_room:
        missing.append(COPY.t(lang, "onb.todo.room"))
    if not status.has_plant:
        missing.append(COPY.t(lang, "onb.todo.plant"))
    alone = status.member_count == 1 and status.pending_invites == 0
    if alone and not progress.get("done"):
        missing.append(COPY.t(lang, "onb.todo.members"))
    if not missing:
        return ()
    # /start opens the guide only at a city, room or plant step that is missing and not skipped
    skipped = set(progress.get("skipped", ()))
    open_steps = (
        (not status.has_location and Step.city not in skipped)
        or (not status.has_room and Step.room not in skipped)
        or (not status.has_plant and Step.plant not in skipped)
    )
    guide = COPY.t(lang, "onb.guide") if open_steps and not progress.get("done") else ""
    return (
        COPY.t(
            lang, "onb.todo", missing=COPY.t(lang, "onb.todo_joiner").join(missing), guide=guide
        ),
    )


def register(ext: BotExtensions) -> None:
    router = Router(name="flows_onboarding")
    container = ext.container

    @router.callback_query(OnbStep.filter())
    async def on_step(
        query: CallbackQuery,
        callback_data: OnbStep,
        nav: Navigator,
        actor: Actor,
        ctx: ScreenContext,
    ) -> None:
        require_admin(actor, "onboarding")
        progress: dict[str, Any] = await read_progress(container, ctx.chat_id)
        step = callback_data.step
        if step is Step.welcome:
            progress["welcomed"] = True
        elif step is Step.members:
            progress["done"] = True
        else:
            progress["skipped"] = sorted({*progress.get("skipped", ()), step.value})
        await write_progress(container, ctx.chat_id, progress)
        if step is Step.members:
            await nav.home(notice=COPY.t(ctx.lang, "onb.finished"))
        else:
            await nav.refresh()

    async def resolve(ctx: ScreenContext) -> ScreenRef | None:
        return await start_screen(container, ctx)

    async def lines(ctx: ScreenContext) -> tuple[str, ...]:
        return await checklist_lines(container, ctx)

    ext.routers.add(router)
    ext.callbacks.add(OnbStep)
    ext.screens.add(OnboardingScreen(container))
    ext.home_checklist.add(ChecklistEntry(key="setup", order=10, lines=lines))
    ext.start_screen.set(resolve)

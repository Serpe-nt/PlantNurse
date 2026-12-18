"""Plant card additions: the card image, standing risks with their fix, and "This profile looks wrong"."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message, TelegramObject

from plantnurse.bot.insights.callbacks import UpgradeCb, WrongAct, WrongCb
from plantnurse.bot.insights.constants import (
    UPGRADE_LABEL,
    WRONG_LABEL,
    WRONG_NOTE_MAX,
)
from plantnurse.bot.insights.copy import COPY
from plantnurse.bot.insights.images import render_photo
from plantnurse.bot.ui.copy import COPY as UI
from plantnurse.bot.ui.copy import estimate_word, status_word
from plantnurse.bot.ui.labels import slot_label
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import SUGGESTION_MARK
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    BotExtensions,
    Button,
    ButtonIntent,
    CardAction,
    CardLinesEntry,
    PhotoRef,
    PlantParams,
    Screen,
    ScreenContext,
    View,
)
from plantnurse.domain.care_advisor import UpgradeSuggestion
from plantnurse.domain.enums import Language, StatusSource
from plantnurse.domain.errors import AIError, NotAvailable, NotFound, Refused, ValidationFailed
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import Plant

logger = logging.getLogger(__name__)
RISK_MARK = "⚠️"
PROFILE_MARK = "🧪"
WRONG_SCREEN = "wrong_profile"


class WrongStates(StatesGroup):
    note = State()  # waiting for the admin's note


async def risk_lines(ctx: ScreenContext, plant: Plant) -> tuple[str, ...]:
    """Each open standing risk, why it matters and its one-time fix, until it is resolved."""
    lines: list[str] = []
    for risk in await ctx.deps.care_advisor.standing_risks(plant.id, lang=ctx.lang):
        if risk.closed_at is not None:
            continue
        # the advisor's text already says "estimate" when it is one (care-advisor.md rule 3)
        lines.append(f"{RISK_MARK} {esc(risk.explanation)}")
        lines.append(COPY.t(ctx.lang, "mark.risk_fix", fix=esc(risk.fix)))
    return tuple(lines)


async def profile_line(ctx: ScreenContext, plant: Plant) -> tuple[str, ...]:
    """Care figures from a species profile nobody has reviewed are estimates; the card says so."""
    if plant.species_key is None:
        return ()
    profile = await ctx.deps.species.get(plant.species_key)
    if profile is None or profile.reviewed:
        return ()
    return (COPY.t(ctx.lang, "card.profile", mark=PROFILE_MARK, estimate=estimate_word(ctx.lang)),)


def upgrade_lines(
    shown: dict[int, UpgradeSuggestion],
) -> Callable[[ScreenContext, Plant], Awaitable[tuple[str, ...]]]:
    """The advisor's upgrade suggestion, admin only. `shown` tells this render's action it exists."""

    async def lines(ctx: ScreenContext, plant: Plant) -> tuple[str, ...]:
        if not ctx.actor.is_admin:
            return ()
        suggestion = await ctx.deps.care_advisor.upgrade_suggestion(plant.id, lang=ctx.lang)
        if suggestion is None:
            shown.pop(int(plant.id), None)
            return ()
        shown[int(plant.id)] = suggestion
        return (f"{SUGGESTION_MARK} {esc(suggestion.text)}",)

    return lines


async def card_image(ctx: ScreenContext, plant: Plant) -> PhotoRef | None:
    return render_photo(ctx.deps, await ctx.deps.render.plant_card(plant.id, lang=ctx.lang))


class WrongProfileScreen(Screen[PlantParams]):
    name = WRONG_SCREEN
    code = "iw"
    params_model = PlantParams
    admin_only = True

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: PlantParams) -> View:
        plant = await ctx.deps.inventory.plant(params.plant_id)
        lang = ctx.lang
        text = (
            f"{slot_label(lang, 'card_actions', 'wrong_profile', WRONG_LABEL)}\n"
            f"<b>{esc(plant.nickname)}</b>\n{esc(COPY.t(lang, 'wrong.ask'))}"
        )
        cancel = Button(
            label=UI.t(lang, "nav.cancel"),
            callback_data=WrongCb(act=WrongAct.cancel, plant_id=int(plant.id)).pack(),
        )
        return View(text=text, rows=((cancel,),))


class _StaleNote:
    """Forget the note state when the member has walked away from its screen."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        nav: Navigator | None = data.get("nav")
        state: FSMContext | None = data.get("state")
        raw = data.get("raw_state")
        if (
            nav is not None
            and state is not None
            and isinstance(raw, str)
            and raw.startswith("WrongStates")
        ):
            current = await nav.current()
            if current is None or current.name != WRONG_SCREEN:
                await state.set_state(None)
                data["raw_state"] = None
        return await handler(event, data)


def build_router() -> Router:
    router = Router(name="insights_card")
    router.message.outer_middleware(_StaleNote())

    @router.callback_query(WrongCb.filter())
    async def on_wrong(
        query: CallbackQuery,
        callback_data: WrongCb,
        actor: Actor,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
        ctx: ScreenContext,
    ) -> None:
        lang = ctx.lang
        if callback_data.act is WrongAct.cancel:
            await state.clear()
            await nav.back()
            return
        if not actor.is_admin:  # a button this member never saw
            await nav.refresh(notice=COPY.t(lang, "line.not_allowed"))
            return
        plant = await deps.inventory.plant(PlantId(callback_data.plant_id))
        if plant.species_key is None:  # only a stored species has a profile the card shows
            await nav.refresh(notice=COPY.t(lang, "wrong.no_species"))
            return
        await state.set_state(WrongStates.note)
        await state.update_data(wrong_plant_id=int(plant.id))
        await nav.open(WRONG_SCREEN, PlantParams(plant_id=plant.id))

    @router.callback_query(UpgradeCb.filter())
    async def on_upgrade(
        query: CallbackQuery,
        callback_data: UpgradeCb,
        actor: Actor,
        deps: BotDeps,
        nav: Navigator,
        ctx: ScreenContext,
    ) -> None:
        lang = ctx.lang
        if not actor.is_admin:  # a button this member never saw
            await nav.refresh(notice=COPY.t(lang, "line.not_allowed"))
            return
        plant_id = PlantId(callback_data.plant_id)
        suggestion = await deps.care_advisor.upgrade_suggestion(
            plant_id, lang=Language.en
        )  # stored text is English
        if suggestion is None or suggestion.to_status is not callback_data.to:
            await nav.refresh(
                notice=COPY.t(lang, "upgrade.changed")
            )  # an old button: record nothing
            return
        try:
            await deps.health.set_status(
                actor,
                plant_id,
                suggestion.to_status,
                reason=suggestion.text,
                source=StatusSource.suggestion,
            )
        except Refused:  # the status moved under us
            await nav.refresh(notice=COPY.t(lang, "upgrade.changed"))
            return
        await nav.refresh(
            notice=COPY.t(lang, "card.marked", word=status_word(lang, suggestion.to_status))
        )

    @router.message(WrongStates.note, F.text)
    async def on_note(
        message: Message,
        actor: Actor,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
        ctx: ScreenContext,
    ) -> None:
        lang = ctx.lang
        note = (message.text or "").strip()
        if not actor.is_admin or not note:
            await nav.refresh(notice=COPY.t(lang, "wrong.ask"))
            return
        if len(note) > WRONG_NOTE_MAX:
            await nav.refresh(notice=COPY.t(lang, "wrong.too_long"))
            return
        plant_id = (await state.get_data()).get("wrong_plant_id")
        try:
            plant = await deps.inventory.plant(PlantId(int(plant_id or 0)))
        except NotFound:
            await state.clear()
            await nav.home()
            return
        if plant.species_key is None:  # the plant changed under the note: nothing to rebuild
            await state.clear()
            await nav.refresh(notice=COPY.t(lang, "wrong.no_species"))
            return
        name = str(plant.species_key)  # the profile the card shows is keyed by species_key
        notice = COPY.t(lang, "wrong.done")
        await (
            nav.refresh()
        )  # your note is now the newest message: redraw the screen below it, then work on it
        if await state.get_state() != WrongStates.note.state:  # cancelled while redrawing
            return
        try:
            async with nav.working():
                await deps.species.regenerate_with_note(name, note, actor)
        except (AIError, NotAvailable, Refused, ValidationFailed) as exc:
            logger.info("profile rebuild failed", extra={"error_type": type(exc).__name__})
            notice = COPY.t(lang, "wrong.unavailable")
        current = await nav.current()
        if current is None or current.name != WRONG_SCREEN:
            # Cancel (or another screen) got there first: stay where the member is
            await nav.refresh(notice=notice)
            return
        await state.clear()
        await nav.back(notice=notice)

    return router


def register(ext: BotExtensions) -> None:
    container = ext.container
    ext.callbacks.add(WrongCb)
    ext.screens.add(WrongProfileScreen(container))
    ext.routers.add(build_router())
    ext.card_image.set(card_image)
    ext.callbacks.add(UpgradeCb)
    shown: dict[int, UpgradeSuggestion] = {}  # card_lines run before card_actions in one render
    ext.card_lines.add(CardLinesEntry(key="upgrade", order=18, lines=upgrade_lines(shown)))
    ext.card_actions.add(
        CardAction(
            key="upgrade",
            label=UPGRADE_LABEL,
            order=95,
            callback=lambda plant: UpgradeCb(
                plant_id=int(plant.id), to=shown[int(plant.id)].to_status
            ).pack(),
            visible=lambda ctx, plant: ctx.actor.is_admin and int(plant.id) in shown,
        )
    )
    ext.card_lines.add(CardLinesEntry(key="risks", order=20, lines=risk_lines))
    ext.card_lines.add(CardLinesEntry(key="profile_estimate", order=15, lines=profile_line))
    ext.card_actions.add(CardAction(key="light", label="☀️ Light", order=90, screen="light"))
    ext.card_actions.add(
        CardAction(
            key="history",
            label="🕘 History",
            order=100,
            screen="history",
        )
    )
    ext.card_actions.add(
        CardAction(
            key="wrong_profile",
            label=WRONG_LABEL,
            order=110,
            intent=ButtonIntent.neutral,
            callback=lambda plant: WrongCb(act=WrongAct.ask, plant_id=int(plant.id)).pack(),
            visible=lambda ctx, plant: ctx.actor.is_admin,
        )
    )

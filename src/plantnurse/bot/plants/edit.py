"""Edit, move, archive and purge a plant (brief step 9). Who may is the services' call; the screen hides the rest."""

from __future__ import annotations

from typing import Any

from aiogram import F
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from plantnurse.bot.plants.callbacks import EdCb
from plantnurse.bot.plants.common import FlowStore, clear_flow, make_router, typed_name
from plantnurse.bot.plants.constants import NAME_MAX
from plantnurse.bot.plants.copy import COPY
from plantnurse.bot.plants.lazy import intake_button
from plantnurse.bot.plants.states import EditStates
from plantnurse.bot.registry import registry_of
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.chores import changed_chores
from plantnurse.bot.ui.copy import COPY as UI
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import ARCHIVED_MARK
from plantnurse.config import DEFAULTS
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    Button,
    ButtonIntent,
    PlantParams,
    Screen,
    ScreenContext,
    View,
)
from plantnurse.domain.enums import Language, LazyFact
from plantnurse.domain.errors import AIError, ValidationFailed
from plantnurse.domain.ids import RoomId, SpeciesKey
from plantnurse.domain.services import PlacementInput, Plant, PlantFactsUpdate

GROUP = "EditStates"
ADMIN_ACTS = frozenset({"move", "room", "archive", "restore", "purge", "purge1", "purge2"})


def _cb(plant: Plant, act: str, ref_id: int = 0) -> str:
    return EdCb(plant_id=plant.id, act=act, ref_id=ref_id).pack()


def yes_no(lang: Language, value: bool) -> str:
    return COPY.t(lang, "word.yes" if value else "word.no")


class EditPlantScreen(Screen[PlantParams]):
    name = "edit_plant"
    code = "pe"
    params_model = PlantParams

    def __init__(self, container: Container) -> None:
        self._c = container
        self._flows = FlowStore(container)

    async def on_open(self, ctx: ScreenContext, params: PlantParams) -> None:
        # a step left behind by walking away (a half-way delete) is not carried into a new visit
        await self._flows.drop_group(ctx.chat_id, GROUP)

    async def render(self, ctx: ScreenContext, params: PlantParams) -> View:
        deps = ctx.deps
        lang = ctx.lang
        plant = await deps.inventory.plant(params.plant_id)
        admin = ctx.actor.is_admin
        mark = f"{ARCHIVED_MARK} " if plant.archived_at is not None else ""
        head = f"✏️ {mark}<b>{esc(plant.nickname)}</b>"
        if not admin and not await deps.inventory.can_edit_facts(ctx.actor, plant.id):
            return View(text=f"{head}\n{COPY.t(lang, 'edit.only_admin')}")
        step, data = await self._flows.step(ctx.chat_id, GROUP)
        if data.get("edit_plant") != int(plant.id):
            step = None  # a step left on another plant's Edit screen is not this plant's
        cancel = ((Button(label=UI.t(lang, "nav.cancel"), callback_data=_cb(plant, "cancel")),),)
        if step == "rename":
            return View(text=f"{head}\n{COPY.t(lang, 'edit.rename')}", rows=cancel)
        if step == "species":
            return View(text=f"{head}\n{COPY.t(lang, 'edit.species')}", rows=cancel)
        if step == "move":
            rooms = await deps.inventory.rooms()
            rows = tuple(
                (Button(label=room.name, callback_data=_cb(plant, "room", int(room.id))),)
                for room in rooms
            )
            return View(text=f"{head}\n{COPY.t(lang, 'edit.move')}", rows=(*rows, *cancel))
        if step == "purge_one":
            days = DEFAULTS.backup_retention_days
            return View(
                text=f"{head}\n{COPY.n(lang, 'edit.purge_one', days)}",
                rows=(
                    (
                        Button(
                            label=COPY.t(lang, "edit.purge_yes"),
                            intent=ButtonIntent.destructive,
                            callback_data=_cb(plant, "purge1"),
                        ),
                    ),
                    *cancel,
                ),
            )
        if step == "purge_two":
            return View(
                text=f"{head}\n{COPY.t(lang, 'edit.purge_two', name=esc(plant.nickname))}",
                rows=(
                    (
                        Button(
                            label=COPY.t(lang, "edit.purge_final"),
                            intent=ButtonIntent.destructive,
                            callback_data=_cb(plant, "purge2"),
                        ),
                    ),
                    *cancel,
                ),
            )
        return await self._menu(ctx, plant, head, admin)

    async def _menu(self, ctx: ScreenContext, plant: Plant, head: str, admin: bool) -> View:
        reg = registry_of(self._c)
        lang = ctx.lang
        lines = [head]
        room = None
        if plant.placement is not None:
            room = await ctx.deps.inventory.room(plant.placement.room_id)
            lines.append(f"📍 {esc(room.name)}")
        lines.append(f"🌿 {esc(plant.species_name or COPY.t(lang, 'edit.species_unknown'))}")
        rows: list[tuple[Button, ...]] = [
            (
                Button(label=COPY.t(lang, "edit.btn_rename"), callback_data=_cb(plant, "rename")),
                Button(label=COPY.t(lang, "edit.btn_species"), callback_data=_cb(plant, "species")),
            )
        ]
        if admin:
            rows.append(
                (Button(label=COPY.t(lang, "edit.btn_move"), callback_data=_cb(plant, "move")),)
            )
        # a room with no window has no spot to measure from: no Spot button
        has_window = bool(room is not None and room.windows)
        rows.append(
            (
                *((intake_button(reg, plant, LazyFact.spot, lang),) if has_window else ()),
                intake_button(reg, plant, LazyFact.pot, lang),
                intake_button(reg, plant, LazyFact.medium, lang),
            )
        )
        rows.append((intake_button(reg, plant, LazyFact.height, lang),))
        if await changed_chores(ctx.deps.engine, plant.id):  # only a plant with a changed chore
            rows.append(
                (
                    screen_button(
                        reg,
                        COPY.t(lang, "edit.btn_chores"),
                        "edit_chores",
                        PlantParams(plant_id=plant.id),
                    ),
                )
            )
        rows.append(
            (
                Button(
                    label=COPY.t(lang, "edit.radiator", value=yes_no(lang, plant.near_radiator)),
                    callback_data=_cb(plant, "rad"),
                ),
            )
        )
        rows.append(
            (
                Button(
                    label=COPY.t(lang, "edit.rain", value=yes_no(lang, plant.rain_exposed)),
                    callback_data=_cb(plant, "rain"),
                ),
            )
        )
        if admin:
            if plant.archived_at is None:
                rows.append(
                    (
                        Button(
                            label=COPY.t(lang, "edit.archive"),
                            callback_data=_cb(plant, "archive"),
                        ),
                    )
                )
            else:
                rows.append(
                    (
                        Button(
                            label=COPY.t(lang, "edit.restore"),
                            callback_data=_cb(plant, "restore"),
                        ),
                    )
                )
            rows.append(
                (
                    Button(
                        label=COPY.t(lang, "edit.purge_final"),
                        intent=ButtonIntent.destructive,
                        callback_data=_cb(plant, "purge"),
                    ),
                )
            )
        return View(text="\n".join(lines), rows=tuple(rows))


def build_router() -> Any:
    router = make_router("plants_edit")

    @router.callback_query(EdCb.filter())
    async def on_edit(
        query: CallbackQuery,
        callback_data: EdCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        lang = ctx.lang
        act = callback_data.act
        plant = await deps.inventory.plant(callback_data.plant_id)
        allowed = actor.is_admin if act in ADMIN_ACTS else True
        if not allowed or not await deps.inventory.can_edit_facts(actor, plant.id):
            await nav.refresh(
                notice=COPY.t(lang, "line.not_allowed")
            )  # a button this member never saw
            return
        raw = await state.get_state() or ""
        step = raw.split(":", 1)[1] if raw.startswith(f"{GROUP}:") else None
        if step is not None and (await state.get_data()).get("edit_plant") != int(plant.id):
            await state.set_state(None)  # another plant's step: never carried over
            step = None
        inv = deps.inventory
        notice: str | None = None
        if act == "cancel":
            await clear_flow(state)
        elif act in ("rename", "species", "move"):
            await state.set_state(getattr(EditStates, act))
            await state.update_data(edit_plant=int(plant.id))
        elif act == "room" and step == "move":
            placement = plant.placement
            if placement is not None:
                await inv.place(
                    actor,
                    plant.id,
                    PlacementInput(
                        room_id=RoomId(callback_data.ref_id),
                        x_m=None,
                        y_m=None,  # no height given: place keeps the preset, its source and the estimate
                    ),
                )
                notice = COPY.t(lang, "edit.moved")
            else:
                notice = COPY.t(lang, "edit.no_place")
            await clear_flow(state)
        elif act == "rad":
            await inv.update_facts(
                actor, plant.id, PlantFactsUpdate(near_radiator=not plant.near_radiator)
            )
        elif act == "rain":
            await inv.update_facts(
                actor, plant.id, PlantFactsUpdate(rain_exposed=not plant.rain_exposed)
            )
        elif act == "archive":
            await inv.archive(actor, plant.id)
            notice = COPY.t(lang, "edit.archived")
        elif act == "restore":
            await inv.restore(actor, plant.id)
            notice = COPY.t(lang, "edit.restored")
        elif act == "purge":
            await state.set_state(EditStates.purge_one)
            await state.update_data(edit_plant=int(plant.id))
        elif act == "purge1" and step == "purge_one":
            await state.set_state(EditStates.purge_two)
        elif act == "purge2" and step == "purge_two":
            await inv.purge(actor, plant.id)
            await clear_flow(state)
            await nav.home(notice=COPY.t(lang, "edit.deleted"))
            return
        await nav.refresh(notice=notice)

    @router.message(EditStates.rename, F.text)
    async def on_rename(
        message: Message,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        plant_id = await _plant_of(nav, state)
        name = typed_name(message.text)
        if plant_id is None or not name:
            await nav.refresh(notice=COPY.t(ctx.lang, "line.unknown_name"))
            return
        try:
            await deps.inventory.update_facts(actor, plant_id, PlantFactsUpdate(nickname=name))
        except ValidationFailed:
            await nav.refresh(notice=COPY.t(ctx.lang, "edit.name_too_long"))
            return
        await clear_flow(state)
        await nav.refresh(notice=COPY.t(ctx.lang, "edit.renamed"))

    @router.message(EditStates.species, F.text)
    async def on_species(
        message: Message,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        plant_id = await _plant_of(nav, state)
        name = typed_name(message.text)
        if plant_id is None or not name:
            await nav.refresh(notice=COPY.t(ctx.lang, "line.unknown_name"))
            return
        if len(name) > NAME_MAX:  # the card draws the name in full: it must always fit
            await nav.refresh(notice=COPY.t(ctx.lang, "line.name_too_long"))
            return
        key: SpeciesKey | None = None
        try:
            key = await deps.species.resolve(name)
        except AIError:
            key = None
        await deps.inventory.set_species(actor, plant_id, key, name, None, confirmed=True)
        await clear_flow(state)
        await nav.refresh(notice=COPY.t(ctx.lang, "edit.species_saved"))

    return router


async def _plant_of(nav: Navigator, state: FSMContext) -> Any:
    """The plant of the Edit screen showing, when the typing step was started for that plant."""
    current = await nav.current()
    plant_id = getattr(current.params, "plant_id", None) if current and current.params else None
    if plant_id is not None and (await state.get_data()).get("edit_plant") != int(plant_id):
        await state.set_state(None)  # a step of another plant's Edit screen: dropped
        return None
    return plant_id

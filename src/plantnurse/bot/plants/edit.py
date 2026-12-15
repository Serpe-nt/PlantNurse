"""Edit, move, archive and purge a plant (brief step 9). Who may is the services' call; the screen hides the rest."""

from __future__ import annotations

from typing import Any

from aiogram import F
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from plantnurse.bot.plants.callbacks import EdCb
from plantnurse.bot.plants.common import FlowStore, make_router
from plantnurse.bot.plants.constants import CANCEL_LABEL, NOT_ALLOWED_LINE, UNKNOWN_NAME_LINE
from plantnurse.bot.plants.lazy import intake_button
from plantnurse.bot.plants.states import EditStates
from plantnurse.bot.registry import registry_of
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.chores import changed_chores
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
from plantnurse.domain.enums import LazyFact
from plantnurse.domain.errors import AIError, ValidationFailed
from plantnurse.domain.ids import RoomId, SpeciesKey
from plantnurse.domain.services import PlacementInput, Plant, PlantFactsUpdate

GROUP = "EditStates"
ADMIN_ACTS = frozenset({"move", "room", "archive", "restore", "purge", "purge1", "purge2"})


def _cb(plant: Plant, act: str, ref_id: int = 0) -> str:
    return EdCb(plant_id=plant.id, act=act, ref_id=ref_id).pack()


def yes_no(value: bool) -> str:
    return "yes" if value else "no"


class EditPlantScreen(Screen[PlantParams]):
    name = "edit_plant"
    code = "pe"
    params_model = PlantParams

    def __init__(self, container: Container) -> None:
        self._c = container
        self._flows = FlowStore(container)

    async def render(self, ctx: ScreenContext, params: PlantParams) -> View:
        deps = ctx.deps
        plant = await deps.inventory.plant(params.plant_id)
        admin = ctx.actor.is_admin
        mark = f"{ARCHIVED_MARK} " if plant.archived_at is not None else ""
        head = f"✏️ {mark}<b>{esc(plant.nickname)}</b>"
        if not admin and not await deps.inventory.can_edit_facts(ctx.actor, plant.id):
            return View(
                text=f"{head}\nOnly the admin, or the person who just added this plant, can change it."
            )
        step, data = await self._flows.step(ctx.chat_id, GROUP)
        if data.get("edit_plant") != int(plant.id):
            step = None  # a step left on another plant's Edit screen is not this plant's
        cancel = ((Button(label=CANCEL_LABEL, callback_data=_cb(plant, "cancel")),),)
        if step == "rename":
            return View(text=f"{head}\nType the new name.", rows=cancel)
        if step == "species":
            return View(
                text=f"{head}\nType the species, for example Monstera deliciosa.", rows=cancel
            )
        if step == "move":
            rooms = await deps.inventory.rooms()
            rows = tuple(
                (Button(label=room.name, callback_data=_cb(plant, "room", int(room.id))),)
                for room in rooms
            )
            return View(
                text=f"{head}\nMove it to which room? The move is dated now.", rows=(*rows, *cancel)
            )
        if step == "purge_one":
            days = DEFAULTS.backup_retention_days
            return View(
                text=(
                    f"{head}\nDelete this plant for good? Its readings, care history and photos go "
                    f"with it. This cannot be undone, and backups keep the data for up to {days} days."
                ),
                rows=(
                    (
                        Button(
                            label="🗑 Yes, continue",
                            intent=ButtonIntent.destructive,
                            callback_data=_cb(plant, "purge1"),
                        ),
                    ),
                    *cancel,
                ),
            )
        if step == "purge_two":
            return View(
                text=f"{head}\nLast check: delete {esc(plant.nickname)} for good? There is no undo.",
                rows=(
                    (
                        Button(
                            label="🗑 Delete for good",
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
        lines = [head]
        room = None
        if plant.placement is not None:
            room = await ctx.deps.inventory.room(plant.placement.room_id)
            lines.append(f"📍 {esc(room.name)}")
        lines.append(f"🌿 {esc(plant.species_name or 'Species not identified')}")
        rows: list[tuple[Button, ...]] = [
            (
                Button(label="✏️ Rename", callback_data=_cb(plant, "rename")),
                Button(label="🌿 Species", callback_data=_cb(plant, "species")),
            )
        ]
        if admin:
            rows.append(
                (Button(label="📍 Move to another room", callback_data=_cb(plant, "move")),)
            )
        # a room with no window has no spot to measure from: no Spot button
        has_window = bool(room is not None and room.windows)
        rows.append(
            (
                *((intake_button(reg, plant, LazyFact.spot),) if has_window else ()),
                intake_button(reg, plant, LazyFact.pot),
                intake_button(reg, plant, LazyFact.medium),
            )
        )
        rows.append((intake_button(reg, plant, LazyFact.height),))
        if await changed_chores(ctx.deps.engine, plant.id):  # only a plant with a changed chore
            rows.append(
                (screen_button(reg, "🔧 Chores", "edit_chores", PlantParams(plant_id=plant.id)),)
            )
        rows.append(
            (
                Button(
                    label=f"🔥 Near a radiator: {yes_no(plant.near_radiator)}",
                    callback_data=_cb(plant, "rad"),
                ),
            )
        )
        rows.append(
            (
                Button(
                    label=f"🌧 Exposed to rain: {yes_no(plant.rain_exposed)}",
                    callback_data=_cb(plant, "rain"),
                ),
            )
        )
        if admin:
            if plant.archived_at is None:
                rows.append((Button(label="📦 Archive", callback_data=_cb(plant, "archive")),))
            else:
                rows.append((Button(label="♻️ Restore", callback_data=_cb(plant, "restore")),))
            rows.append(
                (
                    Button(
                        label="🗑 Delete for good",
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
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        act = callback_data.act
        plant = await deps.inventory.plant(callback_data.plant_id)
        allowed = actor.is_admin if act in ADMIN_ACTS else True
        if not allowed or not await deps.inventory.can_edit_facts(actor, plant.id):
            await nav.refresh(notice=NOT_ALLOWED_LINE)  # a button this member never saw
            return
        raw = await state.get_state() or ""
        step = raw.split(":", 1)[1] if raw.startswith(f"{GROUP}:") else None
        if step is not None and (await state.get_data()).get("edit_plant") != int(plant.id):
            await state.set_state(None)  # another plant's step: never carried over
            step = None
        inv = deps.inventory
        notice: str | None = None
        if act == "cancel":
            await state.clear()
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
                        y_m=None,
                        height_preset=placement.height_preset,
                        canopy_height_m=placement.canopy_height_m,
                    ),
                )
                notice = "Moved."
            else:
                notice = "This plant has no place yet, so it cannot be moved."
            await state.clear()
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
            notice = "Archived."
        elif act == "restore":
            await inv.restore(actor, plant.id)
            notice = "Restored."
        elif act == "purge":
            await state.set_state(EditStates.purge_one)
            await state.update_data(edit_plant=int(plant.id))
        elif act == "purge1" and step == "purge_one":
            await state.set_state(EditStates.purge_two)
        elif act == "purge2" and step == "purge_two":
            await inv.purge(actor, plant.id)
            await state.clear()
            await nav.home(notice="Deleted for good.")
            return
        await nav.refresh(notice=notice)

    @router.message(EditStates.rename, F.text)
    async def on_rename(
        message: Message,
        actor: Actor,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        plant_id = await _plant_of(nav, state)
        name = (message.text or "").strip()
        if plant_id is None or not name:
            await nav.refresh(notice=UNKNOWN_NAME_LINE)
            return
        try:
            await deps.inventory.update_facts(actor, plant_id, PlantFactsUpdate(nickname=name))
        except ValidationFailed:
            await nav.refresh(notice="That name is too long.")
            return
        await state.clear()
        await nav.refresh(notice="Renamed.")

    @router.message(EditStates.species, F.text)
    async def on_species(
        message: Message,
        actor: Actor,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        plant_id = await _plant_of(nav, state)
        name = (message.text or "").strip()
        if plant_id is None or not name:
            await nav.refresh(notice=UNKNOWN_NAME_LINE)
            return
        key: SpeciesKey | None = None
        try:
            key = await deps.species.resolve(name)
        except AIError:
            key = None
        await deps.inventory.set_species(actor, plant_id, key, name, None, confirmed=True)
        await state.clear()
        await nav.refresh(notice="Species saved.")

    return router


async def _plant_of(nav: Navigator, state: FSMContext) -> Any:
    """The plant of the Edit screen showing, when the typing step was started for that plant."""
    current = await nav.current()
    plant_id = getattr(current.params, "plant_id", None) if current and current.params else None
    if plant_id is not None and (await state.get_data()).get("edit_plant") != int(plant_id):
        await state.set_state(None)  # a step of another plant's Edit screen: dropped
        return None
    return plant_id

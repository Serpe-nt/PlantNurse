"""The plants sub-package of the bot (T26): intake, readings, soil walk, triage, care logging, photos, edits.

Everything reaches the interface through the framework's slots; no framework file is edited.
"""

from __future__ import annotations

from aiogram.fsm.context import FSMContext

from plantnurse.bot.plants import (
    carelog,
    chores,
    edit,
    intake,
    lazy,
    opinion,
    photos,
    readings,
    triage,
)
from plantnurse.bot.plants.callbacks import (
    AddCb,
    AnotherCb,
    CancelFollowCb,
    CareCb,
    CheckCb,
    ChoreCb,
    EdCb,
    IqCb,
    IqOccCb,
    PhCb,
    PhPageCb,
    ReadCb,
    ReadOccCb,
    RescueCb,
    SoCb,
    TriCb,
    TriReadCb,
    TriSymCb,
    UndoCb,
    WateredCb,
    WateredTooCb,
)
from plantnurse.bot.plants.constants import NEW_PHOTO, PHOTO_PRIORITY
from plantnurse.bot.plants.copy import COPY
from plantnurse.bot.registry import registry_of
from plantnurse.bot.ui.callbacks import screen_callback
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.config import DEFAULTS
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    BotExtensions,
    CardAction,
    CardLinesEntry,
    ChecklistEntry,
    HomeMenuEntry,
    PhotoBatch,
    PhotoFallbackEntry,
    PlantParams,
    RoomAction,
    ScreenContext,
    SoilWalkParams,
    TodayAction,
)
from plantnurse.domain.services import Plant

CALLBACKS = (
    AddCb,
    IqCb,
    IqOccCb,
    ReadCb,
    ReadOccCb,
    WateredCb,
    WateredTooCb,
    UndoCb,
    AnotherCb,
    CheckCb,
    TriCb,
    TriSymCb,
    TriReadCb,
    CancelFollowCb,
    RescueCb,
    CareCb,
    PhCb,
    PhPageCb,
    EdCb,
    ChoreCb,
    SoCb,
)


async def facts_line(ctx: ScreenContext) -> tuple[str, ...]:
    count = await ctx.deps.inventory.missing_fact_count()
    if count == 0:
        return ()
    return (COPY.n(ctx.lang, "home.facts", count),)


def may_edit(ctx: ScreenContext, plant: Plant) -> bool:
    """Hide Edit from who cannot use it: the admin, or the member who added the plant, for a day.

    Only a display rule; the services decide (Inventory.can_edit_facts).
    """
    if ctx.actor.is_admin:
        return True
    return (
        ctx.actor.member_id == plant.added_by
        and ctx.now - plant.added_at < DEFAULTS.adder_edit_window
    )


async def photo_fallback(
    batch: PhotoBatch,
    *,
    actor: Actor,
    ctx: ScreenContext,
    deps: BotDeps,
    nav: Navigator,
    out: TelegramOut,
    state: FSMContext,
) -> bool:
    """A photo outside any flow: onto the timeline while New photo is open, otherwise Add plant."""
    current = await nav.current()
    if (
        current is not None
        and current.name == NEW_PHOTO
        and isinstance(current.params, PlantParams)
    ):
        await photos.attach_batch(
            batch,
            current.params.plant_id,
            actor=actor,
            ctx=ctx,
            deps=deps,
            nav=nav,
            out=out,
            state=state,
        )
        return True
    await intake.ingest(batch, actor=actor, deps=deps, nav=nav, out=out, state=state, lang=ctx.lang)
    return True


def register_bot(ext: BotExtensions) -> None:
    """Add this package's routers, screens and slot entries."""
    container = ext.container
    for factory in CALLBACKS:
        ext.callbacks.add(factory)
    ext.routers.add(intake.build_router(container))
    ext.routers.add(lazy.build_router(container))
    for module in (readings, carelog, photos, triage, edit, opinion, chores):
        ext.routers.add(module.build_router())
    for screen in (
        intake.AddPlantScreen(container),
        lazy.IntakeQuestionScreen(container),
        readings.CheckSoilScreen(container),
        readings.SoilWalkScreen(container),
        triage.TriageScreen(container),
        carelog.LogCareScreen(container),
        photos.PhotosScreen(container),
        photos.NewPhotoScreen(container),
        edit.EditPlantScreen(container),
        chores.EditChoresScreen(container),
    ):
        ext.screens.add(screen)

    def open_screen(name: str, params: object) -> str:
        return screen_callback(registry_of(container), name, params)  # type: ignore[arg-type]

    ext.home_menu.add(
        HomeMenuEntry(key="add_plant", label="🌱 Add plant", screen="add_plant", order=40)
    )
    ext.home_menu.add(HomeMenuEntry(key="triage", label="🩺 Triage", screen="triage", order=50))
    ext.home_checklist.add(ChecklistEntry(key="plant_facts", order=20, lines=facts_line))
    ext.card_lines.add(CardLinesEntry(key="last_watering", order=10, lines=lazy.last_watering_line))
    ext.card_actions.add(
        CardAction(
            key="check_soil",
            label="👆 Check soil",
            order=20,
            callback=lambda plant: CheckCb(plant_id=plant.id).pack(),
            visible=lambda ctx, plant: plant.archived_at is None,
        )
    )
    ext.card_actions.add(
        CardAction(
            key="log_care",
            label="📝 Log care",
            order=30,
            screen="log_care",
            visible=lambda ctx, plant: plant.archived_at is None,
        )
    )
    ext.card_actions.add(
        CardAction(
            key="diagnose",
            label="🩺 Diagnose",
            order=40,
            callback=lambda plant: TriCb(act="start", plant_id=plant.id).pack(),
            visible=lambda ctx, plant: plant.archived_at is None,
        )
    )
    ext.card_actions.add(
        CardAction(key="new_photo", label="📷 New photo", order=50, screen="new_photo")
    )
    ext.card_actions.add(
        CardAction(
            key="photos",
            label="🖼 Photos",
            order=60,
            callback=lambda plant: PhPageCb(plant_id=plant.id, page=0).pack(),
        )
    )
    ext.card_actions.add(
        CardAction(
            key="edit_plant",
            label="✏️ Edit",
            order=70,
            screen="edit_plant",
            visible=may_edit,
        )
    )
    ext.card_actions.add(
        CardAction(
            key="second_opinion",
            label="🔎 Second opinion",
            order=80,
            callback=lambda plant: SoCb(plant_id=plant.id).pack(),
            visible=lambda ctx, plant: ctx.actor.is_admin and plant.archived_at is None,
        )
    )
    ext.room_actions.add(
        RoomAction(
            key="soil_walk",
            label="🧭 Soil walk",
            order=10,
            callback=lambda room: open_screen("soil_walk", SoilWalkParams(room_id=room.id)),
        )
    )
    ext.today_actions.add(
        TodayAction(key="soil_walk", label="🧭 Soil walk", order=10, screen="soil_walk")
    )
    ext.photo_fallbacks.add(
        PhotoFallbackEntry(key="plants_photo", priority=PHOTO_PRIORITY, handle=photo_fallback)
    )

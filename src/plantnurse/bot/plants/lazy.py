"""Lazy facts: one question at a time, from a card's first open or an intake-question item (step 2)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from aiogram import F
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from plantnurse.bot.plants.callbacks import IqCb, IqOccCb
from plantnurse.bot.plants.common import FlowStore, make_router, member_name, message_id_of, op_id
from plantnurse.bot.plants.constants import CANCEL_LABEL
from plantnurse.bot.plants.states import IntakeStates
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.text import esc
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    Button,
    IntakeQuestionParams,
    Screen,
    ScreenContext,
    View,
)
from plantnurse.domain.enums import (
    Drainage,
    FactState,
    GrowingMedium,
    HeightPreset,
    LastWateringBand,
    LazyFact,
    PotMaterial,
    PotSize,
    SpotDistance,
    SpotSide,
    TaskResponse,
)
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import OccurrenceId, PlantId, WindowId
from plantnurse.domain.services import CareEntry, CompletionInput, Plant, PlantFactsUpdate

GROUP = "IntakeStates"
HEIGHT_HINT = "That height does not work. Please type a number of centimetres, for example 60."
UNKNOWN, SKIP = "unknown", "skip"


@dataclass(frozen=True)
class Stage:
    prompt: str
    options: tuple[tuple[str, str], ...]  # (callback code, button label)


FACT_STAGES: dict[LazyFact, tuple[Stage, ...]] = {
    LazyFact.spot: (
        Stage(
            "How far from the window does it stand?",
            (
                ("sill", "On the sill"),
                ("under_1m", "Under 1 m"),
                ("between_1_2m", "1 to 2 m"),
                ("between_2_3m", "2 to 3 m"),
                ("over_3m", "Over 3 m"),
            ),
        ),
        Stage(
            "On which side of the window?",
            (("left", "Left"), ("centre", "Centre"), ("right", "Right")),
        ),
    ),
    LazyFact.height: (
        Stage(
            "Where does it stand?",
            (
                ("floor", "On the floor"),
                ("sill", "On the sill"),
                ("shelf", "On a shelf"),
                ("table", "On a table"),
                ("exact", "Type a height"),
            ),
        ),
    ),
    LazyFact.pot: (
        Stage(
            "How big is the pot?",
            (
                ("small", "Small"),
                ("medium", "Medium"),
                ("large", "Large"),
                ("extra_large", "Extra large"),
            ),
        ),
        Stage(
            "Does it have a drainage hole?", (("yes", "Yes"), ("no", "No"), ("unknown", "Not sure"))
        ),
        Stage(
            "What is the pot made of?",
            (
                ("plastic", "Plastic"),
                ("terracotta", "Terracotta"),
                ("glazed", "Glazed ceramic"),
                ("other", "Other"),
            ),
        ),
    ),
    LazyFact.medium: (
        Stage(
            "What does it grow in?",
            (
                ("soil", "Potting soil"),
                ("bark", "Bark"),
                ("pebbles", "Clay pebbles with a reservoir"),
                ("water", "Water culture"),
            ),
        ),
    ),
    LazyFact.last_watering: (
        Stage(
            "When was it last watered?",
            (
                ("today", "Today"),
                ("few_days", "A few days ago"),
                ("about_week", "About a week ago"),
                ("longer", "Longer ago"),
            ),
        ),
    ),
    LazyFact.new_to_home: (
        Stage(
            "Is it new to your home? New plants get a two-week pest watch.",
            (("yes", "Yes, it is new"), ("no", "No, it has been here a while")),
        ),
    ),
}
TITLES: dict[LazyFact, str] = {
    LazyFact.spot: "Its spot",
    LazyFact.height: "Its height",
    LazyFact.pot: "Its pot",
    LazyFact.medium: "Its growing medium",
    LazyFact.last_watering: "Its last watering",
    LazyFact.new_to_home: "New to the home",
}
BUTTON_LABELS: dict[LazyFact, str] = {
    LazyFact.spot: "📍 Spot",
    LazyFact.pot: "🪴 Pot",
    LazyFact.medium: "🌱 Medium",
}
MEDIA = {
    "soil": GrowingMedium.soil,
    "bark": GrowingMedium.bark,
    "pebbles": GrowingMedium.clay_pebbles_reservoir,
    "water": GrowingMedium.water_culture,
}
FACT_CODES: dict[LazyFact, str] = {
    LazyFact.spot: "sp",
    LazyFact.height: "ht",
    LazyFact.pot: "pt",
    LazyFact.medium: "md",
    LazyFact.last_watering: "lw",
    LazyFact.new_to_home: "nh",
}
FACT_BY_CODE = {code: fact for fact, code in FACT_CODES.items()}
HEIGHTS = {p.value: p for p in HeightPreset}
MATERIALS = {
    "plastic": PotMaterial.plastic,
    "terracotta": PotMaterial.terracotta,
    "glazed": PotMaterial.glazed_ceramic,
    "other": PotMaterial.other,
}


class IntakeQuestionScreen(Screen[IntakeQuestionParams]):
    name = "intake_question"
    code = "pq"
    params_model = IntakeQuestionParams

    def __init__(self, container: Container) -> None:
        self._flows = FlowStore(container)

    async def render(self, ctx: ScreenContext, params: IntakeQuestionParams) -> View:
        deps = ctx.deps
        plant = await deps.inventory.plant(params.plant_id)
        head = f"❓ <b>{esc(plant.nickname)}</b> · {TITLES[params.fact]}"
        if params.occurrence_id is None and not await deps.inventory.can_edit_facts(
            ctx.actor, plant.id
        ):
            return View(
                text=f"{head}\nOnly the admin, or the person who just added this plant, can fill this in."
            )
        step, data = await self._flows.step(ctx.chat_id, GROUP)
        iq = data.get("iq") or {}
        stage_no = (
            iq.get("stage", 0)
            if step is not None
            and iq.get("plant_id") == int(plant.id)
            and iq.get("fact") == params.fact
            else 0
        )
        if step == "height_exact":
            return View(
                text=f"{head}\nHow tall is it, in centimetres? Type a number, for example 60.",
                rows=(
                    (
                        Button(
                            label=CANCEL_LABEL,
                            callback_data=self._cb(params, plant.care_state_revision, "cancel"),
                        ),
                    ),
                ),
            )
        stage = FACT_STAGES[params.fact][min(stage_no, len(FACT_STAGES[params.fact]) - 1)]
        options = [
            Button(label=label, callback_data=self._cb(params, plant.care_state_revision, code))
            for code, label in stage.options
        ]
        rows = [tuple(options[i : i + 2]) for i in range(0, len(options), 2)]
        rows.append(
            (
                Button(
                    label="I don't know",
                    callback_data=self._cb(params, plant.care_state_revision, UNKNOWN),
                ),
                Button(
                    label="Not now", callback_data=self._cb(params, plant.care_state_revision, SKIP)
                ),
            )
        )
        lines = [head, stage.prompt]
        if params.fact is LazyFact.last_watering:
            lines.append("I will keep this as a reported estimate, not as care done in the app.")
        return View(text="\n".join(lines), rows=tuple(rows))

    @staticmethod
    def _cb(params: IntakeQuestionParams, rev: int, code: str) -> str:
        fact = FACT_CODES[params.fact]
        if params.occurrence_id is None:
            return IqCb(plant_id=params.plant_id, fact=fact, code=code).pack()
        return IqOccCb(occurrence_id=params.occurrence_id, fact=fact, code=code, rev=rev).pack()


async def last_watering_line(ctx: ScreenContext, plant: Plant) -> tuple[str, ...]:
    """Card line: an intake watering is shown as reported, never as care done in the app."""
    entry: CareEntry | None = await ctx.deps.care.last_watering(plant.id, include_intake=True)
    if entry is None or entry.origin.value != "intake":
        return ()
    days = round((ctx.now - entry.happened_at).total_seconds() / 86400)
    when = "today" if days <= 0 else f"about {days} days ago"
    who = await member_name(ctx.deps, entry.member_id)
    return (f"💧 Last watering: {when}, reported by {esc(who)}",)


def _window_for(plant: Plant, room_windows: tuple[Any, ...]) -> WindowId | None:
    placement = plant.placement
    if placement is not None and placement.window_id is not None:
        return placement.window_id
    return room_windows[0].id if len(room_windows) == 1 else None


async def _finish(nav: Navigator, state: FSMContext, notice: str | None = None) -> None:
    await state.clear()
    await nav.back(notice=notice)


async def _apply(
    fact: LazyFact,
    vals: dict[str, str],
    *,
    actor: Actor,
    ctx: ScreenContext,
    plant: Plant,
    occurrence_id: OccurrenceId | None,
) -> None:
    """Hand the collected answer to the method that owns the fact."""
    deps = ctx.deps
    inv = deps.inventory
    if fact is LazyFact.spot:
        windows: tuple[Any, ...] = ()
        if plant.placement is not None:
            windows = (await inv.room(plant.placement.room_id)).windows
        await inv.set_spot(
            actor,
            plant.id,
            _window_for(plant, windows),
            SpotDistance(vals["0"]),
            SpotSide(vals["1"]),
            occurrence_id=occurrence_id,
        )
    elif fact is LazyFact.height:
        await inv.set_height(actor, plant.id, HEIGHTS[vals["0"]], occurrence_id=occurrence_id)
    elif fact is LazyFact.pot:
        await inv.update_facts(
            actor,
            plant.id,
            PlantFactsUpdate(
                pot_size=PotSize(vals["0"]),
                drainage=Drainage(vals["1"]),
                pot_material=MATERIALS[vals["2"]],
            ),
            occurrence_id=occurrence_id,
        )
    elif fact is LazyFact.medium:
        await inv.update_facts(
            actor, plant.id, PlantFactsUpdate(medium=MEDIA[vals["0"]]), occurrence_id=occurrence_id
        )
    elif fact is LazyFact.last_watering:
        await deps.care.log_intake_watering(
            actor, plant.id, LastWateringBand(vals["0"]), occurrence_id=occurrence_id
        )
    else:
        await inv.update_facts(
            actor,
            plant.id,
            PlantFactsUpdate(new_to_home_on=ctx.today if vals["0"] == "yes" else None),
            occurrence_id=occurrence_id,
        )


async def _answer(
    query: CallbackQuery,
    actor: Actor,
    ctx: ScreenContext,
    deps: BotDeps,
    nav: Navigator,
    state: FSMContext,
    plant_id: PlantId,
    fact: LazyFact,
    code: str,
    occ: OccurrenceId | None = None,
    rev: int = 0,
) -> None:
    plant = await deps.inventory.plant(plant_id)
    if code == "cancel":
        await _finish(nav, state)
        return
    if code == UNKNOWN:
        await deps.inventory.set_fact_state(
            actor, plant.id, fact, FactState.unknown, occurrence_id=occ
        )
        await _finish(nav, state)
        return
    if code == SKIP:
        if occ is not None:
            await deps.tasks.complete(
                actor,
                occ,
                rev,
                CompletionInput(response=TaskResponse.not_now),
                operation_id=op_id("tg", query.from_user.id, message_id_of(query), occ),
            )
        else:
            await deps.inventory.set_fact_state(
                actor, plant.id, fact, FactState.skipped, occurrence_id=None
            )
        await _finish(nav, state)
        return
    stages = FACT_STAGES[fact]
    data = await state.get_data()
    raw = await state.get_state()
    iq = data.get("iq") or {}
    continuing = (
        raw is not None and iq.get("plant_id") == int(plant.id) and iq.get("fact") == fact.value
    )
    stage_no: int = iq.get("stage", 0) if continuing else 0
    valid = {c for c, _ in stages[min(stage_no, len(stages) - 1)].options}
    if code not in valid:
        await nav.refresh()
        return
    vals: dict[str, str] = dict(iq.get("vals", {})) if continuing else {}
    vals[str(stage_no)] = code
    if fact is LazyFact.height and code == "exact":
        await state.set_state(IntakeStates.height_exact)
        await state.update_data(
            iq={"plant_id": int(plant.id), "fact": fact.value, "stage": 0, "vals": vals}
        )
        await nav.refresh()
        return
    if stage_no + 1 < len(stages):
        await state.set_state(IntakeStates.asking)
        await state.update_data(
            iq={
                "plant_id": int(plant.id),
                "fact": fact.value,
                "stage": stage_no + 1,
                "vals": vals,
            }
        )
        await nav.refresh()
        return
    await _apply(fact, vals, actor=actor, ctx=ctx, plant=plant, occurrence_id=occ)
    await _finish(nav, state)


def build_router() -> Any:
    router = make_router("plants_lazy")

    @router.callback_query(IqCb.filter())
    async def on_answer(
        query: CallbackQuery,
        callback_data: IqCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        fact = FACT_BY_CODE[callback_data.fact]
        await _answer(
            query, actor, ctx, deps, nav, state, callback_data.plant_id, fact, callback_data.code
        )

    @router.callback_query(IqOccCb.filter())
    async def on_occurrence_answer(
        query: CallbackQuery,
        callback_data: IqOccCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        occ = callback_data.occurrence_id
        plant_id = (await deps.tasks.get(occ)).plant_id
        fact = FACT_BY_CODE[callback_data.fact]
        await _answer(
            query,
            actor,
            ctx,
            deps,
            nav,
            state,
            plant_id,
            fact,
            callback_data.code,
            occ,
            callback_data.rev,
        )

    @router.message(IntakeStates.height_exact, F.text)
    async def on_height(
        message: Message,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        data = await state.get_data()
        iq = data.get("iq") or {}
        current = await nav.current()
        occ = getattr(current.params, "occurrence_id", None) if current and current.params else None
        try:
            centimetres = float((message.text or "").replace(",", ".").strip())
        except ValueError:
            centimetres = math.nan
        if not math.isfinite(centimetres) or centimetres <= 0:
            await nav.refresh(notice=HEIGHT_HINT)
            return
        try:
            await deps.inventory.set_height(
                actor,
                PlantId(iq["plant_id"]),
                HeightPreset.exact,
                centimetres / 100,
                occurrence_id=occ,
            )
        except ValidationFailed:
            await nav.refresh(notice=HEIGHT_HINT)
            return
        await _finish(nav, state)

    return router


def intake_button(registry: Any, plant: Plant, fact: LazyFact) -> Button:
    """A button that opens a lazy-fact question (the edit screen uses it for spot, pot and medium)."""
    return screen_button(
        registry,
        BUTTON_LABELS[fact],
        "intake_question",
        IntakeQuestionParams(plant_id=plant.id, fact=fact),
    )

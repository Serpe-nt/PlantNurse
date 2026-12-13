"""Lazy facts: one question at a time, from a card's first open or an intake-question item (step 2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from aiogram import F
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from plantnurse.bot.plants.callbacks import IqCb, IqOccCb
from plantnurse.bot.plants.common import FlowStore, make_router, member_name, message_id_of, op_id
from plantnurse.bot.plants.constants import CANCEL_LABEL
from plantnurse.bot.plants.sizes import (
    PLANT_HEIGHT_HINT,
    PLANT_HEIGHT_MAX_CM,
    PLANT_WIDTH_HINT,
    PLANT_WIDTH_MAX_CM,
    POT_HINT,
    parse_cm,
    parse_pot,
)
from plantnurse.bot.plants.states import AddStates, IntakeStates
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
UNKNOWN, SKIP, LATER, CANCEL = "unknown", "skip", "later", "cancel"
HEIGHT_MAX_CM = 1000.0  # a typed canopy height above this is mistyped; the services judge the rest
SKIP_LABEL, NOT_NOW_LABEL, LATER_LABEL = "Skip", "Not now", "Finish later"
ADD_ORDER = (  # the order Inventory.next_missing_fact asks in
    LazyFact.spot,
    LazyFact.height,
    LazyFact.pot,
    LazyFact.medium,
    LazyFact.last_watering,
    LazyFact.new_to_home,
)
# What a typed answer is: the prompt shown while waiting for it (Cancel or Skip leaves it).
TYPED_PROMPT = {
    "exact": "How tall is it, in centimetres? Type a number, for example 60.",
    "pot": (
        "Type the pot's size in cm: the width, or width x height, like 18 x 16. "
        "A square or rectangular pot: width x depth x height."
    ),
    "ph": "How tall is the plant itself, without the pot? Type the height in cm, for example 60.",
    "pw": "How wide is it across the leaves? Type the width in cm, for example 40.",
}
TYPED_HINT = {
    "exact": HEIGHT_HINT,
    "pot": POT_HINT,
    "ph": PLANT_HEIGHT_HINT,
    "pw": PLANT_WIDTH_HINT,
}


@dataclass(frozen=True)
class Stage:
    prompt: str
    options: tuple[tuple[str, str], ...] = ()  # (callback code, button label)
    typed: str | None = None  # a stage answered by typing: the key of TYPED_PROMPT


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
        Stage("How tall is the plant itself, without the pot?", typed="ph"),
        Stage("How wide is it across the leaves?", typed="pw"),
    ),
    LazyFact.pot: (
        Stage(
            "How big is the pot?",
            (
                ("small", "Small"),
                ("medium", "Medium"),
                ("large", "Large"),
                ("extra_large", "Extra large"),
                ("type", "📏 Type the size"),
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
TYPES_A_VALUE = {  # (fact, option code) that waits for a typed answer, and which one
    (LazyFact.height, "exact"): "exact",
    (LazyFact.pot, "type"): "pot",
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
    LazyFact.height: "📏 Height and size",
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


@dataclass
class Flow:
    """The live question flow of a chat for one plant and fact (a fresh one when none is under way)."""

    stage: int = 0
    vals: dict[str, Any] = field(
        default_factory=dict
    )  # stage answers by stage number; typed values
    typed: str | None = None  # waiting for a typed answer of this kind
    add: dict[str, Any] | None = None  # Add plant: {"done": [fact values], "problems": bool}


def live_flow(step: str | None, data: dict[str, Any], plant_id: PlantId, fact: LazyFact) -> Flow:
    iq = data.get("iq") or {}
    if step is None or iq.get("plant_id") != int(plant_id) or iq.get("fact") != fact.value:
        return Flow()
    return Flow(iq.get("stage", 0), dict(iq.get("vals", {})), iq.get("typed"), iq.get("add"))


def _iq(plant_id: PlantId, fact: LazyFact, flow: Flow) -> dict[str, Any]:
    return {
        "plant_id": int(plant_id),
        "fact": fact.value,
        "stage": flow.stage,
        "vals": flow.vals,
        "typed": flow.typed,
        "add": flow.add,
    }


async def stages_for(
    deps: BotDeps, actor: Actor, plant: Plant, fact: LazyFact, occurrence_id: OccurrenceId | None
) -> tuple[Stage, ...]:
    """The stages to ask; a member answering through a task, who cannot edit facts, gets no plant sizes."""
    stages = FACT_STAGES[fact]
    if (
        fact is LazyFact.height
        and occurrence_id is not None
        and not await deps.inventory.can_edit_facts(actor, plant.id)
    ):
        return stages[:1]
    return stages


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
        flow = live_flow(step, data, plant.id, params.fact)
        stages = await stages_for(ctx.deps, ctx.actor, plant, params.fact, params.occurrence_id)
        stage = stages[min(flow.stage, len(stages) - 1)]
        adding = flow.add is not None
        rev = plant.care_state_revision
        rows: list[tuple[Button, ...]] = []
        if flow.typed in ("exact", "pot"):  # waiting for a number; Cancel leaves
            rows.append((Button(label=CANCEL_LABEL, callback_data=self._cb(params, rev, CANCEL)),))
            return View(text=f"{head}\n{TYPED_PROMPT[flow.typed]}", rows=tuple(rows))
        if flow.typed is None:
            options = [
                Button(label=label, callback_data=self._cb(params, rev, code))
                for code, label in stage.options
            ]
            rows = [tuple(options[i : i + 2]) for i in range(0, len(options), 2)]
        rows.append(
            (
                Button(label="I don't know", callback_data=self._cb(params, rev, UNKNOWN)),
                Button(
                    label=SKIP_LABEL if adding else NOT_NOW_LABEL,
                    callback_data=self._cb(params, rev, SKIP),
                ),
            )
        )
        if adding:
            rows.append((Button(label=LATER_LABEL, callback_data=self._cb(params, rev, LATER)),))
        lines = [head, TYPED_PROMPT[flow.typed] if flow.typed else stage.prompt]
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


@dataclass
class Run:
    """Everything one answer needs: who, where, which plant and fact, and the flow so far."""

    container: Container
    actor: Actor
    ctx: ScreenContext
    deps: BotDeps
    nav: Navigator
    state: FSMContext
    plant: Plant
    fact: LazyFact
    flow: Flow
    op: str  # operation ID of the tap or message, for completing a task
    occ: OccurrenceId | None = None
    rev: int = 0


async def run_for(
    container: Container,
    actor: Actor,
    ctx: ScreenContext,
    deps: BotDeps,
    nav: Navigator,
    state: FSMContext,
    plant_id: PlantId,
    fact: LazyFact,
    op: str,
    occ: OccurrenceId | None = None,
    rev: int = 0,
) -> Run:
    raw = await state.get_state() or ""
    step = raw.split(":", 1)[1] if raw.startswith(f"{GROUP}:") else None
    plant = await deps.inventory.plant(plant_id)
    flow = live_flow(step, await state.get_data(), plant.id, fact)
    return Run(
        container,
        actor,
        ctx,
        deps,
        nav,
        state,
        plant,
        fact,
        flow,
        op,
        occ,
        rev or plant.care_state_revision,
    )


async def _finish(nav: Navigator, state: FSMContext, notice: str | None = None) -> None:
    await state.clear()
    await nav.back(notice=notice)


async def _store(run: Run, stage: int, vals: dict[str, Any], typed: str | None) -> None:
    """Remember where the question is: the stage, the answers so far, and a typed answer awaited."""
    run.flow = Flow(stage, vals, typed, run.flow.add)
    await run.state.set_state(IntakeStates.typing if typed else IntakeStates.asking)
    await run.state.update_data(iq=_iq(run.plant.id, run.fact, run.flow))


async def continue_add(
    container: Container,
    deps: BotDeps,
    nav: Navigator,
    state: FSMContext,
    plant_id: PlantId,
    add: dict[str, Any],
    notice: str | None = None,
) -> None:
    """Add plant: ask the next fact not answered and not yet offered, or end on the plant card."""
    states = await deps.inventory.fact_states(plant_id)
    nxt = next(
        (
            f
            for f in ADD_ORDER
            if f.value not in add["done"]
            and states.get(f) not in (FactState.answered, FactState.unknown)
        ),
        None,
    )
    if nxt is None:
        await end_add(container, deps, nav, state, plant_id, add)
        return
    await state.set_state(IntakeStates.asking)
    await state.update_data(iq=_iq(plant_id, nxt, Flow(add=add)))
    await nav.open(
        "intake_question", IntakeQuestionParams(plant_id=plant_id, fact=nxt), notice=notice
    )


async def end_add(
    container: Container,
    deps: BotDeps,
    nav: Navigator,
    state: FSMContext,
    plant_id: PlantId,
    add: dict[str, Any],
) -> None:
    """Add plant is over (all asked, Finish later or Cancel): show the result screen of Add plant."""
    seen = (await state.get_data()).get("seen", [])
    await state.clear()
    await state.set_data({"seen": seen, "plant_id": int(plant_id), "problems": add.get("problems")})
    await state.set_state(AddStates.done)
    await nav.open("add_plant")


async def _next(run: Run) -> None:
    """The question is over: back to where it was asked, or on to the next fact of Add plant."""
    add = run.flow.add
    if add is None:
        await _finish(run.nav, run.state)
        return
    add = {**add, "done": [*add["done"], run.fact.value]}
    await continue_add(run.container, run.deps, run.nav, run.state, run.plant.id, add)


async def _settle(run: Run, code: str) -> None:
    """ "I don't know" stores the state unknown; skipping asks again later (a task is put off)."""
    deps, plant = run.deps, run.plant
    if code == UNKNOWN:
        await deps.inventory.set_fact_state(
            run.actor, plant.id, run.fact, FactState.unknown, occurrence_id=run.occ
        )
    elif run.occ is not None:
        await deps.tasks.complete(
            run.actor,
            run.occ,
            run.rev,
            CompletionInput(response=TaskResponse.not_now),
            operation_id=run.op,
        )
    else:
        await deps.inventory.set_fact_state(
            run.actor, plant.id, run.fact, FactState.skipped, occurrence_id=None
        )


async def _apply(run: Run, vals: dict[str, Any]) -> None:
    """Hand the collected answer to the method that owns the fact."""
    deps, actor, plant, occ = run.deps, run.actor, run.plant, run.occ
    inv = deps.inventory
    fact = run.fact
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
            occurrence_id=occ,
        )
    elif fact is LazyFact.height:
        stand = vals["0"]
        if stand in (UNKNOWN, SKIP):
            await _settle(run, stand)
        else:
            width = vals["pw"] / 100 if "pw" in vals else None
            await inv.set_height(
                actor,
                plant.id,
                HEIGHTS[stand],
                vals["exact_m"] if stand == "exact" else None,
                canopy_width_m=width,
                occurrence_id=occ,
            )
        if "ph" in vals:
            await inv.update_facts(actor, plant.id, PlantFactsUpdate(plant_height_cm=vals["ph"]))
    elif fact is LazyFact.pot:
        if vals["0"] == "type":  # typed centimetres; the services set the nearest size word
            size: dict[str, Any] = {"pot_diameter_cm": vals["d"], "pot_height_cm": vals.get("h")}
        else:  # a size word replaces any typed centimetres
            size = {
                "pot_size": PotSize(vals["0"]),
                "pot_diameter_cm": None,
                "pot_height_cm": None,
            }
        await inv.update_facts(
            actor,
            plant.id,
            PlantFactsUpdate(
                **size, drainage=Drainage(vals["1"]), pot_material=MATERIALS[vals["2"]]
            ),
            occurrence_id=occ,
        )
    elif fact is LazyFact.medium:
        await inv.update_facts(
            actor, plant.id, PlantFactsUpdate(medium=MEDIA[vals["0"]]), occurrence_id=occ
        )
    elif fact is LazyFact.last_watering:
        await deps.care.log_intake_watering(
            actor, plant.id, LastWateringBand(vals["0"]), occurrence_id=occ
        )
    else:
        await inv.update_facts(
            actor,
            plant.id,
            PlantFactsUpdate(new_to_home_on=run.ctx.today if vals["0"] == "yes" else None),
            occurrence_id=occ,
        )


async def _step_on(run: Run, stage_no: int, vals: dict[str, Any]) -> None:
    """Stage answered: ask the next stage, or apply everything and move on."""
    stages = await stages_for(run.deps, run.actor, run.plant, run.fact, run.occ)
    nxt = stage_no + 1
    if run.fact is LazyFact.height and nxt == 2 and vals.get("0") in (UNKNOWN, SKIP):
        nxt = len(stages)  # a width needs a stand: set_height records both
    if nxt < len(stages):
        await _store(run, nxt, vals, stages[nxt].typed)
        await run.nav.refresh()
        return
    try:
        await _apply(run, vals)
    except ValidationFailed:  # a typed size the services refuse: ask again, keeping the plant sizes
        if run.fact not in (LazyFact.height, LazyFact.pot):
            raise
        kept = {k: v for k, v in vals.items() if k in ("ph", "pw")}
        await _store(run, 0, kept, None)
        await run.nav.refresh(notice=TYPED_HINT["pot" if run.fact is LazyFact.pot else "exact"])
        return
    await _next(run)


async def answer(run: Run, code: str) -> None:
    """One tap on a question's button."""
    flow = run.flow
    if code in (CANCEL, LATER):  # leaves; in Add plant the plant is kept and the rest asked later
        if flow.add is not None:
            await end_add(run.container, run.deps, run.nav, run.state, run.plant.id, flow.add)
        else:
            await _finish(run.nav, run.state)
        return
    stages = await stages_for(run.deps, run.actor, run.plant, run.fact, run.occ)
    stage_no = min(flow.stage, len(stages) - 1)
    stage = stages[stage_no]
    vals = dict(flow.vals)
    if code in (UNKNOWN, SKIP):
        if run.fact is LazyFact.height and stage_no == 0 and len(stages) > 1:
            vals["0"] = code  # no stand to record, but the plant's own height can still be asked
            await _step_on(run, 0, vals)
        elif stage.typed is not None:  # a plant size left unset
            await _step_on(run, stage_no, vals)
        else:
            await _settle(run, code)
            await _next(run)
        return
    if code not in {c for c, _ in stage.options}:
        await run.nav.refresh()
        return
    vals[str(stage_no)] = code
    typed = TYPES_A_VALUE.get((run.fact, code))
    if typed is not None:
        await _store(run, stage_no, vals, typed)
        await run.nav.refresh()
        return
    await _step_on(run, stage_no, vals)


async def typed_answer(run: Run, text: str) -> None:
    """A typed number or size; one that does not parse keeps the question and says what is expected."""
    kind = run.flow.typed
    assert kind is not None
    vals = dict(run.flow.vals)
    value: Any
    if kind == "pot":
        value = parse_pot(text)
        if value is not None:
            vals["d"], vals["h"] = value
    else:
        limit = {"exact": HEIGHT_MAX_CM, "ph": PLANT_HEIGHT_MAX_CM, "pw": PLANT_WIDTH_MAX_CM}[kind]
        value = parse_cm(text, limit)
        if value is not None:
            vals[kind] = value
            if kind == "exact":
                vals["exact_m"] = value / 100
    if value is None:
        await run.nav.refresh(notice=TYPED_HINT[kind])
        return
    await _step_on(run, run.flow.stage, vals)


def build_router(container: Container) -> Any:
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
        op = op_id("tg", query.from_user.id, message_id_of(query), callback_data.plant_id)
        run = await run_for(
            container, actor, ctx, deps, nav, state, callback_data.plant_id, fact, op
        )
        await answer(run, callback_data.code)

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
        op = op_id("tg", query.from_user.id, message_id_of(query), occ)
        run = await run_for(
            container, actor, ctx, deps, nav, state, plant_id, fact, op, occ, callback_data.rev
        )
        await answer(run, callback_data.code)

    @router.message(IntakeStates.typing, F.text)
    async def on_typed(
        message: Message,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        iq = (await state.get_data()).get("iq") or {}
        current = await nav.current()
        occ = getattr(current.params, "occurrence_id", None) if current and current.params else None
        op = op_id("tg", message.chat.id, message.message_id, occ)
        run = await run_for(
            container,
            actor,
            ctx,
            deps,
            nav,
            state,
            PlantId(iq["plant_id"]),
            LazyFact(iq["fact"]),
            op,
            occ,
        )
        await typed_answer(run, message.text or "")

    return router


def intake_button(registry: Any, plant: Plant, fact: LazyFact) -> Button:
    """A button that opens a lazy-fact question (the edit screen uses it for spot, height, pot and medium)."""
    return screen_button(
        registry,
        BUTTON_LABELS[fact],
        "intake_question",
        IntakeQuestionParams(plant_id=plant.id, fact=fact),
    )

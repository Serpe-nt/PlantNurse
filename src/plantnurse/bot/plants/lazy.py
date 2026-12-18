"""Lazy facts: one question at a time, from a card's first open or an intake-question item (step 2)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Final
from zoneinfo import ZoneInfo

from aiogram import F
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from plantnurse.bot.plants.callbacks import IqCb, IqOccCb
from plantnurse.bot.plants.common import (
    FlowStore,
    clear_flow,
    make_router,
    member_name,
    message_id_of,
    op_id,
)
from plantnurse.bot.plants.copy import COPY, EN
from plantnurse.bot.plants.sizes import (
    PLANT_HEIGHT_CONFIRM_BELOW_CM,
    PLANT_HEIGHT_MAX_CM,
    PLANT_WIDTH_MAX_CM,
    POT_WIDTH_CONFIRM_BELOW_CM,
    has_separator,
    parse_cm,
    parse_pot,
)
from plantnurse.bot.plants.states import AddStates, IntakeStates
from plantnurse.bot.screens.rooms import facing
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.copy import COPY as UI
from plantnurse.bot.ui.copy import line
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
    Language,
    LastWateringBand,
    LazyFact,
    PotMaterial,
    PotSize,
    SpotDistance,
    SpotSide,
    TaskResponse,
    Wall,
)
from plantnurse.domain.errors import Conflict, PermissionDenied, ValidationFailed
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.services import (
    CareEntry,
    CompletionInput,
    Plant,
    PlantFactsUpdate,
    Room,
    Window,
)
from plantnurse.i18n import fmt_number

GROUP = "IntakeStates"
UNKNOWN, SKIP, LATER, CANCEL = "unknown", "skip", "later", "cancel"
CONFIRM, AGAIN = "ok", "again"  # the answers to "is that right?" for an unusually small typed size
ALREADY_LINE: Final = COPY.t(
    EN, "line.already"
)  # English; other languages: COPY.t(lang, "line.already")
CONFIRMED_KEYS = {
    "pot": ("d", "h"),
    "exact": ("exact", "exact_m"),
}  # what a typed answer stored, by kind
HEIGHT_MAX_CM = 1000.0  # a typed canopy height above this is mistyped; the services judge the rest
ADD_ORDER = (  # the order Inventory.next_missing_fact asks in
    LazyFact.spot,
    LazyFact.height,
    LazyFact.pot,
    LazyFact.medium,
    LazyFact.last_watering,
    LazyFact.new_to_home,
)
# What a typed answer is: the catalog key of the prompt shown while waiting for it (Cancel or Skip leaves it).
TYPED_PROMPT = {kind: f"q.typed.{kind}" for kind in ("exact", "pot", "ph", "pw")}
TYPED_HINT = {  # the catalog key of the hint for a typed answer that did not fit
    "exact": "hint.height",
    "pot": "hint.pot",
    "ph": "hint.plant_height",
    "pw": "hint.plant_width",
}


@dataclass(frozen=True)
class Stage:
    key: str  # catalog key of the prompt; an option's label is the key of "<key>.<code>"
    options: tuple[str, ...] = ()  # callback codes
    typed: str | None = None  # a stage answered by typing: the key of TYPED_PROMPT
    windows: tuple[tuple[str, Wall, int], ...] = ()  # a window pick: (code, wall, number or 0)
    rotation_deg: float = 0.0  # of the room, to name the window's side

    def codes(self) -> set[str]:
        return {*self.options, *(code for code, _, _ in self.windows)}

    def choices(self, lang: Language) -> list[tuple[str, str]]:
        """(callback code, button label) in the reader's language."""
        found = [(code, COPY.t(lang, f"{self.key}.{code}")) for code in self.options]
        for code, wall, number in self.windows:
            side = facing(self.rotation_deg, wall, lang)
            text = COPY.t(lang, "q.window", side=side, number=f" {number}" if number else "")
            found.append((code, text[:1].upper() + text[1:]))
        return found


FACT_STAGES: dict[LazyFact, tuple[Stage, ...]] = {
    LazyFact.spot: (
        Stage("q.spot.0", ("sill", "under_1m", "between_1_2m", "between_2_3m", "over_3m")),
        Stage("q.spot.1", ("left", "centre", "right")),
    ),
    LazyFact.height: (
        Stage("q.height.0", ("floor", "sill", "shelf", "table", "exact")),
        Stage("q.typed.ph", typed="ph"),
        Stage("q.typed.pw", typed="pw"),
    ),
    LazyFact.pot: (
        Stage("q.pot.0", ("small", "medium", "large", "extra_large", "type")),
        Stage("q.pot.1", ("yes", "no", "unknown")),
        Stage("q.pot.2", ("plastic", "terracotta", "glazed", "other")),
    ),
    LazyFact.medium: (Stage("q.medium.0", ("soil", "bark", "pebbles", "water")),),
    LazyFact.last_watering: (
        Stage("q.last_watering.0", ("today", "few_days", "about_week", "longer")),
    ),
    LazyFact.new_to_home: (Stage("q.new_to_home.0", ("yes", "no")),),
}
TYPES_A_VALUE = {  # (fact, option code) that waits for a typed answer, and which one
    (LazyFact.height, "exact"): "exact",
    (LazyFact.pot, "type"): "pot",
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
    if fact is LazyFact.spot:
        room = await _room_of(deps, plant)
        if room is None or not room.windows:
            return (Stage("line.no_window"),)  # nothing to answer: "I don't know" settles it
        if len(room.windows) > 1:
            return (_window_stage(room.rotation_deg, room.windows), *stages)
    if fact is LazyFact.height:
        if occurrence_id is not None and not await deps.inventory.can_edit_facts(actor, plant.id):
            return stages[:1]
        known = plant.plant_height_cm is not None
        # a height that was left out while the plant's own height is known: only the stand is missing
        if known and (await deps.inventory.fact_states(plant.id)).get(fact) not in (
            FactState.answered,
            FactState.unknown,
        ):
            return stages[:1]
    return stages


async def _room_of(deps: BotDeps, plant: Plant) -> Room | None:
    return None if plant.placement is None else await deps.inventory.room(plant.placement.room_id)


def _window_stage(rotation_deg: float, windows: tuple[Window, ...]) -> Stage:
    """Which window, named by the compass side it faces (a number tells two on one side apart)."""
    sides = [facing(rotation_deg, w.wall) for w in windows]
    seen: dict[str, int] = {}
    options: list[tuple[str, Wall, int]] = []
    for window, side in zip(windows, sides, strict=True):
        seen[side] = seen.get(side, 0) + 1
        options.append(
            (f"w{int(window.id)}", window.wall, seen[side] if sides.count(side) > 1 else 0)
        )
    return Stage("q.which_window", windows=tuple(options), rotation_deg=rotation_deg)


class IntakeQuestionScreen(Screen[IntakeQuestionParams]):
    name = "intake_question"
    code = "pq"
    params_model = IntakeQuestionParams

    def __init__(self, container: Container) -> None:
        self._flows = FlowStore(container)

    async def on_open(self, ctx: ScreenContext, params: IntakeQuestionParams) -> None:
        """A question opened fresh (Edit, the card, a task) starts its own flow, not one left behind."""
        await self._flows.arrive_at_question(ctx.chat_id)

    async def render(self, ctx: ScreenContext, params: IntakeQuestionParams) -> View:
        deps = ctx.deps
        lang = ctx.lang
        plant = await deps.inventory.plant(params.plant_id)
        head = COPY.t(
            lang,
            "q.head",
            name=esc(plant.nickname),
            title=COPY.t(lang, f"q.title.{params.fact.value}"),
        )
        if params.occurrence_id is None and not await deps.inventory.can_edit_facts(
            ctx.actor, plant.id
        ):
            return View(text=f"{head}\n{COPY.t(lang, 'q.admin_only')}")
        step, data = await self._flows.step(ctx.chat_id, GROUP)
        flow = live_flow(step, data, plant.id, params.fact)
        stages = await stages_for(ctx.deps, ctx.actor, plant, params.fact, params.occurrence_id)
        at = min(flow.stage, len(stages) - 1)
        stage = stages[at]
        adding = flow.add is not None
        rev = plant.care_state_revision

        def cb(code: str) -> str:
            return self._cb(params, rev, code, at)

        rows: list[tuple[Button, ...]] = []
        if (kind := flow.vals.get("confirm")) and flow.typed:  # a very small size: is it meant?
            value = fmt_number(lang, flow.vals["d" if kind == "pot" else kind], None)
            sentence = "q.confirm_wide" if kind in ("pot", "pw") else "q.confirm"
            rows.append(
                (
                    Button(label=COPY.t(lang, "q.confirm_yes"), callback_data=cb(CONFIRM)),
                    Button(label=COPY.t(lang, "q.confirm_again"), callback_data=cb(AGAIN)),
                )
            )
            return View(text=f"{head}\n{COPY.t(lang, sentence, value=value)}", rows=tuple(rows))
        if flow.typed in ("exact", "pot"):  # waiting for a number; Cancel leaves
            rows.append((Button(label=UI.t(lang, "nav.cancel"), callback_data=cb(CANCEL)),))
            return View(text=f"{head}\n{COPY.t(lang, TYPED_PROMPT[flow.typed])}", rows=tuple(rows))
        if flow.typed is None:
            options = [
                Button(label=label, callback_data=cb(code)) for code, label in stage.choices(lang)
            ]
            rows = [tuple(options[i : i + 2]) for i in range(0, len(options), 2)]
        # "I don't know" cannot undo an answer: Edit does not offer it on the first screen of an answered fact
        answered = (await deps.inventory.fact_states(plant.id)).get(
            params.fact
        ) is FactState.answered
        idk = not (answered and not adding and params.occurrence_id is None and at == 0)
        rows.append(
            (
                *(
                    (Button(label=COPY.t(lang, "q.dont_know"), callback_data=cb(UNKNOWN)),)
                    if idk
                    else ()
                ),
                Button(
                    label=COPY.t(lang, "q.skip" if adding else "q.not_now"), callback_data=cb(SKIP)
                ),
            )
        )
        if adding:
            rows.append((Button(label=COPY.t(lang, "q.later"), callback_data=cb(LATER)),))
        lines = [head, COPY.t(lang, TYPED_PROMPT[flow.typed] if flow.typed else stage.key)]
        if params.fact is LazyFact.last_watering:
            lines.append(COPY.t(lang, "q.reported_estimate"))
        return View(text="\n".join(lines), rows=tuple(rows))

    @staticmethod
    def _cb(params: IntakeQuestionParams, rev: int, code: str, stage: int) -> str:
        fact = FACT_CODES[params.fact]
        if params.occurrence_id is None:
            return IqCb(plant_id=params.plant_id, fact=fact, code=code, stage=str(stage)).pack()
        return IqOccCb(
            occurrence_id=params.occurrence_id, fact=fact, code=code, rev=rev, stage=str(stage)
        ).pack()


async def last_watering_line(ctx: ScreenContext, plant: Plant) -> tuple[str, ...]:
    """Card line: an intake watering is shown as reported, never as care done in the app."""
    entry: CareEntry | None = await ctx.deps.care.last_watering(plant.id, include_intake=True)
    if entry is None or entry.origin.value != "intake":
        return ()
    lang = ctx.lang
    zone = ZoneInfo(await ctx.deps.household.time_zone())
    # calendar days in the household zone: an answer of 21:00 is "1 day ago" at 08:00 the next morning
    days = (ctx.today - entry.happened_at.astimezone(zone).date()).days
    when = COPY.t(lang, "q.when_today") if days <= 0 else COPY.n(lang, "q.when_days", days)
    who = await member_name(ctx.deps, entry.member_id, lang)
    return (COPY.t(lang, "q.last_watering_line", when=when, who=esc(who)),)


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
    editing: bool = False  # opened from the Edit screen: Not now leaves, changing nothing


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
    parent = await nav.parent()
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
        editing=occ is None
        and flow.add is None
        and parent is not None
        and parent.name == "edit_plant",
    )


async def _finish(nav: Navigator, state: FSMContext, notice: str | None = None) -> None:
    await clear_flow(state)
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
    plant = await deps.inventory.plant(plant_id)
    nxt: LazyFact | None = None
    for fact in ADD_ORDER:
        if fact.value in add["done"] or states.get(fact) in (FactState.answered, FactState.unknown):
            continue
        room = await _room_of(deps, plant)
        if fact is LazyFact.spot and (room is None or not room.windows):
            # nothing to measure from: the spot is unknown, and not asked
            await deps.inventory.set_fact_state(nav.actor, plant_id, fact, FactState.unknown)
            continue
        nxt = fact
        break
    if nxt is None:
        await end_add(container, deps, nav, state, plant_id, add)
        return
    here = await nav.current()
    arriving = here is None or here.name != "intake_question"
    await state.set_state(IntakeStates.asking)
    # "opening": Add plant's own question, which on_open keeps; any other arrival starts its own flow
    await state.update_data(iq={**_iq(plant_id, nxt, Flow(add=add)), "opening": arriving})
    await nav.open(  # in place of Add plant, so Done and Back from the result leave it
        "intake_question",
        IntakeQuestionParams(plant_id=plant_id, fact=nxt),
        notice=notice,
        replace=True,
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
    await clear_flow(state, seen=seen, plant_id=int(plant_id), problems=add.get("problems"))
    await state.set_state(AddStates.done)
    await nav.open("add_plant", replace=True)
    await state.update_data(shown=True)  # a later arrival at Add plant then starts afresh


async def _next(run: Run) -> None:
    """The question is over: back to where it was asked, or on to the next fact of Add plant."""
    add = run.flow.add
    if add is None:
        await _finish(run.nav, run.state)
        return
    add = {**add, "done": [*add["done"], run.fact.value]}
    await continue_add(run.container, run.deps, run.nav, run.state, run.plant.id, add)


async def _unless_withdrawn(run: Run, write: Callable[[], Awaitable[None]]) -> None:
    """Write the answer; when its task was withdrawn meanwhile, keep it as an answer without the task.

    A task that is no longer open raises Conflict for either cause (services.md Inventory rule 9). Only a
    fact that is really answered is "already answered"; otherwise the answer is stored with no task.
    """
    try:
        await write()
    except Conflict as exc:
        if run.occ is None or exc.reason != "occurrence_not_open":
            raise
        done = (FactState.answered, FactState.unknown)
        if (await run.deps.inventory.fact_states(run.plant.id)).get(run.fact) in done:
            raise
        withdrawn, run.occ = run.occ, None
        try:
            await write()
        except (
            PermissionDenied
        ):  # a helper may write a fact only through its open task (services.md Inventory rule 3)
            run.occ = withdrawn
            raise exc from None  # the question is over: answer() says so


async def _settle(run: Run, code: str) -> None:
    """ "I don't know" stores the state unknown; skipping asks again later (a task is put off)."""
    deps, plant = run.deps, run.plant
    if code == UNKNOWN:
        await _unless_withdrawn(
            run,
            lambda: deps.inventory.set_fact_state(
                run.actor, plant.id, run.fact, FactState.unknown, occurrence_id=run.occ
            ),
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
    await _unless_withdrawn(run, lambda: _apply_now(run, vals))


class _WindowsChanged(Exception):
    """The room's windows changed while the spot question was open: the answers no longer fit."""


async def _apply_now(run: Run, vals: dict[str, Any]) -> None:
    deps, actor, plant, occ = run.deps, run.actor, run.plant, run.occ
    inv = deps.inventory
    fact = run.fact
    if fact is LazyFact.spot:
        room = await _room_of(deps, plant)
        windows = () if room is None else room.windows
        lead = 1 if len(windows) > 1 else 0  # the window pick comes first when there are several
        window = windows[0].id if len(windows) == 1 else None
        if lead:
            window = next((w.id for w in windows if f"w{int(w.id)}" == vals["0"]), None)
        side = vals.get(str(lead + 1))
        try:
            distance = SpotDistance(vals[str(lead)])
            # a side left out is the middle of the window: the position estimate
            chosen = SpotSide.centre if side is None else SpotSide(side)
        except ValueError:
            raise _WindowsChanged from None
        if lead and window is None:
            raise _WindowsChanged
        await inv.set_spot(actor, plant.id, window, distance, chosen, occurrence_id=occ)
    elif fact is LazyFact.height:
        stand = vals["0"]
        if "ph" in vals:  # the plant's own height first: the stand then writes one placement
            await inv.update_facts(actor, plant.id, PlantFactsUpdate(plant_height_cm=vals["ph"]))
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
    elif fact is LazyFact.pot:
        if vals["0"] == "type":  # typed centimetres; the services set the nearest size word
            size: dict[str, Any] = {"pot_diameter_cm": vals["d"], "pot_height_cm": vals.get("h")}
        else:  # a size word replaces any typed centimetres
            size = {
                "pot_size": PotSize(vals["0"]),
                "pot_diameter_cm": None,
                "pot_height_cm": None,
            }
        if "1" in vals:  # a sub-screen that was skipped stays as it was
            size["drainage"] = Drainage(vals["1"])
        if "2" in vals:
            size["pot_material"] = MATERIALS[vals["2"]]
        await inv.update_facts(actor, plant.id, PlantFactsUpdate(**size), occurrence_id=occ)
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
    if (
        run.fact is LazyFact.height
        and nxt < len(stages)
        and stages[nxt].typed == "pw"
        and vals.get("0") in (UNKNOWN, SKIP)
    ):
        nxt = len(stages)  # a width needs a stand: set_height records both
    if nxt < len(stages):
        await _store(run, nxt, vals, stages[nxt].typed)
        await run.nav.refresh()
        return
    try:
        await _apply(run, vals)
    except _WindowsChanged:  # ask the spot again from the first stage, with the room as it is now
        await _store(run, 0, {}, None)
        await run.nav.refresh(notice=COPY.t(run.ctx.lang, "line.windows_changed"))
        return
    except ValidationFailed:  # a typed size the services refuse: ask again, keeping the plant sizes
        if run.fact not in (LazyFact.height, LazyFact.pot):
            raise
        kept = {k: v for k, v in vals.items() if k in ("ph", "pw")}
        await _store(run, 0, kept, None)
        hint = TYPED_HINT["pot" if run.fact is LazyFact.pot else "exact"]
        await run.nav.refresh(notice=COPY.t(run.ctx.lang, hint))
        return
    await _next(run)


async def _is_live(run: Run) -> bool:
    """Whether the screen showing is this plant's question for this fact."""
    current = await run.nav.current()
    params = current.params if current is not None else None
    return (
        current is not None
        and current.name == "intake_question"
        and isinstance(params, IntakeQuestionParams)
        and params.plant_id == run.plant.id
        and params.fact is run.fact
    )


async def answer(run: Run, code: str, stage_at: str = "0") -> None:
    """One tap on a question's button; a late tap on an earlier question or screen changes nothing."""
    try:
        await _answer(run, code, stage_at)
    except Conflict as exc:
        if run.occ is None or exc.reason != "occurrence_not_open":
            raise
        await _finish(
            run.nav, run.state, notice=line(run.ctx.lang, "question_done")
        )  # answered or withdrawn meanwhile


async def _answer(run: Run, code: str, stage_at: str) -> None:
    flow = run.flow
    stages = await stages_for(run.deps, run.actor, run.plant, run.fact, run.occ)
    stage_no = min(flow.stage, len(stages) - 1)
    if stage_at != str(stage_no) or not await _is_live(run):
        await run.nav.refresh(notice=COPY.t(run.ctx.lang, "line.already"))
        return
    if flow.vals.get("confirm") and code not in (CONFIRM, AGAIN):  # a stale button: only these two
        await run.nav.refresh()
        return
    if code in (CANCEL, LATER):  # leaves; in Add plant the plant is kept and the rest asked later
        if flow.add is not None:
            await end_add(run.container, run.deps, run.nav, run.state, run.plant.id, flow.add)
        else:
            await _finish(run.nav, run.state)
        return
    stage = stages[stage_no]
    vals = dict(flow.vals)
    if code in (CONFIRM, AGAIN):
        kind = vals.pop("confirm", None)
        if kind is None:
            await run.nav.refresh(notice=COPY.t(run.ctx.lang, "line.already"))
        elif code == AGAIN:
            for key in CONFIRMED_KEYS.get(kind, (kind,)):
                vals.pop(key, None)
            await _store(run, stage_no, vals, kind)
            await run.nav.refresh()
        else:
            await _step_on(run, stage_no, vals)
        return
    if code in (UNKNOWN, SKIP):
        lead = max(len(stages) - len(FACT_STAGES[run.fact]), 0)  # screens before the first answer
        if run.editing and code == SKIP:  # Edit: Not now leaves from any screen, nothing changes
            await _finish(run.nav, run.state)
        elif stage_no > lead:  # a later screen: only this one is left out, the rest is kept
            await _step_on(run, stage_no, vals)
        elif (
            run.fact is LazyFact.height
            and stage_no == 0
            and len(stages) > 1
            and not (
                code == SKIP and (run.occ is not None or run.flow.add is None)
            )  # a task's or the card's Not now puts the whole question off
        ):
            vals["0"] = code  # no stand to record, but the plant's own height can still be asked
            await _step_on(run, 0, vals)
        else:
            await _settle(run, code)
            await _next(run)
        return
    if code not in stage.codes():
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
    try:
        await _typed_answer(run, text)
    except Conflict as exc:
        if run.occ is None or exc.reason != "occurrence_not_open":
            raise
        await _finish(run.nav, run.state, notice=line(run.ctx.lang, "question_done"))


async def _typed_answer(run: Run, text: str) -> None:
    kind = run.flow.typed
    assert kind is not None
    lang = run.ctx.lang
    vals = {k: v for k, v in run.flow.vals.items() if k != "confirm"}
    value: Any
    if has_separator(text):
        await run.nav.refresh(notice=COPY.t(lang, "hint.separator"))
        return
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
        await run.nav.refresh(notice=COPY.t(lang, TYPED_HINT[kind]))
        return
    small = (kind in ("ph", "exact", "pw") and value < PLANT_HEIGHT_CONFIRM_BELOW_CM) or (
        kind == "pot" and value[0] < POT_WIDTH_CONFIRM_BELOW_CM
    )
    if small:  # unusually small: ask before keeping it
        vals["confirm"] = kind
        await _store(run, run.flow.stage, vals, kind)
        await run.nav.refresh()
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
        fact = FACT_BY_CODE.get(callback_data.fact)
        if fact is None:  # a button of an older release: the live screen again
            await nav.refresh(notice=line(ctx.lang, "stale_button"))
            return
        op = op_id("tg", query.from_user.id, message_id_of(query), callback_data.plant_id)
        run = await run_for(
            container, actor, ctx, deps, nav, state, callback_data.plant_id, fact, op
        )
        await answer(run, callback_data.code, callback_data.stage)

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
        fact = FACT_BY_CODE.get(callback_data.fact)
        if fact is None:
            await nav.refresh(notice=line(ctx.lang, "stale_button"))
            return
        plant_id = (await deps.tasks.get(occ)).plant_id
        op = op_id("tg", query.from_user.id, message_id_of(query), occ)
        run = await run_for(
            container, actor, ctx, deps, nav, state, plant_id, fact, op, occ, callback_data.rev
        )
        await answer(run, callback_data.code, callback_data.stage)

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


def intake_button(registry: Any, plant: Plant, fact: LazyFact, lang: Language) -> Button:
    """A button that opens a lazy-fact question (the edit screen uses it for spot, height, pot and medium)."""
    return screen_button(
        registry,
        COPY.t(lang, f"q.button.{fact.value}"),
        "intake_question",
        IntakeQuestionParams(plant_id=plant.id, fact=fact),
    )

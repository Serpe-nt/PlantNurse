"""Care logging: eight kinds of care and "symptom gone", each with a when (brief step 6)."""

from __future__ import annotations

from typing import Any

from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from plantnurse.bot.plants.callbacks import CareCb, TriCb, UndoCb
from plantnurse.bot.plants.common import (
    FlowStore,
    make_router,
    markers,
    op_id,
    set_marker,
    when_to_time,
)
from plantnurse.bot.plants.constants import CANCEL_LABEL
from plantnurse.bot.plants.states import CareStates
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import NEW_MARK, TASK_MARK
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
from plantnurse.domain.enums import CareKind, CheckResult, TaskKind, WateringMethod
from plantnurse.domain.ids import SymptomId
from plantnurse.domain.services import CareInput, Plant, UndoTarget

GROUP = "CareStates"
GROWTH, GONE = "growth", "gone"
KIND_LABEL: dict[str, str] = {
    "water": f"{TASK_MARK[TaskKind.water]} Water",
    "refill": f"{TASK_MARK[TaskKind.refill]} Refill",
    "water_change": f"{TASK_MARK[TaskKind.water_change]} Change the water",
    "feed": f"{TASK_MARK[TaskKind.feed]} Feed",
    "mist": f"{TASK_MARK[TaskKind.mist]} Mist",
    "rotate": f"{TASK_MARK[TaskKind.rotate]} Rotate",
    "clean_leaves": f"{TASK_MARK[TaskKind.clean_leaves]} Clean leaves",
    "repot": f"{TASK_MARK[TaskKind.repot_check]} Repot",
    "pest_check": f"{TASK_MARK[TaskKind.pest_check]} Pest check",
    GROWTH: f"{NEW_MARK} New growth",
}
WHEN_LABELS = (("now", "Now"), ("earlier", "Earlier today"), ("yesterday", "Yesterday"))
WATERING_KINDS = (CareKind.water, CareKind.refill, CareKind.water_change)


def _cb(plant: Plant, act: str, ref_id: int = 0) -> str:
    return CareCb(plant_id=plant.id, act=act, ref_id=ref_id).pack()


async def watering_kind(deps: BotDeps, plant: Plant) -> CareKind:
    """Which kind of watering entry fits the plant: the care advisor's technique says."""
    method = (await deps.care_advisor.technique_for(plant.id)).method
    if method is WateringMethod.reservoir_refill:
        return CareKind.refill
    if method is WateringMethod.water_change:
        return CareKind.water_change
    return CareKind.water


class LogCareScreen(Screen[PlantParams]):
    name = "log_care"
    code = "pl"
    params_model = PlantParams

    def __init__(self, container: Container) -> None:
        self._flows = FlowStore(container)

    async def render(self, ctx: ScreenContext, params: PlantParams) -> View:
        deps = ctx.deps
        plant = await deps.inventory.plant(params.plant_id)
        head = f"📝 <b>{esc(plant.nickname)}</b> · Log care"
        step, data = await self._flows.step(ctx.chat_id, GROUP)
        pick: dict[str, Any] = data.get("care") or {}
        if step is not None and pick.get("plant_id") == int(plant.id):
            return self._ask(plant, head, step, pick)
        done = await self._done(ctx, plant, head, markers(data, "cl").get(str(plant.id)))
        if done is not None:
            return done
        buttons = [
            Button(
                label=KIND_LABEL[(await watering_kind(deps, plant)).value],
                callback_data=_cb(plant, (await watering_kind(deps, plant)).value),
            )
        ]
        for kind in ("feed", "mist", "rotate", "clean_leaves", "repot", "pest_check", GROWTH):
            buttons.append(Button(label=KIND_LABEL[kind], callback_data=_cb(plant, kind)))
        rows = [tuple(buttons[i : i + 2]) for i in range(0, len(buttons), 2)]
        symptoms = await deps.health.open_symptoms(plant.id)
        for symptom in symptoms:
            rows.append(
                (
                    Button(
                        label=f"✔ {symptom.kind.value.replace('_', ' ').capitalize()} is gone",
                        callback_data=_cb(plant, GONE, int(symptom.id)),
                    ),
                )
            )
        advice = await deps.engine.guarded_advice(plant.id)
        lines = [head, "What did you do? Real care is always recorded."]
        if any(h.kind == "feed" for h in advice.holds):
            lines.append(
                "⏸ Feeding is on hold for this plant right now, but I will record it if you did."
            )
        return View(text="\n".join(lines), rows=tuple(rows))

    @staticmethod
    def _ask(plant: Plant, head: str, step: str, pick: dict[str, Any]) -> View:
        act = pick["act"]
        back = (Button(label=CANCEL_LABEL, callback_data=_cb(plant, "back")),)
        label = KIND_LABEL.get(act, "Symptom is gone")
        if step == "result":
            rows = (
                (
                    Button(label="Nothing found", callback_data=_cb(plant, "nothing")),
                    Button(label="Found something", callback_data=_cb(plant, "found")),
                ),
                back,
            )
            return View(text=f"{head}\n{label}: what did you find?", rows=rows)
        row = tuple(
            Button(label=text, callback_data=_cb(plant, code)) for code, text in WHEN_LABELS
        )
        return View(text=f"{head}\n{label}: when did it happen?", rows=(row, back))

    async def _done(
        self, ctx: ScreenContext, plant: Plant, head: str, marker: dict[str, Any] | None
    ) -> View | None:
        from datetime import datetime

        if not marker or ctx.now - datetime.fromisoformat(marker["at"]) >= DEFAULTS.undo_window:
            return None
        deps = ctx.deps
        lines = [head, f"✅ Logged: {esc(marker['text'])}"]
        rows: list[tuple[Button, ...]] = []
        if marker.get("kind") == "care" and marker.get("watering"):
            technique = await deps.care_advisor.technique_for(plant.id)
            lines.append(f"How: {esc(technique.text)}")
            lines += [f"• {esc(note.text)}" for note in technique.notes]
        if marker.get("target_id") is not None:
            target = UndoTarget(kind=marker["kind"], id=marker["target_id"])
            if await deps.care.can_undo(ctx.actor, target):
                rows.append(
                    (
                        Button(
                            label="↩ Undo",
                            callback_data=UndoCb(
                                kind=marker["kind"], target_id=marker["target_id"]
                            ).pack(),
                        ),
                    )
                )
        if marker.get("found"):
            rows.append(
                (
                    Button(
                        label="🩺 Triage",
                        intent=ButtonIntent.main,
                        callback_data=TriCb(act="start", plant_id=plant.id).pack(),
                    ),
                )
            )
        rows.append((Button(label="📝 Log something else", callback_data=_cb(plant, "back")),))
        return View(text="\n".join(lines), rows=tuple(rows))


def build_router() -> Any:
    router = make_router("plants_carelog")

    @router.callback_query(CareCb.filter())
    async def on_care(
        query: CallbackQuery,
        callback_data: CareCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        act = callback_data.act
        plant = await deps.inventory.plant(callback_data.plant_id)
        data = await state.get_data()
        raw = await state.get_state() or ""
        step = raw.split(":", 1)[1] if raw.startswith(f"{GROUP}:") else None
        pick: dict[str, Any] = data.get("care") or {}
        if act == "back":
            await set_marker(state, "cl", str(plant.id), None)
            await state.set_state(None)
            await state.update_data(care=None)
            await nav.refresh()
            return
        if act in KIND_LABEL or act == GONE:
            first = CareStates.result if act == "pest_check" else CareStates.when
            await state.set_state(first)
            await state.update_data(
                care={
                    "plant_id": int(plant.id),
                    "act": act,
                    "ref_id": callback_data.ref_id,
                    "nonce": query.id,  # a new choice is a new entry; a replayed tap is the same one
                    "result": None,
                }
            )
            await set_marker(state, "cl", str(plant.id), None)
            await nav.refresh()
            return
        if (
            act in ("found", "nothing")
            and step == "result"
            and pick.get("plant_id") == int(plant.id)
        ):
            pick["result"] = act
            await state.update_data(care=pick)
            await state.set_state(CareStates.when)
            await nav.refresh()
            return
        if act in dict(WHEN_LABELS) and step == "when" and pick.get("plant_id") == int(plant.id):
            await _log(query, callback_data, pick, actor, ctx, deps, nav, state, plant)
            return
        await nav.refresh()  # a button from an older screen

    return router


async def _log(
    query: CallbackQuery,
    callback_data: CareCb,
    pick: dict[str, Any],
    actor: Actor,
    ctx: ScreenContext,
    deps: BotDeps,
    nav: Navigator,
    state: FSMContext,
    plant: Plant,
) -> None:
    zone = await deps.household.time_zone()
    happened = when_to_time(callback_data.act, ctx.now, zone)
    when_word = dict(WHEN_LABELS)[callback_data.act].lower()
    act: str = pick["act"]
    operation = op_id("tg", query.from_user.id, plant.id, act, pick["nonce"])
    marker: dict[str, Any] = {"at": ctx.now.isoformat(), "kind": "care", "target_id": None}
    if act == GROWTH:
        entry = await deps.health.record_growth(
            actor, plant.id, happened_at=happened, operation_id=operation
        )
        marker.update(kind="growth", target_id=int(entry.id), text=f"new growth, {when_word}")
    elif act == GONE:
        await deps.health.close_symptom(actor, SymptomId(pick["ref_id"]), closed_at=happened)
        marker.update(kind="symptom", text=f"symptom gone, {when_word}")
    else:
        kind = CareKind(act)
        check = (
            CheckResult.found_something
            if pick.get("result") == "found"
            else (CheckResult.nothing_found if pick.get("result") == "nothing" else None)
        )
        logged = await deps.care.log_care(
            actor,
            plant.id,
            CareInput(kind=kind, happened_at=happened, check_result=check),
            operation_id=operation,
        )
        marker.update(
            target_id=int(logged.entry.id),
            text=f"{KIND_LABEL[act].split(' ', 1)[1].lower()}, {when_word}",
            watering=kind in WATERING_KINDS,
            found=check is CheckResult.found_something,
        )
    await state.set_state(None)
    await state.update_data(care=None)
    await set_marker(state, "cl", str(plant.id), marker)
    await nav.refresh()

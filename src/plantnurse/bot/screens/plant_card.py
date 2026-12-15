"""Plant card: photo, facts, light, the guarded next action, suggestions and the card actions."""

from __future__ import annotations

import logging
from functools import partial

from plantnurse.bot.registry import registry_of
from plantnurse.bot.screens import grid, soft_call, soft_visible
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.chores import changed_chores, chores_line
from plantnurse.bot.ui.links import plant_app_url
from plantnurse.bot.ui.nav import Redirect
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import (
    ACTION_WORD,
    ARCHIVED_MARK,
    ESTIMATE_WORD,
    LIGHT_MARK,
    LIGHT_WORD,
    SCORCH_MARK,
    STATUS_MARK,
    STATUS_WORD,
    SUGGESTION_MARK,
    TASK_MARK,
    TASK_WORD,
    fmt_date,
    labelled_estimate,
)
from plantnurse.container import Container
from plantnurse.domain.bot_framework import (
    BotDeps,
    Button,
    IntakeQuestionParams,
    PhotoRef,
    PlantParams,
    Screen,
    ScreenContext,
    View,
)
from plantnurse.domain.care_advisor import RoomPattern
from plantnurse.domain.enums import (
    ActorKind,
    ChoreCadence,
    PhotoSize,
    PotMaterial,
    PotSize,
    SpotDistance,
    SpotSide,
    TaskKind,
)
from plantnurse.domain.errors import NotAvailable, NotFound
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import Plant

logger = logging.getLogger(__name__)

SPOT_WORDS = {
    SpotDistance.sill: "on the sill",
    SpotDistance.under_1m: "under 1 m from the window",
    SpotDistance.between_1_2m: "1 to 2 m from the window",
    SpotDistance.between_2_3m: "2 to 3 m from the window",
    SpotDistance.over_3m: "over 3 m from the window",
}
SIDE_WORDS = {SpotSide.left: "left", SpotSide.centre: "centre", SpotSide.right: "right"}
FACT_LINES = 3  # facts shown under the next action
ESTIMATE_LINES = 2  # estimates shown under it


def _words(code: str) -> str:
    return code.replace("_", " ")


async def mark_card_opened(container: Container, deps: BotDeps, plant_id: PlantId) -> bool:
    """Write the card's first-open key; True when this call wrote it (a flow that just asked the facts writes it)."""
    async with container.db.transaction() as session:
        return await deps.state.set_if_absent(
            session, f"card_opened:{int(plant_id)}", {"opened_at": deps.clock.now().isoformat()}
        )


class PlantCardScreen(Screen[PlantParams]):
    name = "plant_card"
    code = "cc"
    params_model = PlantParams

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: PlantParams) -> View:
        reg = registry_of(self._c)
        deps = ctx.deps
        plant = await deps.inventory.plant(params.plant_id)
        await self._first_open(ctx, plant)
        lines = [self._header(plant), await self._species(ctx, plant)]
        lines.append(await self._place(ctx, plant))
        lines.extend(self._sizes(plant))
        lines.append(f"{STATUS_MARK[plant.status]} Status: {STATUS_WORD[plant.status]}")
        lines.append(await self._light(ctx, plant))
        lines.extend(await self._advice(ctx, plant))
        lines.extend(await self._shared_cause(ctx, plant))
        changed: dict[TaskKind, ChoreCadence] = await soft_call(
            "plant_card", "chores", partial(changed_chores, deps.engine, plant.id), {}
        )
        line = chores_line(changed)
        lines.extend([line] if line is not None else [])
        lines.extend(await self._suggestions(ctx, plant))
        for entry in reg.entries("card_lines"):
            lines.extend(
                await soft_call("card_lines", entry.key, partial(entry.lines, ctx, plant), ())
            )
        buttons: list[Button] = []
        for action in reg.entries("card_actions"):
            if action.visible is not None and not soft_visible(
                "card_actions", action.key, partial(action.visible, ctx, plant)
            ):
                continue
            target = reg.screen(action.screen) if action.screen is not None else None
            if action.screen is not None and target is not None:
                buttons.append(  # the target's own params model, so a paged screen starts on page 0
                    screen_button(
                        reg,
                        action.label,
                        action.screen,
                        target.params_model.model_validate({"plant_id": int(plant.id)}),
                        intent=action.intent,
                    )
                )
            elif action.callback is not None:
                buttons.append(
                    Button(
                        label=action.label,
                        intent=action.intent,
                        callback_data=action.callback(plant),
                    )
                )
        if (  # a helper has no Edit: the changed chores are reachable from the card (care-rules 7.11)
            changed
            and ctx.actor.kind is ActorKind.helper
            and plant.archived_at is None
            and reg.screen("edit_chores") is not None
        ):
            buttons.append(
                screen_button(reg, "🔧 Chores", "edit_chores", PlantParams(plant_id=plant.id))
            )
        rows = list(grid(buttons))
        url = plant_app_url(deps.settings, plant.id)
        if url is not None:
            rows.append((Button(label="📱 Open in app", web_app=url),))
        photo = await self._image(ctx, plant)
        return View(text="\n".join(line for line in lines if line), photo=photo, rows=tuple(rows))

    async def _first_open(self, ctx: ScreenContext, plant: Plant) -> None:
        """The first open of a card writes its key and, when asked, shows the next missing fact."""
        if plant.archived_at is not None or not await ctx.deps.inventory.can_edit_facts(
            ctx.actor, plant.id
        ):
            return  # a question only someone who can answer it may be shown; the card stays unmarked
        first = await mark_card_opened(self._c, ctx.deps, plant.id)
        reg = registry_of(self._c)
        if first and reg.screen("intake_question") is not None:
            fact = await ctx.deps.inventory.next_missing_fact(plant.id)
            if fact is not None:
                raise Redirect(
                    "intake_question", IntakeQuestionParams(plant_id=plant.id, fact=fact)
                )

    @staticmethod
    def _header(plant: Plant) -> str:
        mark = ARCHIVED_MARK if plant.archived_at is not None else STATUS_MARK[plant.status]
        return f"{mark} <b>{esc(plant.nickname)}</b>" + (" · archived" if plant.archived_at else "")

    @staticmethod
    async def _species(ctx: ScreenContext, plant: Plant) -> str:
        if plant.species_key is None and not plant.species_name:
            return "🌿 Species not identified"
        name = esc(plant.species_name or plant.species_key)
        if plant.species_confirmed:
            return f"🌿 {name} (confirmed)"
        sure = (
            f", {round(plant.species_confidence * 100)}% sure"
            if plant.species_confidence is not None
            else ""
        )
        return f"🌿 {name} ({ESTIMATE_WORD}{sure})"

    @staticmethod
    async def _place(ctx: ScreenContext, plant: Plant) -> str:
        placement = plant.placement
        if placement is None:
            return "📍 No room set"
        room = await soft_call(
            "plant_card", "room", partial(ctx.deps.inventory.room, placement.room_id), None
        )
        where = esc(room.name) if room is not None else "Room not found"
        spot: list[str] = []
        if placement.spot_distance is not None:
            spot.append(SPOT_WORDS[placement.spot_distance])
        if placement.spot_side is not None:
            spot.append(f"{SIDE_WORDS[placement.spot_side]} side")
        return f"📍 {where}" + (f" · {', '.join(spot)}" if spot else "")

    @staticmethod
    def _sizes(plant: Plant) -> list[str]:
        """Pot and plant size as told: typed centimetres when there are any, else the size word."""
        if plant.pot_diameter_cm is None:
            size = None if plant.pot_size is PotSize.unknown else _words(plant.pot_size.value)
        elif plant.pot_height_cm is None:
            size = f"{plant.pot_diameter_cm:g} cm wide"
        else:
            size = f"{plant.pot_diameter_cm:g} \u00d7 {plant.pot_height_cm:g} cm"
        material = (
            None if plant.pot_material is PotMaterial.unknown else _words(plant.pot_material.value)
        )
        pot = ", ".join(esc(p) for p in (size, material) if p)
        lines = [f"Pot: {pot}"] if pot else []
        if plant.plant_height_cm is not None:
            lines.append(f"Plant: about {plant.plant_height_cm:g} cm tall")
        return lines

    @staticmethod
    async def _light(ctx: ScreenContext, plant: Plant) -> str:
        if plant.species_key is None:
            return "Light: needs the species"
        profile = await soft_call(
            "plant_card", "species", partial(ctx.deps.species.get, plant.species_key), None
        )
        if profile is None:
            return "Light: needs the species"
        try:
            verdict = await ctx.deps.light.light_verdict(
                plant.id, profile.light_class, profile.sun_tolerance
            )
        except (NotAvailable, NotFound):
            return "Light: not available yet"
        line = f"Light: {LIGHT_MARK[verdict.band]} {LIGHT_WORD[verdict.band]} ({ESTIMATE_WORD})"
        return f"{line}\n{SCORCH_MARK} Scorch risk" if verdict.scorch_risk else line

    @staticmethod
    async def _advice(ctx: ScreenContext, plant: Plant) -> list[str]:
        if plant.archived_at is not None:
            return []
        advice = await soft_call(
            "plant_card", "advice", partial(ctx.deps.engine.guarded_advice, plant.id), None
        )
        if advice is None:
            return []
        head = f"{TASK_MARK[TaskKind.water]} <b>Next:</b> {ACTION_WORD[advice.action]}"
        if advice.next_on is not None:
            head += f" · {fmt_date(advice.next_on)} ({ESTIMATE_WORD})"
        lines = ["", head]
        lines += [f"• {esc(e.summary)}" for e in advice.evidence[:FACT_LINES]]
        lines += [
            f"• {esc(labelled_estimate(e.summary))}" for e in advice.estimates[:ESTIMATE_LINES]
        ]
        lines += [f"⏸ {esc(h.reason)}" for h in advice.holds]
        lines += [f"⚠️ {esc(s)}" for s in dict.fromkeys(a.summary for a in advice.alerts)]
        if advice.technique:
            lines.append(f"How: {esc(advice.technique)}")
        technique = await soft_call(
            "plant_card", "technique", partial(ctx.deps.care_advisor.technique_for, plant.id), None
        )
        if technique is not None and technique.amount_note is not None:
            lines.append(esc(technique.amount_note))
        return lines

    @staticmethod
    async def _shared_cause(ctx: ScreenContext, plant: Plant) -> list[str]:
        """One line when the plant is among several in its room with signs at once."""
        if plant.placement is None or plant.archived_at is not None:
            return []
        patterns: tuple[RoomPattern, ...] = await soft_call(
            "plant_card",
            "room_patterns",
            partial(ctx.deps.care_advisor.room_patterns, plant.placement.room_id),
            (),
        )
        return [f"🏠 {esc(p.text)}" for p in patterns if plant.id in p.plant_ids]

    @staticmethod
    async def _suggestions(ctx: ScreenContext, plant: Plant) -> list[str]:
        if plant.archived_at is not None:
            return []
        decision = await soft_call(
            "plant_card", "decision", partial(ctx.deps.decisions.current, plant.id, ctx.today), None
        )
        if decision is None:
            return []
        lines: list[str] = []
        if decision.question:
            lines.append(f"{SUGGESTION_MARK} Suggestion: {esc(decision.question)}")
        if decision.status_suggestion is not None:
            lines.append(
                f"{SUGGESTION_MARK} Suggestion: status {STATUS_WORD[decision.status_suggestion]}"
                " (a person confirms)"
            )
        for task in decision.extra_tasks:
            lines.append(
                f"{SUGGESTION_MARK} Suggestion: {TASK_WORD[task.kind].lower()}"
                f" in {task.due_in_days} days. {esc(task.note)}"
            )
        return lines

    async def _image(self, ctx: ScreenContext, plant: Plant) -> PhotoRef | None:
        reg = registry_of(self._c)
        provider = reg.single("card_image")
        if provider is not None:
            ref: PhotoRef | None = await soft_call(
                "card_image", "provider", partial(provider, ctx, plant), None
            )
            if ref is not None:
                return ref
        return await soft_call("plant_card", "photo", partial(self._latest_photo, ctx, plant), None)

    @staticmethod
    async def _latest_photo(ctx: ScreenContext, plant: Plant) -> PhotoRef | None:
        attachments = await ctx.deps.photos.attachments(plant.id, limit=1)
        if not attachments:
            return None
        stored = await ctx.deps.photos.stored(attachments[0].id, PhotoSize.px1568)
        return PhotoRef(data=stored.data, filename="plant.jpg")

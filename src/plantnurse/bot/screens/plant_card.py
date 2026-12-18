"""Plant card: photo, facts, light, the guarded next action, suggestions and the card actions."""

from __future__ import annotations

import logging
from datetime import timedelta
from functools import partial

from plantnurse.bot.registry import registry_of
from plantnurse.bot.screens import grid, soft_call, soft_visible
from plantnurse.bot.screens.copy import COPY
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.chores import changed_chores, chores_line
from plantnurse.bot.ui.copy import COPY as UI
from plantnurse.bot.ui.copy import (
    action_word,
    estimate_word,
    light_word,
    task_in_sentence,
)
from plantnurse.bot.ui.estimates import reading_decides
from plantnurse.bot.ui.labels import slot_label
from plantnurse.bot.ui.links import plant_app_url
from plantnurse.bot.ui.nav import Redirect
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import (
    ACTION_MARK,
    ARCHIVED_MARK,
    LIGHT_MARK,
    SCORCH_MARK,
    STATUS_MARK,
    SUGGESTION_MARK,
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
    CHORE_KINDS,
    ActorKind,
    ChoreCadence,
    Language,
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
from plantnurse.i18n import fmt_date, fmt_number

logger = logging.getLogger(__name__)

SPOT_WORDS = {d: COPY.t(Language.en, f"spot.{d.value}") for d in SpotDistance}  # English
SIDE_WORDS = {s: COPY.t(Language.en, f"side.{s.value}") for s in SpotSide}  # English, with " side"
FACT_LINES = 3  # facts shown under the next action
ESTIMATE_LINES = 2  # estimates shown under it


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
        lang = ctx.lang
        lines = [self._header(plant, lang), await self._species(ctx, plant)]
        lines.append(await self._place(ctx, plant))
        lines.extend(self._sizes(plant, lang))
        lines.append(
            COPY.t(
                lang,
                "card.status",
                mark=STATUS_MARK[plant.status],
                word=COPY.t(lang, f"card.state.{plant.status.value}"),
            )
        )
        lines.append(await self._light(ctx, plant))
        lines.extend(await self._advice(ctx, plant))
        lines.extend(await self._shared_cause(ctx, plant))
        changed: dict[TaskKind, ChoreCadence] = await soft_call(
            "plant_card", "chores", partial(changed_chores, deps.engine, plant.id), {}
        )
        line = chores_line(changed, lang)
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
                        slot_label(lang, "card_actions", action.key, action.label),
                        action.screen,
                        target.params_model.model_validate({"plant_id": int(plant.id)}),
                        intent=action.intent,
                    )
                )
            elif action.callback is not None:
                buttons.append(
                    Button(
                        label=slot_label(lang, "card_actions", action.key, action.label),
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
                screen_button(
                    reg,
                    COPY.t(lang, "card.chores_button"),
                    "edit_chores",
                    PlantParams(plant_id=plant.id),
                )
            )
        rows = list(grid(buttons))
        url = plant_app_url(deps.settings, plant.id)
        if url is not None:
            rows.append((Button(label=UI.t(lang, "nav.open_in_app"), web_app=url),))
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
    def _header(plant: Plant, lang: Language) -> str:
        mark = ARCHIVED_MARK if plant.archived_at is not None else STATUS_MARK[plant.status]
        return f"{mark} <b>{esc(plant.nickname)}</b>" + (
            COPY.t(lang, "card.archived") if plant.archived_at else ""
        )

    @staticmethod
    async def _species(ctx: ScreenContext, plant: Plant) -> str:
        lang = ctx.lang
        if plant.species_key is None and not plant.species_name:
            return COPY.t(lang, "card.species_none")
        name = esc(plant.species_name or plant.species_key)
        if plant.species_confirmed:
            return COPY.t(lang, "card.species_confirmed", name=name)
        sure = (
            COPY.t(lang, "card.sure", pct=round(plant.species_confidence * 100))
            if plant.species_confidence is not None
            else ""
        )
        return COPY.t(
            lang, "card.species_estimate", name=name, estimate=estimate_word(lang), sure=sure
        )

    @staticmethod
    async def _place(ctx: ScreenContext, plant: Plant) -> str:
        lang = ctx.lang
        placement = plant.placement
        if placement is None:
            return COPY.t(lang, "card.no_room")
        room = await soft_call(
            "plant_card", "room", partial(ctx.deps.inventory.room, placement.room_id), None
        )
        where = esc(room.name) if room is not None else COPY.t(lang, "card.room_gone")
        spot: list[str] = []
        if placement.spot_distance is not None:
            spot.append(COPY.t(lang, f"spot.{placement.spot_distance.value}"))
        if placement.spot_side is not None:
            spot.append(COPY.t(lang, f"side.{placement.spot_side.value}"))
        if not spot:
            return COPY.t(lang, "card.place", where=where)
        return COPY.t(
            lang,
            "card.place_spot",
            where=where,
            spot=COPY.t(lang, "card.spot_joiner").join(spot),
        )

    @staticmethod
    def _sizes(plant: Plant, lang: Language) -> list[str]:
        """Pot and plant size as told: typed centimetres when there are any, else the size word."""
        if plant.pot_diameter_cm is None:
            size = (
                None
                if plant.pot_size is PotSize.unknown
                else COPY.t(lang, f"pot_size.{plant.pot_size.value}")
            )
        elif plant.pot_height_cm is None:
            size = COPY.t(lang, "card.pot_wide", d=fmt_number(lang, plant.pot_diameter_cm, None))
        else:
            size = COPY.t(
                lang,
                "card.pot_dims",
                d=fmt_number(lang, plant.pot_diameter_cm, None),
                h=fmt_number(lang, plant.pot_height_cm, None),
            )
        material = (
            None
            if plant.pot_material is PotMaterial.unknown
            else COPY.t(lang, f"pot_material.{plant.pot_material.value}")
        )
        pot = COPY.t(lang, "card.pot_joiner").join(esc(p) for p in (size, material) if p)
        lines = [COPY.t(lang, "card.pot", pot=pot)] if pot else []
        if plant.plant_height_cm is not None:
            lines.append(
                COPY.t(lang, "card.plant_height", h=fmt_number(lang, plant.plant_height_cm, None))
            )
        return lines

    @staticmethod
    async def _light(ctx: ScreenContext, plant: Plant) -> str:
        lang = ctx.lang
        if plant.species_key is None:
            return COPY.t(lang, "card.light_needs_species")
        profile = await soft_call(
            "plant_card", "species", partial(ctx.deps.species.get, plant.species_key), None
        )
        if profile is None:
            return COPY.t(lang, "card.light_needs_species")
        try:
            verdict = await ctx.deps.light.light_verdict(
                plant.id, profile.light_class, profile.sun_tolerance
            )
        except (NotAvailable, NotFound):
            return COPY.t(lang, "card.light_unavailable")
        line = COPY.t(
            lang,
            "card.light",
            mark=LIGHT_MARK[verdict.band],
            word=light_word(lang, verdict.band),
            estimate=estimate_word(lang),
        )
        scorch = COPY.t(lang, "card.scorch", mark=SCORCH_MARK)
        return f"{line}\n{scorch}" if verdict.scorch_risk else line

    @staticmethod
    async def _advice(ctx: ScreenContext, plant: Plant) -> list[str]:
        if plant.archived_at is not None:
            return []
        lang = ctx.lang
        advice = await soft_call(
            "plant_card",
            "advice",
            partial(ctx.deps.engine.guarded_advice, plant.id, lang=lang),
            None,
        )
        if advice is None:
            return []
        head = COPY.t(
            lang,
            "card.next",
            mark=ACTION_MARK[advice.action],
            action=action_word(lang, advice.action, plant.medium),
        )
        decided = reading_decides(advice)  # a ready reading replaces the day and estimate before it
        if advice.next_on is not None and not decided:
            next_on, fixed = advice.next_on, False
            # an open watering or check task fixes the date; the Plants list and Today read the same one
            up = await soft_call(
                "plant_card", "upcoming", partial(ctx.deps.engine.upcoming, ctx.today), None
            )
            mine = next((u for u in up.plants if u.plant_id == plant.id), None) if up else None
            if (
                mine is not None
                and mine.occurrence_id is not None
                and mine.next_on is not None
                and mine.next_kind not in CHORE_KINDS
            ):
                next_on, fixed = mine.next_on, True
            date_text = fmt_date(lang, next_on)
            head += (
                COPY.t(lang, "card.next_fixed", date=date_text)
                if fixed
                else COPY.t(lang, "card.next_date", date=date_text, estimate=estimate_word(lang))
            )
        lines = ["", head]
        lines += [f"• {esc(e.summary)}" for e in advice.evidence[:FACT_LINES]]
        # the engine words an estimate as one ("(estimate)" in the reader's language)
        if not decided:
            lines += [f"• {esc(e.summary)}" for e in advice.estimates[:ESTIMATE_LINES]]
        lines += [f"⏸ {esc(h.reason)}" for h in advice.holds]
        lines += [f"⚠️ {esc(s)}" for s in dict.fromkeys(a.summary for a in advice.alerts)]
        if advice.technique:
            lines.append(COPY.t(lang, "card.how", technique=esc(advice.technique)))
        technique = await soft_call(
            "plant_card",
            "technique",
            partial(ctx.deps.care_advisor.technique_for, plant.id, lang=lang),
            None,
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
            partial(ctx.deps.care_advisor.room_patterns, plant.placement.room_id, lang=ctx.lang),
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
        lang = ctx.lang
        lines: list[str] = []
        if decision.question:
            (question,) = await ctx.deps.translations.show(lang, [decision.question])
            lines.append(COPY.t(lang, "card.suggestion", mark=SUGGESTION_MARK, text=esc(question)))
        if decision.status_suggestion is not None:
            lines.append(
                COPY.t(
                    lang,
                    "card.suggestion_status",
                    mark=SUGGESTION_MARK,
                    word=COPY.t(lang, f"card.state.{decision.status_suggestion.value}"),
                )
            )
        notes = await ctx.deps.translations.show(lang, [t.note for t in decision.extra_tasks])
        for task, note in zip(decision.extra_tasks, notes, strict=True):
            # due_in_days counts from the day the decision was made; a carried decision is older
            left = max((decision.local_date + timedelta(days=task.due_in_days) - ctx.today).days, 0)
            lines.append(
                COPY.t(
                    lang,
                    "card.suggestion_task" if left else "card.suggestion_task_today",
                    mark=SUGGESTION_MARK,
                    task=task_in_sentence(lang, task.kind, plant.medium),
                    days=COPY.n(lang, "days.count", left),
                    note=esc(note),
                )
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

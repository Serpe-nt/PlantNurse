"""Proposed fact updates under a plant answer: Confirm applies them as the member, Dismiss never returns.

Which write a suggestion needs, and who may make it, follows ai-routes.md (Chat rule 17); the services
decide in the end.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from plantnurse.bot.chat.callbacks import SugCb
from plantnurse.bot.chat.constants import ADMIN_ONLY_LINE, CONFIRM_LABEL, DISMISS_LABEL
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import fmt_date
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import (
    CareEntryPayload,
    PlantFactPayload,
    StatusPayload,
    Suggestion,
    SymptomPayload,
)
from plantnurse.domain.bot_framework import BotDeps, Button, ButtonIntent, View
from plantnurse.domain.enums import CareKind, HeightPreset, StatusSource
from plantnurse.domain.services import CareInput, PlantFactsUpdate

logger = logging.getLogger(__name__)

CARE_VERB = {
    CareKind.water: "watered",
    CareKind.feed: "fed",
    CareKind.mist: "misted",
    CareKind.rotate: "rotated",
    CareKind.clean_leaves: "cleaned the leaves",
    CareKind.repot: "repotted",
    CareKind.pest_check: "checked for pests",
    CareKind.pest_treatment: "treated for pests",
    CareKind.refill: "refilled the reservoir",
    CareKind.water_change: "changed the water",
    CareKind.flush: "flushed the soil",
    CareKind.humidity_care: "gave humidity care",
    CareKind.isolate: "isolated it",
    CareKind.set_traps: "set traps",
}


def _words(value: object) -> str:
    return str(getattr(value, "value", value)).replace("_", " ")


def _fact_phrase(payload: PlantFactPayload) -> str:
    """What a plant-fact suggestion says, in words (exactly one field is set)."""
    if payload.drainage is not None:
        return {
            "yes": "pot has a drainage hole",
            "no": "pot has no drainage hole",
        }.get(payload.drainage.value, "drainage is not known")
    if payload.saucer is not None:
        return "pot has a saucer" if payload.saucer else "pot has no saucer"
    if payload.near_radiator is not None:
        return "it is near a radiator" if payload.near_radiator else "it is not near a radiator"
    if payload.rain_exposed is not None:
        return "it gets rained on" if payload.rain_exposed else "it does not get rained on"
    if payload.pot_size is not None:
        return f"pot size is {_words(payload.pot_size)}"
    if payload.pot_diameter_cm is not None:
        return f"pot is {payload.pot_diameter_cm:g} cm wide"
    if payload.pot_material is not None:
        return f"pot is {_words(payload.pot_material)}"
    if payload.medium is not None:
        return f"it grows in {_words(payload.medium)}"
    if payload.canopy_width_m is not None:
        return f"canopy is {payload.canopy_width_m:g} m wide"
    return "a fact changed"


def phrase(s: Suggestion) -> str:
    """The suggestion as a short plain phrase (not yet escaped)."""
    p = s.payload
    if isinstance(p, PlantFactPayload):
        return _fact_phrase(p)
    if isinstance(p, CareEntryPayload):
        when = f" on {fmt_date(p.happened_on)}" if p.happened_on is not None else ""
        return f"you {CARE_VERB[p.care_kind]}{when}"
    if isinstance(p, SymptomPayload):
        return f"note {_words(p.symptom)} on this plant"
    return f"status is {_words(p.status)}"


def _note(s: Suggestion) -> str | None:
    p = s.payload
    if isinstance(p, CareEntryPayload | SymptomPayload) and p.note:
        return p.note
    if isinstance(p, StatusPayload) and p.reason:
        return p.reason
    return None


async def can_confirm(deps: BotDeps, actor: Actor, s: Suggestion) -> bool:
    """Confirm is offered only when the member may make that write (Chat rule 17)."""
    p = s.payload
    if isinstance(p, PlantFactPayload):
        return actor.is_admin or await deps.inventory.can_edit_facts(actor, s.plant_id)
    if isinstance(p, StatusPayload):
        return actor.is_admin
    if isinstance(p, CareEntryPayload):
        return p.happened_on is not None
    return True


async def suggestion_view(deps: BotDeps, actor: Actor, s: Suggestion) -> View:
    lines = [f"Update: {esc(phrase(s))}?"]
    if (note := _note(s)) is not None:
        lines.append(f"<i>{esc(note)}</i>")
    buttons: list[Button] = []
    if await can_confirm(deps, actor, s):
        confirm = SugCb(act="c", suggestion_id=int(s.suggestion_id)).pack()
        buttons.append(Button(label=CONFIRM_LABEL, intent=ButtonIntent.done, callback_data=confirm))
    elif isinstance(s.payload, PlantFactPayload | StatusPayload):
        lines.append(ADMIN_ONLY_LINE)
    buttons.append(
        Button(
            label=DISMISS_LABEL,
            callback_data=SugCb(act="d", suggestion_id=int(s.suggestion_id)).pack(),
        )
    )
    return View(text="\n".join(lines), rows=(tuple(buttons),))


async def send_suggestions(
    deps: BotDeps,
    out: TelegramOut,
    chat_id: int,
    actor: Actor,
    suggestions: Sequence[Suggestion],
) -> None:
    """One message per proposed update (never mapped to a plant)."""
    for s in suggestions:
        await out.send(chat_id, await suggestion_view(deps, actor, s))


def noon(day: date, zone: str, now: datetime) -> datetime:
    """12:00 household-local on that day, or now when that instant is still ahead (Chat rule 17)."""
    at = datetime.combine(day, time(12, 0), tzinfo=ZoneInfo(zone))
    return min(at, now)


async def apply_suggestion(deps: BotDeps, actor: Actor, s: Suggestion) -> None:
    """Write the suggestion through the protocol that owns the fact, as the member."""
    p = s.payload
    plant_id = s.plant_id
    if isinstance(p, PlantFactPayload):
        if p.canopy_width_m is not None:
            plant = await deps.inventory.plant(plant_id)
            placement = plant.placement
            preset = placement.height_preset if placement is not None else HeightPreset.floor
            exact = (
                placement.canopy_height_m
                if placement is not None and preset is HeightPreset.exact
                else None
            )
            await deps.inventory.set_height(
                actor, plant_id, preset, exact, canopy_width_m=p.canopy_width_m
            )
            return
        field = next(name for name in type(p).model_fields if getattr(p, name) is not None)
        update = PlantFactsUpdate(**{field: getattr(p, field)})
        await deps.inventory.update_facts(actor, plant_id, update)
    elif isinstance(p, CareEntryPayload):
        assert p.happened_on is not None  # Confirm is not offered without a day
        zone = await deps.household.time_zone()
        care = CareInput(
            kind=p.care_kind,
            happened_at=noon(p.happened_on, zone, deps.clock.now()),
            approximate=True,
        )
        await deps.care.log_care(actor, plant_id, care, operation_id=f"tg:sug:{s.suggestion_id}")
        if p.note:
            await deps.notes.add(actor, plant_id, p.note, source="chat")
    elif isinstance(p, SymptomPayload):
        await deps.health.record_symptom(actor, plant_id, p.symptom, note=p.note)
    else:
        await deps.health.set_status(
            actor, plant_id, p.status, reason=p.reason, source=StatusSource.admin
        )

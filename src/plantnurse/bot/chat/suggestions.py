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
from plantnurse.bot.chat.constants import NOTE_LIMIT
from plantnurse.bot.chat.copy import COPY
from plantnurse.bot.ui.copy import status_word
from plantnurse.bot.ui.out import SendState, TelegramOut
from plantnurse.bot.ui.text import esc
from plantnurse.domain import limits
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import (
    CareEntryPayload,
    PlantFactPayload,
    StatusPayload,
    Suggestion,
    SymptomPayload,
)
from plantnurse.domain.bot_framework import BotDeps, Button, ButtonIntent, View
from plantnurse.domain.enums import (
    GrowingMedium,
    HeightPreset,
    Language,
    PotMaterial,
    StatusSource,
)
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.services import CareInput, PlantFactsUpdate
from plantnurse.i18n import fmt_date, fmt_number

logger = logging.getLogger(__name__)


def cut_note(text: str, limit: int = NOTE_LIMIT) -> str:
    """The text within the note limit, cut at a word with an ellipsis."""
    if len(text) <= limit:
        return text
    head = text[: limit - 1]
    words = head.rsplit(None, 1)  # one piece or none: a single long word, or only blanks
    return (words[0] if len(words) == 2 else head.rstrip()) + "…"


def _word(lang: Language, group: str, value: object) -> str:
    """A catalog word for an enum value (a pot size, a material, a medium, a symptom)."""
    return COPY.t(lang, f"{group}.{getattr(value, 'value', value)}")


def _fact_phrase(payload: PlantFactPayload, lang: Language) -> str:
    """What a plant-fact suggestion says, in words (exactly one field is set)."""
    if payload.drainage is not None:
        known = payload.drainage.value in ("yes", "no")
        return COPY.t(lang, f"fact.drainage_{payload.drainage.value if known else 'unknown'}")
    if payload.saucer is not None:
        return COPY.t(lang, "fact.saucer_yes" if payload.saucer else "fact.saucer_no")
    if payload.near_radiator is not None:
        return COPY.t(lang, "fact.radiator_yes" if payload.near_radiator else "fact.radiator_no")
    if payload.rain_exposed is not None:
        return COPY.t(lang, "fact.rain_yes" if payload.rain_exposed else "fact.rain_no")
    if payload.pot_size is not None:
        return COPY.t(lang, "fact.pot_size", words=_word(lang, "potsize", payload.pot_size))
    if payload.pot_diameter_cm is not None:
        value = fmt_number(lang, payload.pot_diameter_cm, None)
        return COPY.t(lang, "fact.pot_diameter", value=value)
    if payload.pot_material is PotMaterial.unknown:
        return COPY.t(lang, "fact.pot_material_unknown")
    if payload.pot_material is not None:
        return COPY.t(
            lang, "fact.pot_material", words=_word(lang, "material", payload.pot_material)
        )
    if payload.medium is GrowingMedium.unknown:
        return COPY.t(lang, "fact.medium_unknown")
    if payload.medium is not None:
        return COPY.t(lang, "fact.medium", words=_word(lang, "medium", payload.medium))
    if payload.canopy_width_m is not None:
        value = fmt_number(lang, payload.canopy_width_m, None)
        return COPY.t(lang, "fact.canopy", value=value)
    return COPY.t(lang, "fact.changed")


def phrase(s: Suggestion, lang: Language = Language.en) -> str:
    """The suggestion as a short plain phrase (not yet escaped)."""
    p = s.payload
    if isinstance(p, PlantFactPayload):
        return _fact_phrase(p, lang)
    if isinstance(p, CareEntryPayload):
        when = (
            COPY.t(lang, "sug.on", date=fmt_date(lang, p.happened_on))
            if p.happened_on is not None
            else ""
        )
        return COPY.t(lang, "sug.care", verb=COPY.t(lang, f"verb.{p.care_kind.value}"), when=when)
    if isinstance(p, SymptomPayload):
        return COPY.t(lang, "sug.symptom", symptom=_word(lang, "symptom", p.symptom))
    return COPY.t(lang, "sug.status", status=status_word(lang, p.status))


def _note(s: Suggestion) -> str | None:
    p = s.payload
    if isinstance(p, SymptomPayload) and p.note:
        return cut_note(p.note, limits.SYMPTOM_NOTE)  # the card shows what Confirm would store
    if isinstance(p, CareEntryPayload) and p.note:
        return cut_note(p.note)
    if isinstance(p, StatusPayload) and p.reason:
        return cut_note(p.reason)  # a long reason must not push the card over the message limit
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


async def suggestion_view(deps: BotDeps, actor: Actor, s: Suggestion, lang: Language) -> View:
    lines = [COPY.t(lang, "sug.update", phrase=esc(phrase(s, lang)))]
    if (note := _note(s)) is not None:
        lines.append(f"<i>{esc(note)}</i>")
    buttons: list[Button] = []
    if await can_confirm(deps, actor, s):
        confirm = SugCb(act="c", suggestion_id=int(s.suggestion_id)).pack()
        buttons.append(
            Button(
                label=COPY.t(lang, "label.confirm"), intent=ButtonIntent.done, callback_data=confirm
            )
        )
    elif isinstance(s.payload, PlantFactPayload | StatusPayload):
        lines.append(COPY.t(lang, "line.admin_only"))
    buttons.append(
        Button(
            label=COPY.t(lang, "label.dismiss"),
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
    lang: Language,
) -> tuple[Suggestion, ...]:
    """One message per proposed update (never mapped to a plant); the cards Telegram did not take.

    The conversation cursor has already moved past these suggestions, so a card that is not delivered
    is handed back for the caller to try again. A card the view itself cannot build is not returned:
    sending it again would fail the same way.
    """
    undelivered: list[Suggestion] = []
    for s in suggestions:
        try:  # one card that cannot be sent must not drop the ones after it
            sent = await out.send(chat_id, await suggestion_view(deps, actor, s, lang))
        except ValidationFailed as exc:
            logger.info("suggestion not sent", extra={"reason": exc.reason})
            continue
        if sent is not None and sent.state is SendState.failed:
            logger.info("suggestion card not delivered", extra={"error": sent.error})
            undelivered.append(s)
    return tuple(undelivered)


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
        if p.note and p.note.strip():
            try:  # the care is already written: a note that does not fit must not undo that message
                await deps.notes.add(actor, plant_id, cut_note(p.note), source="chat")
            except ValidationFailed as exc:
                logger.info("suggestion note not saved", extra={"reason": exc.reason})
    elif isinstance(p, SymptomPayload):
        note = cut_note(p.note, limits.SYMPTOM_NOTE) if p.note else p.note
        await deps.health.record_symptom(actor, plant_id, p.symptom, note=note)
    else:
        await deps.health.set_status(
            actor, plant_id, p.status, reason=p.reason, source=StatusSource.admin
        )

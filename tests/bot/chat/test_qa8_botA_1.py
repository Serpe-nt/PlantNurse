"""QA8 regressions: stale photo offers, the ask window, long suggestion notes, unknown facts."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from plantnurse.bot.chat.callbacks import AskCb
from plantnurse.bot.chat.suggestions import (
    apply_suggestion,
    phrase,
    send_suggestions,
    suggestion_view,
)
from plantnurse.bot.ui.text import MESSAGE_LIMIT, rendered_length
from plantnurse.domain import limits
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import (
    PlantFactPayload,
    StatusPayload,
    Suggestion,
    SymptomPayload,
)
from plantnurse.domain.enums import (
    ActorKind,
    GrowingMedium,
    Language,
    PlantStatus,
    PotMaterial,
    Role,
    Route,
    SuggestionKind,
    SuggestionState,
    SymptomKind,
)
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import MemberId, PlantId, SuggestionId
from tests.bot.chat.conftest import ADMIN, ChatKit
from tests.fakes.claude_client import ok

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def suggestion(kind: SuggestionKind, payload: Any, sid: int = 1) -> Suggestion:
    return Suggestion.model_construct(
        suggestion_id=SuggestionId(sid),
        member_id=MemberId(1),
        plant_id=PlantId(1),
        kind=kind,
        state=SuggestionState.pending,
        payload=payload,
        created_at=NOW,
        resolved_at=None,
    )


ADMIN_ACTOR = Actor(ActorKind.admin, MemberId(1))


async def test_diagnose_on_an_offer_for_an_archived_plant_attaches_nothing(kit: ChatKit) -> None:
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("monstera")).pack())
    kit.h.session.photo(ADMIN)
    await kit.settle()
    offer = kit.bot_messages(ADMIN)[-1]
    await kit.h.world.services.inventory.archive(
        kit.actor("alex", Role.admin), kit.plant("monstera")
    )

    await kit.tap(ADMIN, offer, "Diagnose")

    assert not await kit.h.world.services.photos.attachments(kit.plant("monstera"))


async def test_the_ask_window_counts_from_the_tap(kit: ChatKit) -> None:
    await kit.open_home(ADMIN)
    await kit.press(ADMIN, AskCb(plant_id=kit.plant("monstera")).pack())
    kit.h.ai.arrange.script(Route.chat, ok("Those look like spider mites."))
    kit.h.session.photo(ADMIN)
    await kit.settle()
    kit.h.clock.advance(timedelta(minutes=25))
    await kit.tap(ADMIN, kit.bot_messages(ADMIN)[-1], "Ask about this photo")
    kit.h.clock.advance(timedelta(minutes=10))
    await kit.say(ADMIN, "what are these spots?")
    await kit.settle()

    assert kit.requests[-1].attachment_id is not None


@pytest.mark.parametrize("lang", [Language.en, Language.uk])
async def test_a_long_status_reason_still_fits_one_card(lang: Language) -> None:
    payload = StatusPayload.model_construct(
        status=PlantStatus.stressed, reason="Repot soon. " * 450
    )
    view = await suggestion_view(
        None,  # type: ignore[arg-type]
        ADMIN_ACTOR,
        suggestion(SuggestionKind.status, payload),
        lang,
    )
    assert rendered_length(view.text) <= MESSAGE_LIMIT


async def test_one_unsendable_card_does_not_drop_the_next() -> None:
    sent: list[str] = []

    class Out:
        async def send(self, chat_id: int, view: Any) -> None:
            if "boom" in view.text:
                raise ValidationFailed("text", "too_long")
            sent.append(view.text)

    class Bad(SymptomPayload):
        pass

    first = suggestion(
        SuggestionKind.symptom,
        SymptomPayload.model_construct(symptom=SymptomKind.yellowing, note="boom"),
    )
    first.payload.__dict__["note"] = "x"  # the view itself is fine: make the send refuse it
    out = Out()
    real_send = out.send

    async def send(chat_id: int, view: Any) -> None:
        if not sent:
            sent.append("")
            raise ValidationFailed("text", "too_long")
        await real_send(chat_id, view)

    out.send = send  # type: ignore[method-assign]
    second = suggestion(
        SuggestionKind.symptom,
        SymptomPayload.model_construct(symptom=SymptomKind.yellowing, note="ok"),
        sid=2,
    )
    deps = SimpleNamespace()
    await send_suggestions(deps, out, 1, ADMIN_ACTOR, [first, second], Language.en)  # type: ignore[arg-type]
    assert len(sent) == 2 and "ok" in sent[1]


@pytest.mark.parametrize("size", [400, 600])
async def test_confirming_a_symptom_with_a_long_note_stores_it_cut(size: int) -> None:
    recorded: list[str | None] = []

    class Health:
        async def record_symptom(
            self, actor: Actor, plant_id: PlantId, symptom: SymptomKind, note: str | None = None
        ) -> None:
            if note is not None and len(note) > limits.SYMPTOM_NOTE:
                raise ValidationFailed("note", "too_long")
            recorded.append(note)

    note = ("curling leaves " * 60)[:size]
    s = suggestion(
        SuggestionKind.symptom,
        SymptomPayload.model_construct(symptom=SymptomKind.yellowing, note=note),
    )
    await apply_suggestion(SimpleNamespace(health=Health()), ADMIN_ACTOR, s)  # type: ignore[arg-type]
    assert len(recorded) == 1 and recorded[0] is not None
    assert len(recorded[0]) <= limits.SYMPTOM_NOTE


@pytest.mark.parametrize(
    ("payload", "lang", "expected"),
    [
        (PlantFactPayload(medium=GrowingMedium.unknown), Language.en, "growing medium: unknown"),
        (PlantFactPayload(pot_material=PotMaterial.unknown), Language.en, "pot material: unknown"),
        (
            PlantFactPayload(medium=GrowingMedium.unknown),
            Language.uk,
            "середовище для росту: невідомо",
        ),
        (
            PlantFactPayload(pot_material=PotMaterial.unknown),
            Language.uk,
            "матеріал горщика: невідомий",
        ),
    ],
)
def test_an_unknown_fact_reads_as_a_sentence(
    payload: PlantFactPayload, lang: Language, expected: str
) -> None:
    assert phrase(SimpleNamespace(payload=payload), lang) == expected  # type: ignore[arg-type]

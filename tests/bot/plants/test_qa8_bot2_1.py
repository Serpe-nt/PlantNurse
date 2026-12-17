"""QA round 8, bot screens, batch 1: the status after the masculine "Статус"/"Стан" is masculine."""

from __future__ import annotations

from typing import Any

import pytest

from plantnurse.bot.plants.triage import card_blocks
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.actor import member_actor
from plantnurse.domain.ai import DiagnosisResult
from plantnurse.domain.bot_framework import PlantParams
from plantnurse.domain.enums import Language, PlantStatus
from plantnurse.domain.ids import DiagnosisId, PlantId
from tests.bot.conftest import ADMIN, Harness
from tests.bot.plants.conftest import press
from tests.fakes.factories_edges import diagnosis_content

WORDS = {
    (Language.en, PlantStatus.healthy): "healthy",
    (Language.en, PlantStatus.stressed): "stressed",
    (Language.en, PlantStatus.critical): "critical",
    (Language.uk, PlantStatus.healthy): "здоровий",
    (Language.uk, PlantStatus.stressed): "у стресі",
    (Language.uk, PlantStatus.critical): "у критичному стані",
}
DIAG_LABEL = {Language.en: "Status", Language.uk: "Статус"}


SEEDED = {
    PlantStatus.healthy: ("rosemary", "Rosemary"),
    PlantStatus.stressed: ("fern", "Fern"),
    PlantStatus.critical: ("calathea", "Calathea"),
}


@pytest.mark.parametrize(("lang", "status"), list(WORDS))
async def test_the_plant_card_status_word_agrees_with_the_noun(
    make_harness: Any, lang: Language, status: PlantStatus
) -> None:
    h: Harness = await make_harness()
    member = await h.world.services.users.member_by_telegram_id(ADMIN)
    assert member is not None
    await h.world.services.users.set_language(member_actor(member.id, member.role), lang)
    h.session.text(ADMIN, "/start")
    await h.pump()
    plant = PlantId(h.ids[SEEDED[status][0]])
    await press(h, ADMIN, pack_screen("cc", PlantParams(plant_id=plant)))
    text = h.screen(ADMIN).text
    assert {Language.en: "Status", Language.uk: "Стан"}[lang] + f": {WORDS[lang, status]}" in text
    assert "здорова" not in text


@pytest.mark.parametrize(("lang", "status"), list(WORDS))
@pytest.mark.parametrize("suggested", [False, True])
async def test_the_diagnosis_card_status_word_agrees_with_the_noun(
    plants_harness: Harness, lang: Language, status: PlantStatus, suggested: bool
) -> None:
    h = plants_harness
    plant = await h.world.services.inventory.plant(PlantId(h.ids[SEEDED[status][0]]))
    content = diagnosis_content().model_copy(
        update={"suggested_status": status if suggested else None}
    )
    result = DiagnosisResult(
        kind="diagnosed",
        plant_id=plant.id,
        content=content,
        confidence=0.7,
        diagnosis_id=DiagnosisId(1),
        superseded=False,
        from_cache=False,
        served_model="m",
    )
    advice = await h.world.engine.guarded_advice(plant.id)
    text = "\n".join(card_blocks(plant, result, advice, None, lang))
    assert f"{DIAG_LABEL[lang]}: {WORDS[lang, status]}" in text
    assert "здорова" not in text

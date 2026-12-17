"""QA round 7: the Ukrainian status suggestion on the plant card agrees with "стан"."""

from __future__ import annotations

from typing import Any

import pytest

from plantnurse.domain.actor import member_actor
from plantnurse.domain.enums import Language, PlantStatus
from plantnurse.domain.ids import PlantId
from tests.bot.conftest import ADMIN, Harness
from tests.bot.framework.test_navigation import PKG

LINES = {
    (Language.uk, PlantStatus.healthy): "стан — здоровий (підтверджує людина)",
    (Language.uk, PlantStatus.stressed): "стан — у стресі (підтверджує людина)",
    (Language.uk, PlantStatus.critical): "стан — у критичному стані (підтверджує людина)",
    (Language.en, PlantStatus.healthy): "status healthy (a person confirms)",
}


@pytest.mark.parametrize(("lang", "status"), list(LINES))
async def test_the_status_suggestion_line_reads_right(
    make_harness: Any, lang: Language, status: PlantStatus
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    member = await h.world.services.users.member_by_telegram_id(ADMIN)
    assert member is not None
    await h.world.services.users.set_language(member_actor(member.id, member.role), lang)
    plant = PlantId(h.ids["fern"])
    decision = await h.world.engine.evaluate_now(plant)

    async def current(plant_id: Any, today: Any) -> Any:
        return decision.model_copy(update={"status_suggestion": status})

    h.world.engine.decisions.current = current  # type: ignore[method-assign,assignment]
    h.session.text(ADMIN, "/start")
    await h.pump()
    await h.tap_and_pump(ADMIN, {Language.en: "Plants", Language.uk: "Рослини"}[lang])
    await h.tap_and_pump(ADMIN, "Fern")
    assert LINES[(lang, status)] in h.screen(ADMIN).text

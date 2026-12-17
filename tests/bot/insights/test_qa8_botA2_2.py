"""QA round 8, batch A2-2: Void buttons that tell entries apart, and the Light card's no-city line once."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from typing import Any

from plantnurse.bot.insights.light import LightScreen
from plantnurse.domain.actor import member_actor
from plantnurse.domain.bot_framework import PagedPlantParams
from plantnurse.domain.enums import (
    CareKind,
    CheckKind,
    Language,
    ReadingLevel,
    Role,
    UnavailableReason,
)
from plantnurse.domain.errors import NotAvailable
from plantnurse.domain.ids import MemberId, PlantId
from plantnurse.domain.services import CareInput, ReadingInput
from tests.bot.insights.conftest import ADMIN, Harness, labels, open_screen, prime_render

FERN = 6


async def test_ukrainian_void_buttons_tell_entries_apart(ih: Harness) -> None:  # B7
    member = await ih.world.services.users.member_by_telegram_id(ADMIN)
    assert member is not None
    await ih.world.services.users.set_language(member_actor(member.id, member.role), Language.uk)
    care = ih.world.services.care
    anna = member_actor(MemberId(ih.ids["anna"]), Role.helper)
    now = ih.clock.now()
    for level, days in ((ReadingLevel.dry, 2), (ReadingLevel.still_moist, 4)):
        await care.record_reading(
            anna,
            PlantId(FERN),
            ReadingInput(
                check_kind=CheckKind.top_2cm, level=level, happened_at=now - timedelta(days=days)
            ),
        )
    for days in (1, 3):
        await care.log_care(
            anna,
            PlantId(FERN),
            CareInput(
                kind=CareKind.water, happened_at=now - timedelta(days=days), approximate=True
            ),
        )
    await prime_render(ih, FERN)
    await open_screen(ih, ADMIN, "iy", PagedPlantParams(plant_id=PlantId(FERN)))
    voids = [x for x in labels(ih, ADMIN) if x.startswith("🗑")]
    assert len(voids) == 4 and len(set(voids)) == 4, voids
    assert all("приблизно" not in x for x in voids)  # the long suffix is not on the button
    assert sum("Ґрунт: " in x for x in voids) == 2


class _Light:
    async def light_verdict(self, plant_id: Any, light_class: Any, sun_tolerance: Any) -> Any:
        raise NotAvailable(UnavailableReason.no_location)


class _Species:
    async def get(self, key: Any) -> Any:
        return SimpleNamespace(light_class="medium", sun_tolerance="low", reviewed=True)


class _Advisor:
    async def best_spot(self, plant_id: Any, *, lang: Any) -> Any:
        return SimpleNamespace(
            unavailable_reason=UnavailableReason.no_location,
            spots=(),
            text="fallback",
            scorch_warning=None,
        )


class _Render:
    async def sun_chart(self, plant_id: Any, *, lang: Any) -> Any:
        raise RuntimeError("no chart")


async def test_light_card_says_the_missing_city_once() -> None:  # A35
    plant = SimpleNamespace(id=1, nickname="Monstera", species_key="monstera", placement=None)

    async def get_plant(_id: Any) -> Any:
        return plant

    deps = SimpleNamespace(
        inventory=SimpleNamespace(plant=get_plant),
        species=_Species(),
        light=_Light(),
        care_advisor=_Advisor(),
        render=_Render(),
    )
    ctx = SimpleNamespace(deps=deps, lang=Language.en)
    view = await LightScreen(None).render(ctx, SimpleNamespace(plant_id=1))  # type: ignore[arg-type]
    assert view.text.count("Light needs your city") == 1, view.text

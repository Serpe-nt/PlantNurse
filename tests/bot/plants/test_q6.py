"""QA round 6: archived card, Pl@ntNet labels, Cancel during identification, Cyrillic sizes."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from plantnurse.bot.plants.intake import AddPlantScreen
from plantnurse.bot.plants.sizes import parse_cm
from plantnurse.domain.enums import Language
from plantnurse.domain.ids import PlantId
from tests.bot.plants.conftest import ADMIN, Harness, assert_clean, press


async def test_an_archived_plants_card_offers_no_second_opinion(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, f"cgo:cc:{int(plant)}")
    for _ in range(5):  # first-open questions come before the actions
        if not any(b.text == "Not now" for b in h.buttons(ADMIN)):
            break
        await h.tap_and_pump(ADMIN, "Not now")
    assert any("Second opinion" in b.text for b in h.buttons(ADMIN)), [
        b.text for b in h.buttons(ADMIN)
    ]
    await h.world.services.inventory.archive(await h.world.admin(), plant)
    await press(h, ADMIN, f"cgo:cc:{int(plant)}")
    assert not any("Second opinion" in b.text for b in h.buttons(ADMIN))


class _Same:
    async def show(self, lang: Language, texts: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(texts)


async def test_a_plantnet_candidate_label_carries_no_percentage() -> None:
    ctx: Any = SimpleNamespace(
        lang=Language.en,
        deps=SimpleNamespace(
            translations=_Same(), settings=SimpleNamespace(has_plantnet_key=False)
        ),
    )
    cands = [
        {
            "id": 1,
            "key": "a",
            "sci": "Ficus lyrata",
            "common": "Fiddle-leaf fig",
            "conf": 0.9,
            "src": "claude",
        },
        {
            "id": 2,
            "key": "b",
            "sci": "Monstera deliciosa",
            "common": None,
            "conf": 0.31,
            "src": "plantnet",
        },
    ]
    data = {"cands": cands, "unavailable": False, "problems": False, "advice": None}
    view = await AddPlantScreen._cands(ctx, "HEAD", data)
    labels = [b.label for row in view.rows for b in row]
    assert any("Fiddle-leaf fig · 90%" in label for label in labels)
    plantnet = next(label for label in labels if "Monstera" in label)
    assert "%" not in plantnet


async def test_cancel_tapped_while_a_photo_is_identified_stays_cancelled(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    entered, release = asyncio.Event(), asyncio.Event()
    identify: Any = h.ai.intelligence.identify

    async def held(*args: Any) -> Any:
        entered.set()
        await asyncio.wait_for(release.wait(), 5)
        return await identify(*args)

    h.ai.intelligence.identify = held  # type: ignore[method-assign,assignment]
    try:
        h.ai.arrange.unavailable()
        h.session.text(ADMIN, "/start")
        await h.pump()
        await h.tap_and_pump(ADMIN, "Add plant")
        h.session.photo(ADMIN)
        h.clock.advance(timedelta(seconds=2))
        await asyncio.wait_for(
            entered.wait(), 5
        )  # the photo is stored and identification is under way
        cancel = h.button(ADMIN, "Cancel")
        assert cancel.callback_data is not None
        h.session.callback(ADMIN, h.screen(ADMIN).message_id, cancel.callback_data)
        h.clock.advance(timedelta(seconds=2))
        await asyncio.sleep(0.2)
        release.set()
        await h.pump()
        assert "Add a plant" not in h.screen(ADMIN).text
    finally:
        release.set()
    await assert_clean(h)


@pytest.mark.parametrize(
    ("typed", "expected"),
    [("60 \u0441\u043c", 60.0), ("60\u0441\u043c", 60.0), ("60,5 \u0421\u041c", 60.5)],
)
def test_a_height_may_be_typed_with_the_cyrillic_unit(typed: str, expected: float) -> None:
    assert parse_cm(typed, 1000.0) == expected

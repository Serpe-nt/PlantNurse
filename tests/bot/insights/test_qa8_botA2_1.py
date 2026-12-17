"""QA8 batch A2-1: art settings screen honesty, the profile note's target, the regen notice."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import Any

import pytest

from plantnurse.bot.insights.art_settings import ArtParams
from plantnurse.bot.insights.callbacks import ArtAct, ArtCb, WrongAct, WrongCb
from plantnurse.bot.insights.copy import COPY
from plantnurse.domain.art import ArtLibrary
from plantnurse.domain.enums import ArtState, Language
from plantnurse.domain.ids import PlantId
from tests.bot.insights.conftest import ADMIN, ALL, Harness, labels, open_screen, press
from tests.bot.insights.test_card import MONSTERA, open_card


@pytest.fixture
async def keyed(make_harness: Callable[..., Any]) -> Harness:
    h: Harness = await make_harness(subpackages=ALL, meta_api_key="test-key-not-real")
    return h


def library(h: Harness) -> Any:
    return h.app.container.get(ArtLibrary)


async def generate(h: Harness) -> None:
    await open_screen(h, ADMIN, "ia", ArtParams())
    await h.tap_and_pump(ADMIN, "Generate missing")
    await h.tap_and_pump(ADMIN, "Yes, spend the credit")
    await open_screen(h, ADMIN, "ia", ArtParams())


async def test_an_open_spend_prompt_is_dropped_when_art_is_switched_off(
    keyed: Harness,
) -> None:  # A31
    art = library(keyed)
    art.arrange.art_on(True)
    await open_screen(keyed, ADMIN, "ia", ArtParams())
    await keyed.tap_and_pump(ADMIN, "Generate missing")
    assert "Yes, spend the credit" in labels(keyed, ADMIN)
    art.arrange.art_on(False)  # switched off elsewhere while the prompt is open
    await open_screen(keyed, ADMIN, "ia", ArtParams(confirm="generate"))
    assert "Yes, spend the credit" not in labels(keyed, ADMIN)
    assert any("Turn art on" in x for x in labels(keyed, ADMIN))


async def test_a_pending_picture_without_its_file_cannot_be_approved(keyed: Harness) -> None:  # A32
    art = library(keyed)
    art.arrange.art_on(True)
    await generate(keyed)
    item = (await art.pending())[0]
    art.arrange.delete_file(item.asset.asset_id)
    await open_screen(keyed, ADMIN, "ia", ArtParams())
    shown = labels(keyed, ADMIN)
    assert "file is missing" in keyed.screen(ADMIN).text
    assert not any("Approve" in x for x in shown) and any("Reject" in x for x in shown)
    # a stale Approve tap is refused too, and the picture stays pending
    await press(keyed, ADMIN, ArtCb(act=ArtAct.approve, asset_id=int(item.asset.asset_id)).pack())
    states = {p.asset.asset_id: p.asset.state for p in await art.pending()}
    assert states[item.asset.asset_id] is ArtState.pending
    assert "file is missing" in keyed.screen(ADMIN).text


async def test_a_failed_regenerate_after_the_reject_tells_the_truth(keyed: Harness) -> None:  # A33
    art = library(keyed)
    art.arrange.art_on(True)
    await generate(keyed)
    await keyed.tap_and_pump(ADMIN, "Regenerate this one")

    def boom(key: str, *a: object) -> None:
        raise OSError("disk full")

    art._attempt = boom
    await keyed.tap_and_pump(ADMIN, "Yes, spend the credit")
    text = keyed.screen(ADMIN).text
    assert COPY.t(Language.en, "art.regen_lost") in text
    assert "Nothing was recorded twice" not in text


async def test_a_refused_regenerate_leaves_the_waiting_picture_alone(keyed: Harness) -> None:  # A33
    art = library(keyed)
    art.arrange.art_on(True)
    await generate(keyed)
    before = len(await art.pending())
    await keyed.tap_and_pump(ADMIN, "Regenerate this one")
    art.arrange.art_on(False)
    await keyed.tap_and_pump(ADMIN, "Yes, spend the credit")
    assert len(await art.pending()) == before  # the service refused before anything was rejected


async def test_the_profile_note_regenerates_the_stored_species_key(ih: Harness) -> None:  # A34
    seen: list[str] = []
    inventory = ih.world.services.inventory
    real = inventory.plant

    async def plant(plant_id: PlantId) -> Any:
        found = await real(plant_id)
        return found.model_copy(update={"species_name": "Swiss cheese plant"})  # intake's label

    inventory.plant = plant  # type: ignore[method-assign]

    async def regenerate(name: str, note: str, actor: object) -> object:
        seen.append(name)
        raise AssertionError("stop here")

    ih.ai.species.regenerate_with_note = regenerate  # type: ignore[method-assign,assignment]
    await open_card(ih, ADMIN, MONSTERA)
    await press(ih, ADMIN, WrongCb(act=WrongAct.ask, plant_id=MONSTERA).pack())
    ih.session.text(ADMIN, "It wants less light")
    with contextlib.suppress(AssertionError):
        await ih.pump()
    assert seen == ["monstera deliciosa"]


def test_the_regen_failed_notice_does_not_claim_the_served_picture_is_gone() -> None:  # B6
    for lang in (Language.en, Language.uk):
        assert COPY.t(lang, "art.regen_failed") != COPY.t(lang, "art.regen_lost")
    assert "old one is gone" not in COPY.t(Language.en, "art.regen_failed")
    assert "стару" not in COPY.t(Language.uk, "art.regen_failed")

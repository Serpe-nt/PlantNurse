"""QA9 Q13: invisible-only typed names, Try again after the photos aged out, a repeat room tap after
the plant was saved, and a typed species name taken as the member's own word."""

from __future__ import annotations

from datetime import timedelta

import pytest

from plantnurse.bot.plants import lazy
from plantnurse.bot.plants.common import typed_name
from tests.bot.plants.conftest import ADMIN, Harness, go, say
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import identify_output


async def _start(h: Harness) -> None:
    h.session.text(ADMIN, "/start")
    await h.pump()
    await h.tap_and_pump(ADMIN, "Add plant")


def test_typed_name_drops_invisible_edges_and_refuses_invisible_only() -> None:
    assert typed_name("\u200b\u200b\u200b") == ""
    assert typed_name(" \u200d \u2060 ") == ""
    assert typed_name(None) == ""
    assert typed_name("\u200b Peace lily \u200e") == "Peace lily"
    assert typed_name("Fern") == "Fern"


async def test_invisible_only_name_is_refused_at_intake(plants_harness: Harness) -> None:
    h = plants_harness
    await _start(h)
    await h.tap_and_pump(ADMIN, "Add without a photo")
    await say(h, ADMIN, "\u200b\u200b\u200b")
    assert "Please type a name" in h.screen(ADMIN).text
    assert "Where does" not in h.screen(ADMIN).text


async def test_try_again_after_the_photos_aged_out_leaves_the_busy_state(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    h.ai.arrange.unavailable()
    h.session.photo(ADMIN)
    await go(h)
    assert "cannot identify" in h.screen(ADMIN).text
    h.clock.advance(timedelta(hours=49))
    assert await h.world.services.photos.cleanup_unlinked()
    h.ai.arrange.unavailable(False)
    h.ai.arrange.script("identify", ok(identify_output(0.8, 0.1, names=["Fern", "Fig"])))
    await h.tap_and_pump(ADMIN, "Try again")
    text = h.screen(ADMIN).text
    assert "Looking at your photos" not in text, text
    assert "could not fetch that photo" in text, text
    assert any("without a photo" in b.text for b in h.buttons(ADMIN))


async def test_repeat_room_tap_after_the_plant_was_saved_makes_no_second_plant(
    plants_harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = plants_harness
    inventory = h.world.services.inventory
    await _start(h)
    await h.tap_and_pump(ADMIN, "Add without a photo")
    await say(h, ADMIN, "Monstera")
    before = len(await inventory.plants())
    real = lazy.continue_add
    calls = {"n": 0}

    async def flaky(*args: object, **kwargs: object) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("transient fault after the plant was saved")
        await real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(lazy, "continue_add", flaky)
    await h.tap_and_pump(ADMIN, "Living room")  # the update fails after the plant is saved
    assert len(await inventory.plants()) == before + 1
    await h.tap_and_pump(ADMIN, "Living room")
    assert len(await inventory.plants()) == before + 1
    assert calls["n"] == 2
    assert "Added" in h.screen(ADMIN).text


async def test_typed_species_name_is_confirmed_like_the_edit_path(plants_harness: Harness) -> None:
    h = plants_harness
    await _start(h)
    await h.tap_and_pump(ADMIN, "Add without a photo")
    await say(h, ADMIN, "Peace lily")
    await h.tap_and_pump(ADMIN, "Bedroom")
    plants = [
        p for p in await h.world.services.inventory.plants() if p.species_name == "Peace lily"
    ]
    assert len(plants) == 1
    assert plants[0].species_confirmed is True

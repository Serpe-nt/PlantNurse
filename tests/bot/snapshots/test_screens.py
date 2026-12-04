"""Snapshots of every screen, flow step and pushed message, with button styles and rich messages on and off."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from plantnurse.bot.ui.text import rendered_length
from tests.bot.insights.conftest import ALL
from tests.bot.insights.rich_helpers import model_rich_sends
from tests.bot.snapshots import snap
from tests.bot.snapshots.flows import walk_everything, walk_fresh
from tests.bot.snapshots.scenes import Shot, Walk, render_shots, words_of

CHROME = ("🏠 Home", "📅 Today", "🌱 Add plant")
BACK = "← Back"
JARGON = {"dli", "ppfd", "token", "tokens", "prefix", "cache"}
STYLES = [True, False]
# Screens whose view sets back=False (a flow with its own Cancel, a first step) or has nothing behind it.
NO_BACK = (
    "home",
    "room setup",
    "onboarding",
    "welcome tour",
    "members: remove",
    "settings: a time",
    "settings: typing a time",
    "settings: city, asking",
    "settings: city, which one",
    "settings: city, confirm",
)


async def main_walk(make: Callable[..., Any], *, styles: bool, rich: bool) -> list[Shot]:
    h = await make(
        subpackages=ALL,
        meta_api_key="test-key-not-real",
        tg_button_styles=styles,
        tg_rich_messages=rich,
    )
    model_rich_sends(h)
    return await walk_everything(h)


async def fresh_walk(make: Callable[..., Any], *, styles: bool, rich: bool) -> list[Shot]:
    h = await make(
        subpackages=ALL,
        household=False,
        tg_button_styles=styles,
        tg_rich_messages=rich,
    )
    await h.world.admin()
    walker = Walk(h)
    await walk_fresh(walker)
    return walker.shots


def name(prefix: str, styles: bool, rich: bool) -> str:
    return f"{prefix}_styles_{'on' if styles else 'off'}_rich_{'on' if rich else 'off'}"


@pytest.fixture(scope="module")
def cache() -> dict[str, list[Shot]]:
    return {}


@pytest.mark.parametrize("rich", [False, True], ids=["rich_off", "rich_on"])
@pytest.mark.parametrize("styles", STYLES, ids=["styles_on", "styles_off"])
async def test_the_screens_and_messages_match_their_snapshots(
    make_harness: Callable[..., Any], styles: bool, rich: bool
) -> None:
    """Four files: the only screen the rich flag changes is the report (its "Send as a rich message" button)."""
    shots = await main_walk(make_harness, styles=styles, rich=rich)
    snap.check(name("screens", styles, rich), render_shots(shots))


@pytest.mark.parametrize("rich", [False, True], ids=["rich_off", "rich_on"])
@pytest.mark.parametrize("styles", STYLES, ids=["styles_on", "styles_off"])
async def test_onboarding_in_an_empty_household_matches_its_snapshots(
    make_harness: Callable[..., Any], styles: bool, rich: bool
) -> None:
    shots = await fresh_walk(make_harness, styles=styles, rich=rich)
    snap.check(name("onboarding", styles, rich), render_shots(shots))


async def all_shots(make: Callable[..., Any]) -> list[Shot]:
    return await main_walk(make, styles=True, rich=False)


async def test_every_screen_ends_with_the_home_today_add_plant_row_and_has_a_way_back(
    make_harness: Callable[..., Any],
) -> None:
    shots = await all_shots(make_harness)
    screens = [s for s in shots if not s.pushed]
    assert len(screens) > 80
    for s in screens:
        last = [part.split(" | ")[0] for part in s.keyboard[-1].split(" ; ")]
        assert tuple(last[-3:]) == CHROME, f"{s.title}: {s.keyboard[-1]}"
        labels = [part.split(" | ")[0] for row in s.keyboard for part in row.split(" ; ")]
        if s.title.startswith(NO_BACK):
            continue
        assert BACK in labels, f"{s.title} has no Back: {labels}"
    for s in shots:
        if s.pushed:  # a pushed message carries no Home row (bot-framework.md section 8, rule 12)
            assert not any(CHROME[0] in row for row in s.keyboard), s.title


async def test_no_message_is_longer_than_telegram_allows(make_harness: Callable[..., Any]) -> None:
    for s in await all_shots(make_harness):
        limit = 1024 if s.photo else 4096
        assert rendered_length(s.text) <= limit, s.title


async def test_no_screen_or_message_outside_stats_uses_the_jargon_words(
    make_harness: Callable[..., Any],
) -> None:
    shots = await all_shots(make_harness)
    found = JARGON & set(words_of(shots))
    assert not found, f"jargon in a screen or message: {sorted(found)}"
    stats = [s for s in shots if s.title.startswith("stats")]
    assert any("cache" in s.text.lower() for s in stats)  # Stats is where the figures belong


async def test_onboarding_uses_none_of_the_jargon_words(make_harness: Callable[..., Any]) -> None:
    fresh = await fresh_walk(make_harness, styles=True, rich=False)
    assert len(fresh) > 10
    assert not JARGON & set(words_of(fresh))


async def test_every_snapshot_names_its_estimates(make_harness: Callable[..., Any]) -> None:
    shots = await all_shots(make_harness)
    card = next(s for s in shots if s.title == "card with its evidence")
    assert "estimate" in card.text and "Soil reported dry" in card.text and "by Anna" in card.text
    light = next(s for s in shots if s.title == "light: a good spot")
    assert "(estimate)" in light.text
    message = next(s for s in shots if s.title == "care message")
    assert "by Anna" in message.text and "(estimate)" in message.text

"""Settings, Art: the admin approves pictures one at a time; generation always asks first."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from aiogram.methods import EditMessageMedia, SendPhoto

from plantnurse.bot.insights.art_settings import ArtParams
from plantnurse.bot.insights.callbacks import ArtAct, ArtCb
from plantnurse.bot.insights.help import HelpParams, HelpTopic
from plantnurse.domain.art import ArtLibrary
from plantnurse.domain.bot_framework import NoParams
from plantnurse.domain.ids import ArtAssetId
from tests.bot.insights.conftest import (
    ADMIN,
    ALL,
    HELPER,
    Harness,
    labels,
    open_screen,
    press,
    say,
)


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
    await open_screen(h, ADMIN, "ia", ArtParams())  # back on the screen, with the new pictures


def photos_sent(h: Harness) -> list[object]:
    out: list[object] = []
    for call in h.session.calls:
        if isinstance(call, SendPhoto):
            out.append(call.photo)
        elif isinstance(call, EditMessageMedia):
            out.append(call.media.media)
    return out


async def test_art_is_hidden_from_settings_without_a_meta_key(ih: Harness) -> None:
    await open_screen(ih, ADMIN, "fs", NoParams())
    assert not any("Art" in x for x in labels(ih, ADMIN))
    assert any("Spend alert" in x for x in labels(ih, ADMIN))


async def test_art_appears_in_settings_with_a_key_and_has_no_actions_without_one(
    keyed: Harness,
) -> None:
    await open_screen(keyed, ADMIN, "fs", NoParams())
    assert any("Art" in x for x in labels(keyed, ADMIN))
    library(keyed).arrange.meta_key(False)
    await open_screen(keyed, ADMIN, "ia", ArtParams())
    assert "no Meta key" in keyed.screen(ADMIN).text
    assert not any("Generate" in x or "Approve" in x for x in labels(keyed, ADMIN))


async def test_generation_asks_first_and_names_the_credit_it_spends(keyed: Harness) -> None:
    art = library(keyed)
    await open_screen(keyed, ADMIN, "ia", ArtParams())
    await keyed.tap_and_pump(ADMIN, "Generate missing")
    text = keyed.screen(ADMIN).text
    assert "spends Meta credit" in text and "of 500" in text
    assert art.arrange.provider_calls() == 0  # nothing yet
    await keyed.tap_and_pump(ADMIN, "Cancel")
    assert art.arrange.provider_calls() == 0
    await open_screen(keyed, ADMIN, "ia", ArtParams())
    await keyed.tap_and_pump(ADMIN, "Generate missing")
    await keyed.tap_and_pump(ADMIN, "Yes, spend the credit")
    assert art.arrange.provider_calls() > 0
    assert (await art.usage()).pending > 0
    await open_screen(keyed, ADMIN, "ia", ArtParams())
    assert "Waiting:" in keyed.screen(ADMIN).text


async def test_an_unapproved_picture_is_never_used_until_it_is_approved(keyed: Harness) -> None:
    art = library(keyed)
    await generate(keyed)
    pending = await art.pending()
    about = next(p for p in pending if p.asset.key == "ui:tour.about")
    assert await art.get("ui:tour.about") is None
    await say(keyed, HELPER, "/home")
    await open_screen(keyed, HELPER, "it", HelpParams(topic=HelpTopic.tour))
    assert not keyed.screen(HELPER).photo  # text only: the picture is still pending
    await press(keyed, ADMIN, ArtCb(act=ArtAct.approve, asset_id=int(about.asset.asset_id)).pack())
    assert "Approved" in keyed.screen(ADMIN).text
    image = await art.get("ui:tour.about")
    assert image is not None
    await open_screen(keyed, HELPER, "it", HelpParams(topic=HelpTopic.tour))
    assert keyed.screen(HELPER).photo  # approved: now the tour has its picture
    first = [p for p in photos_sent(keyed) if not isinstance(p, str)]
    again = len(photos_sent(keyed))
    await open_screen(keyed, HELPER, "it", HelpParams(topic=HelpTopic.tour))
    assert len(photos_sent(keyed)) > again and isinstance(photos_sent(keyed)[-1], str)
    assert first  # the first send uploaded it; the later one used the stored file ID


async def test_reject_and_regenerate_each_need_a_confirmation(keyed: Harness) -> None:
    art = library(keyed)
    await generate(keyed)
    calls = art.arrange.provider_calls()
    await keyed.tap_and_pump(ADMIN, "Regenerate this one")
    assert "spends Meta credit" in keyed.screen(ADMIN).text
    assert art.arrange.provider_calls() == calls
    await keyed.tap_and_pump(ADMIN, "Yes, spend the credit")
    assert art.arrange.provider_calls() == calls + 1
    await open_screen(keyed, ADMIN, "ia", ArtParams())
    await keyed.tap_and_pump(ADMIN, "Reject")
    assert "Rejected" in keyed.screen(ADMIN).text


async def test_the_portrait_option_is_unavailable_with_its_reason(keyed: Harness) -> None:
    await open_screen(keyed, ADMIN, "ia", ArtParams())
    assert "waiting for Meta's data-retention terms" in keyed.screen(ADMIN).text.replace(
        "&#x27;", "'"
    )
    button = keyed.button(ADMIN, "Plant portrait")
    assert button.text.startswith("🔒")
    assert button.callback_data is None and button.disabled is not None  # styles on


async def test_the_portrait_option_without_button_styles_answers_with_its_reason(
    make_harness: Callable[..., Any],
) -> None:
    h: Harness = await make_harness(
        subpackages=ALL, meta_api_key="test-key-not-real", tg_button_styles=False
    )
    await open_screen(h, ADMIN, "ia", ArtParams())
    button = h.button(ADMIN, "Plant portrait")
    assert button.callback_data == "cun:portrait"
    await h.tap_and_pump(ADMIN, "Plant portrait")
    assert "data-retention" in h.screen(ADMIN).text.replace("&#x27;", "'")


async def test_the_art_switch_goes_through_the_household_setting(keyed: Harness) -> None:
    household = keyed.world.services.household
    library(keyed).arrange.art_on(False)
    await open_screen(keyed, ADMIN, "ia", ArtParams())
    await keyed.tap_and_pump(ADMIN, "Turn art on")
    assert (await household.settings()).art_on is True
    library(keyed).arrange.art_on(True)
    await open_screen(keyed, ADMIN, "ia", ArtParams())
    await keyed.tap_and_pump(ADMIN, "Turn art off")
    assert (await household.settings()).art_on is False


async def test_a_helper_cannot_decide_on_a_picture(keyed: Harness) -> None:
    art = library(keyed)
    await generate(keyed)
    asset = (await art.pending())[0].asset
    await say(keyed, HELPER, "/home")
    await press(keyed, HELPER, ArtCb(act=ArtAct.approve, asset_id=int(asset.asset_id)).pack())
    assert (await art.pending())[0].asset.asset_id == ArtAssetId(int(asset.asset_id))
    assert "Only the household admin" in keyed.screen(HELPER).text

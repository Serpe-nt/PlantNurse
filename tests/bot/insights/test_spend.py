"""Settings, Spend alert: the soft threshold, edited only through the Household service."""

from __future__ import annotations

from decimal import Decimal

from plantnurse.bot.insights.callbacks import SpendCb, SpendChoice
from plantnurse.domain.bot_framework import NoParams
from tests.bot.insights.conftest import ADMIN, HELPER, Harness, open_screen, press, say


async def test_the_threshold_is_off_by_default_and_set_through_the_household(ih: Harness) -> None:
    household = ih.world.services.household
    await open_screen(ih, ADMIN, "ik", NoParams())
    assert "Now: off" in ih.screen(ADMIN).text
    await ih.tap_and_pump(ADMIN, "$20 a month")
    assert (await household.settings()).spend_soft_threshold_usd == Decimal(20)
    assert "Now: $20 a month" in ih.screen(ADMIN).text
    await ih.tap_and_pump(ADMIN, "Off")
    assert (await household.settings()).spend_soft_threshold_usd is None


async def test_a_helper_cannot_change_it(ih: Harness) -> None:
    await say(ih, HELPER, "/home")
    await press(ih, HELPER, SpendCb(choice=SpendChoice.d50).pack())
    assert (await ih.world.services.household.settings()).spend_soft_threshold_usd is None
    assert "Only the household admin" in ih.screen(HELPER).text

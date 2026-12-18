"""QA round 9, batch Q07: the 1.0.0 city button, the guide line."""

from __future__ import annotations

from plantnurse.bot.flows.setup_city import CityConfirm
from tests.bot.conftest import ADMIN, Harness
from tests.bot.flows.setup.conftest import (
    BERLIN,
    craft,
    say,
    tap,
    text_of,
    weather,
)


async def test_a_1_0_0_yes_button_still_confirms_its_city(home: Harness) -> None:
    """M021.upgrade.1: a Yes button written by 1.0.0 carries the coordinate key and still works."""
    h = home
    weather(h).arrange.geocoder([BERLIN])
    await say(h, ADMIN, "/home")
    await tap(h, ADMIN, "Settings")
    await tap(h, ADMIN, "City")
    await tap(h, ADMIN, "Change city")
    await say(h, ADMIN, "Berlin")
    old_key = f"{round(BERLIN.latitude * 100)}_{round(BERLIN.longitude * 100)}"
    await craft(h, ADMIN, CityConfirm(key=old_key).pack())
    assert "out of date" not in text_of(h, ADMIN)
    assert "City set to Berlin" in text_of(h, ADMIN)


async def test_an_unknown_city_key_is_still_out_of_date(home: Harness) -> None:
    h = home
    weather(h).arrange.geocoder([BERLIN])
    await say(h, ADMIN, "/home")
    await tap(h, ADMIN, "Settings")
    await tap(h, ADMIN, "City")
    await tap(h, ADMIN, "Change city")
    await say(h, ADMIN, "Berlin")
    await craft(h, ADMIN, CityConfirm(key="9_9").pack())
    assert "out of date" in text_of(h, ADMIN)


async def test_home_promises_the_guide_only_for_steps_it_can_open(fresh: Harness) -> None:
    """B005.firstweek.1: after Skip on city, room and plant, Home no longer says /start guides setup."""
    h = fresh
    await say(h, ADMIN, "/start")
    await tap(h, ADMIN, "Let's start")
    await say(h, ADMIN, "/home")
    assert "Send /start for the guided setup" in text_of(h, ADMIN)  # nothing skipped yet
    await say(h, ADMIN, "/start")
    await tap(h, ADMIN, "Skip for now")  # city
    await tap(h, ADMIN, "Skip for now")  # room
    await tap(h, ADMIN, "Next")  # plant: add_plant is not registered here, so the step says Next
    await say(h, ADMIN, "/home")
    home_text = text_of(h, ADMIN)
    assert "Still to set up: your city" in home_text
    assert "guided setup" not in home_text

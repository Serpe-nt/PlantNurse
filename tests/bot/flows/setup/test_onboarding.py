"""Onboarding: welcome, city, first room, first plant, household; resumable; the city may be skipped."""

from __future__ import annotations

from typing import Any

from plantnurse.bot.flows.members import INVITE_LINE
from tests.bot.conftest import ADMIN, HELPER, Harness
from tests.bot.flows.setup.conftest import (
    BERLIN,
    FLOWS,
    HOME_MARK,
    add_city,
    add_room,
    assert_no_flow_state,
    assert_one_screen,
    bot_messages,
    flow_of,
    labels,
    say,
    tap,
    text_of,
)


async def begin(h: Harness) -> None:
    await say(h, ADMIN, "/start")
    assert "Let's set up PlantNurse" in text_of(h, ADMIN)


async def test_onboarding_runs_end_to_end(fresh: Harness) -> None:
    h = fresh
    await begin(h)
    await tap(h, ADMIN, "Let's start")
    assert "Step 1 of 4" in text_of(h, ADMIN)
    await tap(h, ADMIN, "Enter my city")
    assert "Type the name of your city" in text_of(h, ADMIN)
    await add_city(h)
    assert [x for x in labels(h, ADMIN) if "Berlin" in x] == [
        "Berlin, Germany",
        "Berlin, Connecticut, United States",
    ]
    await tap(h, ADMIN, "Berlin, Germany")
    assert "Use <b>Berlin, Germany</b>?" in text_of(h, ADMIN)
    await tap(h, ADMIN, "Yes, use it")
    location = h.world.services.store.location
    assert (
        location is not None
        and location.city == "Berlin"
        and location.time_zone == BERLIN.time_zone
    )
    assert "Step 2 of 4" in text_of(h, ADMIN)
    await tap(h, ADMIN, "Add a room")
    await add_room(h)
    assert len(await h.world.services.inventory.rooms()) == 1
    assert "Step 3 of 4" in text_of(h, ADMIN)
    assert "Add plants from Home." in text_of(h, ADMIN)  # add_plant is not registered here
    await tap(h, ADMIN, "Next")
    assert "Step 4 of 4" in text_of(h, ADMIN)
    await tap(h, ADMIN, "Finish")
    assert "Setup finished." in text_of(h, ADMIN) and HOME_MARK in text_of(h, ADMIN)
    assert "household members" not in text_of(h, ADMIN)  # Finish was tapped
    assert "Send /start" not in text_of(h, ADMIN)
    h.session.assert_private_only()
    assert len([m for m in bot_messages(h, ADMIN) if m.rows]) == 1


async def test_skip_for_now_stores_no_location_and_the_rest_still_works(fresh: Harness) -> None:
    h = fresh
    await begin(h)
    await tap(h, ADMIN, "Let's start")
    await tap(h, ADMIN, "Skip for now")
    assert h.world.services.store.location is None
    assert "Step 2 of 4" in text_of(h, ADMIN)
    await tap(h, ADMIN, "Add a room")
    await add_room(h, name="Bedroom")
    assert [r.name for r in await h.world.services.inventory.rooms()] == ["Bedroom"]
    assert h.world.services.store.location is None
    assert "Step 3 of 4" in text_of(h, ADMIN)


async def test_a_plain_start_resumes_at_the_first_open_step(fresh: Harness) -> None:
    h = fresh
    await begin(h)
    await tap(h, ADMIN, "Let's start")
    await tap(h, ADMIN, "Skip for now")
    await say(h, ADMIN, "/start")  # /start clears the flow state; the progress record stays
    assert "Step 2 of 4" in text_of(h, ADMIN)


async def test_onboarding_resumes_after_a_restart_at_the_same_step(
    fresh: Harness, make_harness: Any
) -> None:
    h = fresh
    await begin(h)
    await tap(h, ADMIN, "Let's start")
    await tap(h, ADMIN, "Skip for now")
    await tap(h, ADMIN, "Add a room")
    await tap(h, ADMIN, "Type another name")
    state, _ = await flow_of(h, ADMIN)
    assert state is not None  # waiting for the room's name
    await h.app.stop()
    h2: Harness = await make_harness(
        subpackages=FLOWS, household=False
    )  # a new process, same database
    await say(h2, ADMIN, "Hall")  # the typed name lands in the step the first process left open
    assert "<b>Hall</b>" in text_of(h2, ADMIN) and "Where is it?" in text_of(h2, ADMIN)
    await say(h2, ADMIN, "/start")
    assert "Step 2 of 4" in text_of(h2, ADMIN)  # the progress record survived too


async def test_a_finished_household_opens_home_on_start(home: Harness) -> None:
    h = home
    admin = await h.world.admin()
    await h.world.services.household.clear_location(admin)
    await say(h, ADMIN, "/start")  # no city: setup is still missing
    assert "Let's set up PlantNurse" in text_of(h, ADMIN)
    await h.world.services.household.set_location(admin, BERLIN)
    await say(h, ADMIN, "/start")  # city, room and plant all exist: Home opens
    assert text_of(h, ADMIN).startswith(HOME_MARK)


async def test_the_home_checklist_lists_what_is_missing_for_the_admin_only(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness(subpackages=FLOWS, household=False)
    await h.world.services.users.create_invite(await h.world.admin())
    await say(h, ADMIN, "/home")
    assert (
        "Still to set up: your city (in Settings), a room (in Rooms), a first plant (Add plant)."
        in text_of(h, ADMIN)
    )
    assert "household members" not in text_of(h, ADMIN)  # an invite is already out


async def test_a_helper_sees_no_setup_lines_and_no_onboarding(home: Harness) -> None:
    h = home
    await say(h, HELPER, "/start")
    assert "Still to set up" not in text_of(h, HELPER)
    assert "Let's set up" not in text_of(h, HELPER)


async def test_the_invite_step_sends_one_link_and_keeps_one_screen(fresh: Harness) -> None:
    h = fresh
    await begin(h)
    await tap(h, ADMIN, "Let's start")
    await tap(h, ADMIN, "Skip for now")  # city
    await tap(h, ADMIN, "Skip for now")  # room
    await tap(h, ADMIN, "Next")  # plant: add_plant is not registered here
    assert "Step 4 of 4" in text_of(h, ADMIN)
    await tap(h, ADMIN, "Invite someone")
    pushed = [m for m in bot_messages(h, ADMIN) if INVITE_LINE in m.text]
    assert len(pushed) == 1
    assert_one_screen(h, ADMIN, pushed=1)
    assert "Step 4 of 4" in text_of(h, ADMIN)  # the screen is redrawn below the link


async def test_cancel_at_every_onboarding_step_leaves_no_state_and_one_screen(
    fresh: Harness,
) -> None:
    h = fresh
    # Each round resumes at the first open step with /start, does what the step offers, then cancels.
    rounds: tuple[list[str], ...] = (
        [],  # welcome
        ["Let's start"],  # city
        ["Enter my city"],  # the city prompt
        ["Skip for now"],  # room
        ["Add a room", "Type another name"],  # the room's name prompt
        ["Skip for now"],  # plant
        ["Next"],  # household
    )
    for taps in rounds:
        await say(h, ADMIN, "/start")
        for label in taps:
            await tap(h, ADMIN, label)
        await tap(h, ADMIN, "Cancel")
        await assert_no_flow_state(h, ADMIN)
        assert_one_screen(h, ADMIN)
    assert text_of(h, ADMIN).startswith(HOME_MARK)  # the last cancel leaves onboarding for Home

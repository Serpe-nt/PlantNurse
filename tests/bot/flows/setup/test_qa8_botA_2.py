"""QA8 batch 2 regressions: setup guide pointer, room name checks, typed time key, city keys."""

from __future__ import annotations

import pytest

from plantnurse.bot.flows.setup_city import candidate_key, place_name
from plantnurse.domain.light_weather import GeocodeCandidate
from tests.bot.conftest import ADMIN, Harness
from tests.bot.flows.setup.conftest import (
    BERLIN,
    HOME_MARK,
    flow_of,
    say,
    tap,
    text_of,
    weather,
)


async def test_the_guide_pointer_is_dropped_when_start_would_open_home(home: Harness) -> None:
    h = home
    # city, room and plant exist, the admin is alone: only the members todo is left
    admin = await h.world.admin()
    for member in await h.world.services.users.members():
        if member.id != admin.member_id:
            await h.world.services.users.remove_member(admin, member.id, purge_conversations=False)
    await say(h, ADMIN, "/start")
    assert "household members" in text_of(h, ADMIN)
    assert "/start" not in text_of(h, ADMIN)
    await say(h, ADMIN, "/start")
    assert text_of(h, ADMIN).startswith(HOME_MARK)


async def test_the_guide_pointer_stays_while_start_opens_onboarding(home: Harness) -> None:
    h = home
    await h.world.services.household.clear_location(await h.world.admin())
    await say(h, ADMIN, "/home")
    assert "Send /start for the guided setup" in text_of(h, ADMIN)


@pytest.mark.parametrize(
    ("typed", "notice"),
    [("   ", "A room needs a name."), ("A" * 41, "too long"), ("A" * 4050, "too long")],
    ids=["blank", "41", "4050"],
)
async def test_a_bad_typed_room_name_is_asked_again_at_once(
    home: Harness, typed: str, notice: str
) -> None:
    h = home
    await say(h, ADMIN, "/home")
    await tap(h, ADMIN, "Rooms")
    await tap(h, ADMIN, "Add room")
    await tap(h, ADMIN, "Type another name")
    await say(h, ADMIN, typed)
    assert notice in text_of(h, ADMIN)
    assert "Type the room's name" in text_of(h, ADMIN)
    state, data = await flow_of(h, ADMIN)
    assert state is not None and "name" not in data.get("room", {})
    await say(h, ADMIN, "Desk")  # still the room flow, not the chat
    assert "<b>Desk</b>" in text_of(h, ADMIN) and "Where is it?" in text_of(h, ADMIN)


async def test_a_typed_time_goes_to_the_time_on_screen(home: Harness) -> None:
    h = home
    settings = await h.world.services.household.settings()
    await say(h, ADMIN, "/home")
    await tap(h, ADMIN, "Settings")
    await tap(h, ADMIN, "Times")
    await tap(h, ADMIN, "Care round")
    await tap(h, ADMIN, "Type a time")
    await tap(h, ADMIN, "Home")  # the flow state is left behind
    await tap(h, ADMIN, "Settings")
    await tap(h, ADMIN, "Times")
    await tap(h, ADMIN, "Evening reminder")
    await say(h, ADMIN, "19:30")
    after = await h.world.services.household.settings()
    assert after.evening_reminder_time.strftime("%H:%M") == "19:30"
    assert after.care_round_time == settings.care_round_time


def _cand(region: str) -> GeocodeCandidate:
    return BERLIN.model_copy(update={"city": "Springfield", "region": region})


def test_candidates_at_one_point_get_distinct_keys_that_fit_a_button() -> None:
    first, second = _cand("Illinois"), _cand("Illinois (county seat)")
    assert candidate_key(first) != candidate_key(second)
    assert candidate_key(first) == candidate_key(first.model_copy())
    assert len(candidate_key(first).encode()) <= 16


async def test_the_second_of_two_same_point_candidates_confirms_its_own_name(
    fresh: Harness,
) -> None:
    h = fresh
    first, second = _cand("Illinois"), _cand("Illinois (county seat)")
    weather(h).arrange.geocoder([first, second])
    await say(h, ADMIN, "/home")
    await tap(h, ADMIN, "Settings")
    await tap(h, ADMIN, "City")
    await tap(h, ADMIN, "Change city")
    await say(h, ADMIN, "Springfield")
    await tap(h, ADMIN, place_name(second))
    assert "county seat" in text_of(h, ADMIN)
    await tap(h, ADMIN, "Yes")
    assert "county seat" in text_of(h, ADMIN)

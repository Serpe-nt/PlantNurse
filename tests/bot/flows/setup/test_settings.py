"""Settings: sections, times, care days, switches, the city; admin only."""

from __future__ import annotations

from datetime import time
from typing import Any

import pytest
from pydantic import SecretStr

from plantnurse.bot.container import BotRuntime
from plantnurse.bot.flows.onboarding import OnbStep, Step
from plantnurse.bot.flows.rooms import RoomNameType
from plantnurse.bot.flows.settings import (
    FROST_LINE,
    PLANTNET_LINE,
    DaySet,
    SwitchSet,
    TimeKey,
    TimeSet,
    TimeType,
    Toggle,
    Weekday,
)
from plantnurse.bot.flows.setup_city import CityClear, CityConfirm, CityEnter
from plantnurse.bot.flows.setup_common import SetupFlow
from plantnurse.bot.registry import BotRegistryImpl
from plantnurse.bot.ui.constants import PERMISSION_LINE
from plantnurse.domain.bot_framework import BotRegistry
from tests.bot.conftest import ADMIN, HELPER, Harness
from tests.bot.flows.setup.conftest import (
    FLOWS,
    HOME_MARK,
    add_city,
    assert_no_flow_state,
    assert_one_screen,
    craft,
    flow_of,
    labels,
    said,
    say,
    tap,
    text_of,
    weather,
)


async def open_settings(h: Harness) -> None:
    await say(h, ADMIN, "/home")
    await tap(h, ADMIN, "Settings")
    assert "Settings" in text_of(h, ADMIN)


def store(h: Harness) -> Any:
    return h.world.services.store


async def test_settings_is_laid_out_as_sections(home: Harness) -> None:
    h = home
    await open_settings(h)
    found = [
        x for x in labels(h, ADMIN) if x not in ("🏠 Home", "📅 Today", "🌱 Add plant", "← Back")
    ]
    assert [x for x in found if not x.startswith("🔒")] == [
        "📍 City",
        "🕗 Times",
        "📆 Care days",
        "🌙 Quiet-week note",
        "👥 Members",
        "🌐 Language",
    ]  # no Pl@ntNet section without a key; the Language row sits below the sections
    registry = h.app.container.get(BotRegistry)
    assert isinstance(registry, BotRegistryImpl)
    keys = [e.key for e in registry.entries("settings_sections")]
    assert keys == ["city", "times", "care_days", "quiet_week", "plantnet", "members"]


async def test_a_care_round_inside_quiet_hours_is_refused_and_the_old_time_kept(
    home: Harness,
) -> None:
    h = home
    await open_settings(h)
    await tap(h, ADMIN, "Times")
    assert FROST_LINE in text_of(h, ADMIN)
    assert "Care round · 08:00" in " ".join(labels(h, ADMIN))
    await tap(h, ADMIN, "Care round")
    await tap(h, ADMIN, "23:00")
    said_now = said(h, ADMIN)
    assert "inside quiet hours (22:00 to 07:00)" in said_now and "I kept 08:00." in said_now
    assert store(h).settings.care_round_time == time(8, 0)
    await tap(h, ADMIN, "09:00")
    assert store(h).settings.care_round_time == time(9, 0)
    assert "Care round is now 09:00." in said(h, ADMIN)
    assert "Care round · 09:00" in " ".join(labels(h, ADMIN))


async def test_the_other_times_and_a_typed_time(home: Harness) -> None:
    h = home
    await open_settings(h)
    await tap(h, ADMIN, "Times")
    await tap(h, ADMIN, "Evening reminder")
    await tap(h, ADMIN, "Type a time")
    state, data = await flow_of(h, ADMIN)
    assert state == SetupFlow.time_text.state and data["time_key"] == "evening"
    await say(h, ADMIN, "soon")
    assert "Send a time like 07:30." in said(h, ADMIN)
    await say(h, ADMIN, "25:00")
    assert "Send a time like 07:30." in said(h, ADMIN)
    await say(h, ADMIN, "18:30")
    assert store(h).settings.evening_reminder_time == time(18, 30)
    await assert_no_flow_state(h, ADMIN)
    await tap(h, ADMIN, "Routine cut-off")
    await tap(h, ADMIN, "18:00")  # before the reminder at 18:30
    assert "must come before the routine cut-off (18:00)" in said(h, ADMIN)
    assert store(h).settings.routine_cutoff_time == time(20, 0)
    await tap(h, ADMIN, "Cancel")
    await tap(h, ADMIN, "Quiet hours start")
    await tap(h, ADMIN, "21:00")
    assert store(h).settings.quiet_hours_start == time(21, 0)


async def test_preferred_care_days_toggle(home: Harness) -> None:
    h = home
    await open_settings(h)
    await tap(h, ADMIN, "Care days")
    assert "Any day" in text_of(h, ADMIN)
    await tap(h, ADMIN, "Wed")
    await tap(h, ADMIN, "Sat")
    assert store(h).settings.preferred_care_days == (3, 6)
    assert "Wed, Sat" in text_of(h, ADMIN) and "✅ Wed" in labels(h, ADMIN)
    await tap(h, ADMIN, "✅ Wed")
    assert store(h).settings.preferred_care_days == (6,)


async def test_the_quiet_week_note_switch_is_household_wide(home: Harness) -> None:
    h = home
    await open_settings(h)
    await tap(h, ADMIN, "Quiet-week note")
    assert "<b>on</b>" in text_of(h, ADMIN)
    await tap(h, ADMIN, "Turn off")
    assert store(h).settings.quiet_week_note_on is False and "<b>off</b>" in text_of(h, ADMIN)


async def test_the_plantnet_switch_is_absent_without_a_key(home: Harness) -> None:
    h = home
    await open_settings(h)
    assert not any("Pl@ntNet" in x for x in labels(h, ADMIN))
    await craft(h, ADMIN, SwitchSet(which=Toggle.plantnet, on=True).pack())  # a crafted tap
    assert store(h).settings.plantnet_on is False
    assert "not available" in text_of(h, ADMIN)


async def test_the_plantnet_switch_starts_off_with_a_key(make_harness: Any) -> None:
    h: Harness = await make_harness(subpackages=FLOWS, plantnet_api_key=SecretStr("k"))
    assert store(h).settings.plantnet_on is False
    await open_settings(h)
    await tap(h, ADMIN, "Pl@ntNet")
    assert PLANTNET_LINE in text_of(h, ADMIN) and "<b>off</b>" in text_of(h, ADMIN)
    await tap(h, ADMIN, "Turn on")
    assert store(h).settings.plantnet_on is True
    assert "<b>on</b>" in text_of(h, ADMIN)


async def test_the_city_can_be_changed_and_cleared_in_settings(home: Harness) -> None:
    h = home
    await open_settings(h)
    assert f"City: {store(h).location.city}" in text_of(h, ADMIN)
    await tap(h, ADMIN, "City")
    await tap(h, ADMIN, "Change city")
    await add_city(h, city="Berlin")
    await tap(h, ADMIN, "Berlin, Connecticut, United States")
    await tap(h, ADMIN, "Yes, use it")
    assert store(h).location.region == "Connecticut"
    assert "City set to Berlin, Connecticut, United States." in said(h, ADMIN)
    await assert_no_flow_state(h, ADMIN)
    await tap(h, ADMIN, "Use no city")
    assert store(h).location is None
    assert "not available" in text_of(h, ADMIN)


async def test_city_search_problems_keep_waiting_and_cancel_leaves_nothing(home: Harness) -> None:
    h = home
    await open_settings(h)
    await tap(h, ADMIN, "City")
    await tap(h, ADMIN, "Change city")
    before = store(h).location
    weather(h).arrange.geocoder([])
    await say(h, ADMIN, "Nowhereville")
    assert "I could not find that place" in text_of(h, ADMIN)
    weather(h).arrange.geocoder(None)  # the service is down
    await say(h, ADMIN, "Berlin")
    assert "City search is not available right now" in said(h, ADMIN)
    state, _ = await flow_of(h, ADMIN)
    assert state == SetupFlow.city_text.state
    await tap(h, ADMIN, "Cancel")
    await assert_no_flow_state(h, ADMIN)
    assert "City" in text_of(h, ADMIN)
    assert_one_screen(h, ADMIN)
    assert store(h).location is before and before is not None


async def test_a_helper_cannot_reach_settings_even_by_a_crafted_callback(home: Harness) -> None:
    h = home
    await say(h, HELPER, "/home")
    assert "Settings" not in " ".join(labels(h, HELPER))
    before = store(h).settings
    for data in (
        "cgo:fs",
        "cgo:fst",
        TimeSet(key=TimeKey.care_round, hhmm="0900").pack(),
        DaySet(day=Weekday.mon, on=True).pack(),
    ):
        await craft(h, HELPER, data)
        assert PERMISSION_LINE in text_of(h, HELPER), data
    assert store(h).settings == before


async def test_cancel_in_the_time_and_city_prompts_leaves_no_state(home: Harness) -> None:
    h = home
    await open_settings(h)
    await tap(h, ADMIN, "Times")
    await tap(h, ADMIN, "Care round")
    await tap(h, ADMIN, "Type a time")
    await tap(h, ADMIN, "Cancel")
    await assert_no_flow_state(h, ADMIN)
    assert "Times" in text_of(h, ADMIN)
    assert_one_screen(h, ADMIN)


# -- a helper's crafted taps change nothing and show the refusal ----------------------------------


def snapshot(h: Harness) -> tuple[Any, ...]:
    st = store(h)
    return (
        st.settings,
        st.location,
        {k: v.model_copy() for k, v in st.members.items()},
        {k: (v.used_by, v.revoked) for k, v in st.invites.items()},
        dict(st.rooms),
    )


HELPER_TAPS = [
    SwitchSet(which=Toggle.quiet_week, on=False).pack(),
    CityClear().pack(),
    CityConfirm(key="5252_1341").pack(),
    CityEnter().pack(),
    TimeType(key=TimeKey.care_round).pack(),
    RoomNameType().pack(),
    OnbStep(step=Step.welcome).pack(),
    OnbStep(step=Step.members).pack(),
    "cgo:fsc",
    "cgo:fsp",
    "cgo:fsq",
    "cgo:fsd",
    "cgo:fo",
    "cgo:fm",
]


@pytest.mark.parametrize("data", HELPER_TAPS)
async def test_a_helpers_crafted_tap_changes_nothing_and_shows_the_refusal(
    home: Harness, data: str
) -> None:
    h = home
    await say(h, HELPER, "/home")
    before = snapshot(h)
    await craft(h, HELPER, data)
    assert PERMISSION_LINE in text_of(h, HELPER), data
    assert snapshot(h) == before
    await assert_no_flow_state(h, HELPER)
    storage = h.app.container.get(BotRuntime).storage
    assert await storage.read_record(HELPER, "onboarding") is None


async def test_a_helpers_crafted_plantnet_tap_is_refused_with_a_key(make_harness: Any) -> None:
    h: Harness = await make_harness(subpackages=FLOWS, plantnet_api_key=SecretStr("k"))
    await say(h, HELPER, "/home")
    await craft(h, HELPER, SwitchSet(which=Toggle.plantnet, on=True).pack())
    assert PERMISSION_LINE in text_of(h, HELPER)
    assert store(h).settings.plantnet_on is False


@pytest.mark.parametrize(
    "data", [CityEnter().pack(), TimeType(key=TimeKey.evening).pack(), RoomNameType().pack()]
)
async def test_a_helpers_crafted_entry_sets_no_flow_state_and_their_text_goes_on(
    home: Harness, data: str
) -> None:
    h = home
    await say(h, HELPER, "/home")
    await craft(h, HELPER, data)
    assert PERMISSION_LINE in text_of(h, HELPER)
    await assert_no_flow_state(h, HELPER)
    searches = [c for c in weather(h).calls if c[0] == "search"]
    await say(h, HELPER, "Berlin")
    assert [c for c in weather(h).calls if c[0] == "search"] == searches  # no Weather call
    assert text_of(h, HELPER).startswith(HOME_MARK)  # the normal text fallback: Home

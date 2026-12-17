"""QA round 7: a stale room-wizard button, and quiet hours that are off."""

from __future__ import annotations

from datetime import time

from plantnurse.bot.flows.rooms import Question, RoomPick
from plantnurse.domain.enums import Compass8, WindowSizePreset
from tests.bot.conftest import ADMIN, Harness
from tests.bot.flows.setup.conftest import (
    add_room,
    assert_no_flow_state,
    compass_label,
    craft,
    labels,
    said,
    tap,
    tap_exact,
    text_of,
)
from tests.bot.flows.setup.test_rooms import open_setup
from tests.bot.flows.setup.test_settings import open_settings, store


async def test_a_button_of_a_finished_wizard_changes_nothing_for_the_next_room(
    home: Harness,
) -> None:
    h = home
    await open_setup(h)
    await add_room(h, name="Living room", facing=Compass8.n, window="Small")
    await assert_no_flow_state(h, ADMIN)

    stale = RoomPick(question=Question.window, value=WindowSizePreset.small.value).pack()
    await craft(h, ADMIN, stale)  # an old tap of the finished wizard
    await assert_no_flow_state(h, ADMIN)  # nothing was kept for the next room

    await open_setup(h)
    await tap(h, ADMIN, "Office")
    await tap(h, ADMIN, "Indoor")
    await tap_exact(h, ADMIN, compass_label(Compass8.n))
    assert "Small" in labels(h, ADMIN)  # the window question is asked, not skipped
    assert "What is outside the window?" not in text_of(h, ADMIN)


async def test_quiet_hours_with_equal_bounds_are_shown_as_off(home: Harness) -> None:
    h = home
    st = store(h)
    st.settings = st.settings.model_copy(
        update={"quiet_hours_start": time(7, 0), "quiet_hours_end": time(7, 0)}
    )
    await open_settings(h)
    assert "Quiet hours off · routine cut-off 20:00" in said(h, ADMIN)
    assert "07:00 to 07:00" not in said(h, ADMIN)
    await tap(h, ADMIN, "Times")
    rows = [t for t in labels(h, ADMIN) if t.startswith("Quiet hours")]
    assert rows == ["Quiet hours start · 07:00 · off", "Quiet hours end · 07:00 · off"]


async def test_quiet_hours_with_different_bounds_are_unchanged(home: Harness) -> None:
    h = home
    await open_settings(h)
    assert "Quiet hours 22:00 to 07:00 · routine cut-off 20:00" in said(h, ADMIN)
    await tap(h, ADMIN, "Times")
    rows = [t for t in labels(h, ADMIN) if t.startswith("Quiet hours")]
    assert rows == ["Quiet hours start · 22:00", "Quiet hours end · 07:00"]

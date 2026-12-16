"""The core screens: Home, Plants, plant card, Rooms, Today (section 9, brief criteria)."""

from __future__ import annotations

import itertools
from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import LIGHT_MARK, LIGHT_WORD, SCORCH_MARK
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.engine import AdviceAlert
from plantnurse.domain.enums import Language, TaskKind, TaskOrigin
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import NewOccurrence
from tests.bot.conftest import ADMIN, HELPER, Harness
from tests.bot.framework import pkg_slots
from tests.bot.framework.test_navigation import PKG

SHEET = [*PKG, "tests.bot.framework.pkg_sheet"]


async def start(h: Harness, user: int = ADMIN) -> None:
    h.session.text(user, "/start")
    await h.pump()


async def test_home_counts_what_is_due_and_how_the_plants_are(harness: Harness) -> None:
    h = harness
    await start(h)
    text = h.screen(ADMIN).text
    assert "9 healthy" in text and "2 stressed" in text and "1 critical" in text
    assert "Nothing is due today" in text
    await h.make_due("fern")
    await h.make_due("aloe", days_late=2)
    await h.tap_and_pump(ADMIN, "Home")
    assert "Due today: 2" in h.screen(ADMIN).text
    assert [b.text for b in h.buttons(ADMIN)][:4] == [
        "📅 Today",
        "🪴 Plants",
        "🏠 Rooms",
        "📱 Open app",
    ]


async def test_home_shows_checklist_lines_from_a_package(make_harness: Any) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    await start(h)
    assert "Setup step missing: test" in h.screen(ADMIN).text


async def test_today_groups_by_room_annotates_and_lists_upcoming(make_harness: Any) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    await h.make_due("fern")
    await h.make_due("aloe", days_late=2)
    tomorrow = h.clock.now().astimezone(ZoneInfo("Europe/Berlin")).date() + timedelta(days=1)
    await h.world.services.tasks.create(  # not due today: it makes tomorrow the next care day
        SYSTEM,
        NewOccurrence(
            plant_id=PlantId(h.ids["monstera"]),
            kind=TaskKind.water,
            origin=TaskOrigin.recurrence,
            due_on=tomorrow,
            earliest_on=tomorrow,
            latest_on=tomorrow,
            idempotency_key="test:monstera:tomorrow",
        ),
    )
    await start(h)
    await h.tap_and_pump(ADMIN, "Today")
    text = h.screen(ADMIN).text
    assert "<b>Bedroom</b>" in text
    assert "Anna is on it" in text
    assert "overdue since" in text
    assert "<b>Upcoming</b>" in text and "Coming up" not in text
    assert "Next care day:" in text and "(estimate)" in text
    assert "Next care day: Wed 2 Dec · 1 plant (estimate)" in text  # tomorrow, and only Monstera
    labels = [b.text for b in h.buttons(ADMIN)]
    assert "Today tool" in labels


async def test_a_today_item_opens_the_plant_card_while_no_task_sheet_is_registered(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness()
    await h.make_due("fern")
    await start(h)
    await h.tap_and_pump(ADMIN, "Today")
    await h.tap_and_pump(ADMIN, "Fern")
    assert h.screen(ADMIN).text.startswith("🟡 <b>Fern</b>")
    await h.tap_and_pump(ADMIN, "Back")
    assert "Today" in h.screen(ADMIN).text


async def test_a_today_item_opens_the_registered_task_sheet(make_harness: Any) -> None:
    h: Harness = await make_harness(subpackages=SHEET)
    occ = await h.make_due("fern")
    await start(h)
    await h.tap_and_pump(ADMIN, "Today")
    await h.tap_and_pump(ADMIN, "Fern")
    assert h.screen(ADMIN).text == f"sheet for occurrence {occ.id}"


async def test_today_with_nothing_due_says_so_and_still_shows_upcoming(harness: Harness) -> None:
    h = harness
    await start(h)
    await h.tap_and_pump(ADMIN, "Today")
    assert "Nothing is due." in h.screen(ADMIN).text
    assert "No care day planned yet." in h.screen(ADMIN).text


async def test_the_plant_card_shows_species_place_status_and_marks_estimates(
    harness: Harness,
) -> None:
    h = harness
    await start(h)
    await h.tap_and_pump(ADMIN, "Plants")
    await h.tap_and_pump(ADMIN, "Fern")
    text = h.screen(ADMIN).text
    assert "<b>Fern</b>" in text
    assert "Nephrolepis exaltata (estimate)" in text
    assert "📍 Bedroom" in text
    assert "Status: stressed" in text
    assert "(estimate)" in text
    labels = [b.text for b in h.buttons(ADMIN)]
    assert "📱 Open in app" in labels and "← Back" in labels


async def test_the_card_opens_the_intake_question_once_when_the_screen_exists(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness(subpackages=SHEET)
    await start(h)
    await h.tap_and_pump(ADMIN, "Plants")
    await h.tap_and_pump(ADMIN, "Fern")
    assert h.screen(ADMIN).text.startswith("question ")
    await h.tap_and_pump(ADMIN, "Back")
    assert h.screen(ADMIN).text.startswith("🟡 <b>Fern</b>")
    await h.tap_and_pump(ADMIN, "Back")
    await h.tap_and_pump(ADMIN, "Fern")
    assert h.screen(ADMIN).text.startswith("🟡 <b>Fern</b>")


async def test_a_card_action_is_hidden_from_a_helper_when_it_is_admin_only(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    await start(h, HELPER)
    await h.tap_and_pump(HELPER, "Plants")
    await h.tap_and_pump(HELPER, "Fern")
    labels = [b.text for b in h.buttons(HELPER)]
    assert "Everyone action" in labels and "Archive (admin)" not in labels


async def test_plants_filters_needs_attention_and_by_room(harness: Harness) -> None:
    h = harness
    await start(h)
    await h.tap_and_pump(ADMIN, "Plants")
    await h.tap_and_pump(ADMIN, "Needs attention")
    labels = [b.text for b in h.buttons(ADMIN)]
    assert [x for x in labels if x[0] in "🟢🟡🔴"] == ["🔴 Calathea", "🟡 Fern", "🟡 Pelargonium"]
    await h.tap_and_pump(ADMIN, "By room")
    await h.tap_and_pump(ADMIN, "Bedroom")
    labels = [b.text for b in h.buttons(ADMIN)]
    assert [x for x in labels if x[0] in "🟢🟡🔴"] == [
        "🟢 Aloe",
        "🟡 Fern",
        "🟢 Plant 9",
        "🟢 Tradescantia",
    ]


@pytest.mark.parametrize(
    "count, pages",
    [(0, 1), (1, 1), (8, 1), (9, 2), (30, 4)],
)
async def test_plants_pages_hold_eight_and_the_row_shows_n_of_m(
    make_harness: Any, count: int, pages: int
) -> None:
    h: Harness = await make_harness(household=False)
    await h.add_plants([f"P{n:02d}" for n in range(count)])
    await start(h)
    await h.tap_and_pump(ADMIN, "Plants")
    plants = [b for b in h.buttons(ADMIN) if b.text.startswith(("🟢", "🟡", "🔴"))]
    assert len(plants) == min(count, 8)
    labels = [b.text for b in h.buttons(ADMIN)]
    if pages == 1:
        assert not any("/" in x for x in labels)
    else:
        assert f"1/{pages}" in labels and "Next →" in labels
        await h.tap_and_pump(ADMIN, "Next")
        assert f"2/{pages}" in [b.text for b in h.buttons(ADMIN)]
        assert "← Previous" in [b.text for b in h.buttons(ADMIN)]
        assert h.screen(ADMIN).text.count("\n") < 40


async def test_a_plant_name_with_markup_is_shown_escaped(make_harness: Any) -> None:
    h: Harness = await make_harness(household=False)
    await h.add_plants(["<b>x</b>"])
    await start(h)
    await h.tap_and_pump(ADMIN, "Plants")
    assert esc("<b>x</b>") in h.screen(ADMIN).text
    assert "<b>x</b>" not in h.screen(ADMIN).text.replace("<b>" + esc("<b>x</b>") + "</b>", "")


async def test_rooms_list_and_the_room_view(harness: Harness) -> None:
    h = harness
    await start(h)
    await h.tap_and_pump(ADMIN, "Rooms")
    text = h.screen(ADMIN).text
    assert "<b>Bedroom</b> · 4 plants" in text and "<b>Balcony</b> · 3 plants" in text
    await h.tap_and_pump(ADMIN, "Bedroom")
    text = h.screen(ADMIN).text
    assert "4 plants" in text and "window facing" in text
    assert "📱 Open in app" in [b.text for b in h.buttons(ADMIN)]
    await h.tap_and_pump(ADMIN, "Aloe")
    assert h.screen(ADMIN).text.startswith("🟢 <b>Aloe</b>")


async def test_a_today_annotation_is_plain_text_and_shown_literally(make_harness: Any) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    note = "<b>Anna</b> & co"
    pkg_slots.ANNOTATION[0] = note
    try:
        await h.make_due("fern")
        await start(h)
        await h.tap_and_pump(ADMIN, "Today")
    finally:
        pkg_slots.ANNOTATION[0] = "Anna is on it"
    text = h.screen(ADMIN).text
    assert f"↳ {esc(note)}" in text
    assert note not in text


async def open_fern_card(h: Harness) -> str:
    await start(h)
    await h.tap_and_pump(ADMIN, "Plants")
    await h.tap_and_pump(ADMIN, "Fern")
    return h.screen(ADMIN).text


async def test_the_card_light_line_shows_the_verdict_from_the_light_fake(harness: Harness) -> None:
    h = harness
    await h.arrange_light("fern")
    text = await open_fern_card(h)
    plant = await h.world.services.inventory.plant(PlantId(h.ids["fern"]))
    assert plant.species_key is not None
    profile = await h.ai.species.get(plant.species_key)
    assert profile is not None
    verdict = await h.light.light_verdict(plant.id, profile.light_class, profile.sun_tolerance)
    line = next(x for x in text.split("\n") if x.startswith("Light:"))
    assert line.endswith("(estimate)")
    assert LIGHT_WORD[verdict.band] in line and LIGHT_MARK[verdict.band] in line
    assert "Scorch risk" not in text


async def test_the_card_light_line_adds_the_scorch_flag(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = harness
    await h.arrange_light("fern")
    real = h.light.light_verdict

    async def scorching(*args: Any, **kwargs: Any) -> Any:
        return (await real(*args, **kwargs)).model_copy(update={"scorch_risk": True})

    monkeypatch.setattr(h.light, "light_verdict", scorching)
    text = await open_fern_card(h)
    assert f"{SCORCH_MARK} Scorch risk" in text


async def test_the_card_light_line_says_not_available_yet_without_light_data(
    harness: Harness,
) -> None:
    text = await open_fern_card(harness)  # the Light fake has no location or placement
    assert "Light: not available yet" in text


async def test_the_card_light_line_asks_for_the_species_when_there_is_no_profile(
    harness: Harness,
) -> None:
    h = harness
    await start(h)
    await h.tap_and_pump(ADMIN, "Plants")
    await h.tap_and_pump(ADMIN, "Plant 9")  # the canonical plant with no species
    assert "Light: needs the species" in h.screen(ADMIN).text


async def test_today_orders_same_room_tasks_the_same_whatever_order_they_arrive_in(
    harness: Harness,
) -> None:
    h = harness
    plants = await h.world.services.inventory.plants()
    room = next(  # three plants of one room
        r
        for r in {p.placement.room_id for p in plants if p.placement}
        if sum(1 for p in plants if p.placement and p.placement.room_id == r) >= 3
    )
    names = [p for p in plants if p.placement and p.placement.room_id == room][:3]
    keys = {p.nickname: next(k for k, v in h.ids.items() if v == int(p.id)) for p in names}
    for key in keys.values():
        await h.make_due(key, TaskKind.risk_fix)
    tasks = h.world.services.tasks
    real = tasks.due_on
    rendered: set[str] = set()
    for order in itertools.permutations(range(3)):

        async def shuffled(day: Any, *, include_overdue: bool = True, order: Any = order) -> Any:
            got = list(await real(day, include_overdue=include_overdue))
            return tuple(got[i] for i in order if i < len(got)) + tuple(got[3:])

        tasks.due_on = shuffled  # type: ignore[method-assign]
        await start(h)
        await h.tap_and_pump(ADMIN, "Today")
        rendered.add(h.screen(ADMIN).text)
    assert len(rendered) == 1
    text = rendered.pop()
    positions = [text.index(f"<b>{esc(n)}</b>") for n in sorted(keys, key=str.casefold)]
    assert positions == sorted(positions)


async def test_the_plant_card_shows_a_repeated_alert_once(harness: Harness) -> None:
    h = harness
    real = h.world.engine.guarded_advice
    line = "A plant in trouble has a care task two days overdue."

    async def twice(plant_id: Any, *, lang: Language = Language.en) -> Any:
        advice = await real(plant_id)
        alert = AdviceAlert(kind="urgent", summary=line)
        return advice.model_copy(update={"alerts": (alert, alert, *advice.alerts)})

    h.world.engine.guarded_advice = twice  # type: ignore[method-assign]
    await start(h)
    await h.tap_and_pump(ADMIN, "Plants")
    await h.tap_and_pump(ADMIN, "Fern")
    assert h.screen(ADMIN).text.count(line) == 1

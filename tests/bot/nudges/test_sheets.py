"""Action sheets: the responses of each task kind, what a tap records, the readings (brief criteria 8-11)."""

from __future__ import annotations

from collections import Counter
from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest

from plantnurse.domain.enums import CheckKind, ReadingLevel, Role, TaskKind, TaskResponse, TaskState
from plantnurse.domain.services import ReadingInput
from tests.bot.nudges.conftest import HELPER, Runner


def recorded(runner: Runner) -> tuple[Counter[str], int, int]:
    s = runner.world.services.store
    return (
        Counter(e.kind.value for e in s.care_entries.values() if e.voided_at is None),
        len(s.readings),
        len(s.growth),
    )


async def test_each_kind_records_exactly_what_it_says(runner: Runner) -> None:
    plan = [
        ("monstera", TaskKind.water, "Watered"),
        ("fern", TaskKind.check, "Still moist"),
        ("sansevieria", TaskKind.rotate, "Done"),
        ("aloe", TaskKind.pest_check, "Nothing found"),
        ("calathea", TaskKind.follow_up, "Better"),
        ("basil", TaskKind.photo_request, "Not now"),
    ]
    items = {}
    for plant, kind, label in plan:
        items[plant] = await runner.sheet(plant, kind)
        await runner.tap(HELPER, label)
    care, readings, growth = recorded(runner)
    assert care == Counter(
        water=1, rotate=1, pest_check=1
    )  # one watering, one rotation, one pest check
    assert readings == 1  # one reading
    assert growth == 0
    tasks = runner.world.services.tasks
    for item in items.values():
        assert (
            await tasks.get(item.occurrence_id)
        ).state is TaskState.done  # one observation, one photo answer


async def test_a_new_growth_observation_records_one_growth_entry(runner: Runner) -> None:
    await runner.sheet("calathea", TaskKind.follow_up)
    await runner.tap(HELPER, "New growth")
    assert recorded(runner)[2] == 1


@pytest.mark.parametrize(
    ("plant", "kind", "first"),
    [
        ("monstera", TaskKind.water, "Watered"),  # soil
        ("orchid", TaskKind.water, "Soaked and drained"),  # bark
        ("pothos_reservoir", TaskKind.refill, "Refilled"),  # reservoir
        ("tradescantia_water", TaskKind.water_change, "Water changed"),  # water culture
    ],
)
async def test_watering_sheets_per_medium_take_their_labels_from_the_care_advisor(
    runner: Runner, plant: str, kind: TaskKind, first: str
) -> None:
    await runner.sheet(plant, kind)
    labels = runner.labels(HELPER)
    assert any(first in label for label in labels)
    wording = await runner.world.advisor.check_wording(runner.plant(plant))
    if kind is not TaskKind.water_change:
        assert wording is not None
        expected = [a.not_yet_label for a in wording.answers if a.not_yet_label]
        assert expected
        for label in expected:
            assert label in labels
    else:
        assert not any(
            "Topped up" in label for label in labels
        )  # care-rules.md section 8: water_change is "done" only
    assert not any(label in ("Dry", "Wet") for label in labels)  # a watering sheet is not a check


async def test_not_yet_labels_equal_the_advisor_wording(runner: Runner) -> None:
    await runner.sheet("sansevieria")
    assert "Not yet: moist below" in runner.labels(HELPER)
    await runner.sheet("orchid")
    assert "Not yet: still heavy or green" in runner.labels(HELPER)


async def test_not_yet_still_moist_records_a_middle_reading_and_no_watering(runner: Runner) -> None:
    item = await runner.sheet("fern")
    await runner.tap(HELPER, "Not yet: still moist")
    care, _, _ = recorded(runner)
    assert care.get("water", 0) == 0
    reading = next(iter(runner.world.services.store.readings.values()))
    assert reading.level is not None and reading.level.value == "still_moist"
    occ = await runner.world.services.tasks.get(item.occurrence_id)
    assert occ.state is not TaskState.done
    # re-dating is the engine's reaction to the reading event, not the bot's: the bot only records the reading
    assert [e for e in runner.world.services.store.events if e.event_type == "reading_recorded"]


async def test_a_ready_reading_on_a_critical_plants_check_opens_a_watering_and_offers_watered(
    runner: Runner,
) -> None:
    await runner.sheet("calathea", TaskKind.check)
    await runner.tap(HELPER, "Dry")
    assert any("Watered" in label for label in runner.labels(HELPER)), runner.text(HELPER)
    assert recorded(runner)[0].get("water", 0) == 0
    await runner.tap(HELPER, "Watered")
    care, readings, _ = recorded(runner)
    assert care["water"] == 1 and readings == 1


async def test_snooze_is_absent_for_critical_items_and_follow_ups_and_present_for_a_rotation(
    runner: Runner,
) -> None:
    await runner.sheet("calathea", TaskKind.water)
    assert not any("Snooze" in label for label in runner.labels(HELPER))
    await runner.sheet("calathea", TaskKind.follow_up)
    assert not any("Snooze" in label for label in runner.labels(HELPER))
    item = await runner.sheet("monstera", TaskKind.rotate)
    assert any("Snooze" in label for label in runner.labels(HELPER))
    await runner.tap(HELPER, "Snooze")
    occ = await runner.world.services.tasks.get(item.occurrence_id)
    assert occ.state is TaskState.snoozed and occ.snoozed_until is not None


async def snooze_offered(runner: Runner, occurrence_id: int) -> bool:
    """Whether the Engine's snooze limit reaches tomorrow (the sheet offers Snooze only then)."""
    limit = await runner.world.engine.snooze_limit(occurrence_id)
    tomorrow = runner.h.clock.now().astimezone(ZoneInfo("Europe/Berlin")).date() + timedelta(days=1)
    return limit is not None and limit >= tomorrow


SNOOZE = "😴 Snooze to tomorrow"
BACK = "← Back to the list"
DONE = "✅ Done"


async def not_yet(runner: Runner, plant: str) -> list[str]:
    wording = await runner.world.advisor.check_wording(runner.plant(plant))
    assert wording is not None
    return [a.not_yet_label for a in wording.answers if a.not_yet_label]


async def test_every_sheet_shows_exactly_the_responses_of_its_row_in_the_table(
    runner: Runner,
) -> None:
    async def sheet(plant: str, kind: TaskKind) -> tuple[list[str], bool]:
        item = await runner.sheet(plant, kind)
        return runner.labels(HELPER), await snooze_offered(runner, item.occurrence_id)

    def with_snooze(labels: list[str], offered: bool) -> list[str]:
        return [*labels, *([SNOOZE] if offered else []), BACK]

    # waterings: soil, bark, reservoir; the claim comes last and "Not yet" labels are the advisor's
    got, snooze = await sheet("monstera", TaskKind.water)
    assert got == with_snooze(
        ["💧 Watered", *await not_yet(runner, "monstera"), "🙋 I'll water this"], snooze
    )
    got, snooze = await sheet("orchid", TaskKind.water)
    assert got == with_snooze(
        ["💧 Soaked and drained", *await not_yet(runner, "orchid"), "🙋 I'll water this"], snooze
    )
    got, snooze = await sheet("pothos_reservoir", TaskKind.refill)
    assert got == with_snooze(
        ["💧 Refilled", *await not_yet(runner, "pothos_reservoir"), "🙋 I'll do this"], snooze
    )
    # water culture: "Water changed" only
    got, snooze = await sheet("tradescantia_water", TaskKind.water_change)
    assert got == with_snooze(["🚰 Water changed"], snooze)
    # a check: the three readings of the advisor's wording, no snooze
    wording = await runner.world.advisor.check_wording(runner.plant("fern"))
    assert wording is not None
    got, snooze = await sheet("fern", TaskKind.check)
    assert got == [*(a.label for a in wording.answers), BACK]
    for kind in (TaskKind.rotate, TaskKind.clean_leaves, TaskKind.feed):
        got, snooze = await sheet("rosemary", kind)
        assert got == with_snooze([DONE], snooze)
    got, snooze = await sheet("aloe", TaskKind.pest_check)
    assert got == with_snooze(["Nothing found", "Found something"], snooze)
    got, snooze = await sheet("pelargonium", TaskKind.repot_check)
    assert got == with_snooze(["Nothing found", "Found something"], snooze)
    got, snooze = await sheet("calathea", TaskKind.follow_up)
    assert got == with_snooze(["Better", "Same", "Worse", "New growth", "Symptom gone"], snooze)
    assert not snooze
    got, snooze = await sheet("basil", TaskKind.photo_request)
    assert got == with_snooze(["📷 Send photo", "Not now"], snooze)


async def test_the_water_change_sheet_offers_no_top_up(runner: Runner) -> None:
    await runner.sheet("tradescantia_water", TaskKind.water_change)
    assert not any("Topped" in label for label in runner.labels(HELPER))
    await runner.tap(HELPER, "Water changed")
    assert recorded(runner)[0].get("refill", 0) == 0


async def test_an_observation_is_recorded_by_type(runner: Runner) -> None:
    item = await runner.sheet("calathea", TaskKind.follow_up)
    await runner.tap(HELPER, "Better")
    occ = await runner.world.services.tasks.get(item.occurrence_id)
    assert occ.response is TaskResponse.observed and occ.resolved_record is None
    assert recorded(runner) == (Counter(), 0, 0)
    item = await runner.sheet("basil", TaskKind.photo_request)
    await runner.tap(HELPER, "Not now")
    assert (
        await runner.world.services.tasks.get(item.occurrence_id)
    ).response is TaskResponse.not_now


async def test_a_reading_on_an_item_handled_meanwhile_is_still_recorded(runner: Runner) -> None:
    item = await runner.sheet("fern", TaskKind.check)
    await runner.world.services.care.record_reading(
        runner.actor("alex", Role.admin),
        item.plant_id,
        ReadingInput(check_kind=CheckKind.top_2cm, level=ReadingLevel.dry),
    )
    before = len(runner.world.services.store.readings)
    await runner.tap(HELPER, "Still moist", emit=False)
    assert len(runner.world.services.store.readings) == before + 1  # real care is never dropped
    assert "already handled this" in runner.text(HELPER) and "Alex" in runner.text(HELPER)

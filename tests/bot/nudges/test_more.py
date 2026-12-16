"""P5: a plant's items past the cap sit behind one More button (nudges.md section 3 rule 11, section 6 rule 4)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from plantnurse.bot.nudges.callbacks import NaMore
from plantnurse.bot.ui.constants import GONE_LINE
from plantnurse.bot.ui.text import MESSAGE_LIMIT, rendered_length
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import EstimateFlag, Language, Role, TaskKind, TaskOrigin, TaskState
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.nudges import (
    CareItem,
    CareMessageContent,
    EveningReminderContent,
    MoreLink,
    RoomGroup,
)
from plantnurse.domain.services import NewOccurrence, NewPlant
from tests.bot.nudges.conftest import ADMIN, HELPER, Runner

SHOWN = (TaskKind.water, TaskKind.check, TaskKind.rotate)
BEHIND = (TaskKind.clean_leaves, TaskKind.pest_check, TaskKind.repot_check)


async def more_content(
    runner: Runner, *, evening: bool = False
) -> tuple[Any, list[CareItem], list[CareItem]]:
    """One plant with three items shown and three behind its More button, built by hand."""
    shown = [await runner.item("monstera", k) for k in SHOWN]
    behind = [await runner.item("monstera", k) for k in BEHIND]
    group = RoomGroup(
        room_id=shown[0].room_id,
        items=tuple(shown),
        more=(MoreLink(plant_id=shown[0].plant_id, items=tuple(behind)),),
    )
    today = runner.world.services.store.today()
    content: Any = (
        EveningReminderContent(local_date=today, rooms=(group,))
        if evening
        else CareMessageContent(
            local_date=today, weather=None, trouble=(), rooms=(group,), photo_requests=()
        )
    )
    return content, shown, behind


async def sent(runner: Runner, *, evening: bool = False) -> tuple[list[CareItem], list[CareItem]]:
    content, shown, behind = await more_content(runner, evening=evening)
    await runner.create(content, ["alex", "anna"])
    await runner.release()
    return shown, behind


async def test_the_page_has_one_more_button_and_the_items_behind_it_are_not_numbered(
    runner: Runner,
) -> None:
    await sent(runner)
    text = runner.text(HELPER)
    assert "3 more" in text
    assert "3. " in text and "4. " not in text  # numbers stop at the cap
    assert [label for label in runner.labels(HELPER) if "More for" in label] == [
        "📋 More for Monstera (3)"
    ]
    assert len([label for label in runner.labels(HELPER) if label.endswith("🔄")]) <= 1


async def test_the_more_button_is_within_the_callback_limit(runner: Runner) -> None:
    await sent(runner)
    data = NaMore(plant_id=PlantId(2**31), act="open").pack()
    assert len(data.encode()) <= 64


async def test_the_evening_reminder_has_the_more_button_too(runner: Runner) -> None:
    await sent(runner, evening=True)
    assert any("More for Monstera (3)" in label for label in runner.labels(HELPER))


async def test_a_message_without_more_renders_as_before(runner: Runner) -> None:
    items = [await runner.item("monstera"), await runner.item("fern")]
    await runner.create(await runner.care_content(items), ["anna"])
    await runner.release()
    assert "More" not in runner.text(HELPER)
    assert not any("More for" in label for label in runner.labels(HELPER))


async def test_the_list_shows_the_items_behind_with_state_and_a_sheet_button_each(
    runner: Runner,
) -> None:
    _, behind = await sent(runner)
    await runner.tap(HELPER, "More for Monstera")
    text = runner.text(HELPER)
    assert "More for Monstera" in text
    assert text.count("<b>Monstera</b>") == 3 and "1. " not in text  # no numbers
    assert len([label for label in runner.labels(HELPER) if "Back" in label]) == 1
    sheets = [label for label in runner.labels(HELPER) if "Back" not in label]
    assert len(sheets) == 3
    await runner.tap(HELPER, "Back")
    assert "More for" not in runner.text(HELPER).split("\n")[0]
    assert any("More for Monstera (3)" in label for label in runner.labels(HELPER))
    assert behind  # the same three occurrences were pinned all along


async def test_completing_an_item_from_the_list_redraws_every_copy(runner: Runner) -> None:
    _, behind = await sent(runner)
    await runner.tap(HELPER, "More for Monstera")
    await runner.tap(ADMIN, "More for Monstera")  # both members are on their lists
    await runner.tap(HELPER, "Clean the leaves")
    await runner.tap(HELPER, "Done")
    for uid in (HELPER, ADMIN):
        text = runner.text(uid)
        assert "More for Monstera" in text.split("\n")[0]  # still on the list
        assert "done by Anna" in text
        assert "Clean the leaves" not in " ".join(runner.labels(uid))  # nothing left to open there
        assert any("Back" in label for label in runner.labels(uid))
    occ = await runner.world.services.tasks.get(behind[0].occurrence_id)
    assert occ.state is TaskState.done


async def test_a_member_on_the_page_sees_the_count_move_when_the_other_completes_from_the_list(
    runner: Runner,
) -> None:
    await sent(runner)
    await runner.tap(HELPER, "More for Monstera")
    await runner.tap(HELPER, "Clean the leaves")
    await runner.tap(HELPER, "Done")
    assert "2 more tasks (1 of 3 done)" in runner.text(ADMIN)  # the admin's page, never opened
    assert any("More for Monstera (2)" in label for label in runner.labels(ADMIN))


async def test_undo_from_the_list_opens_the_item_again(runner: Runner) -> None:
    _, behind = await sent(runner)
    await runner.tap(HELPER, "More for Monstera")
    await runner.tap(HELPER, "Clean the leaves")
    await runner.tap(HELPER, "Done")
    assert "↩ Undo clean the leaves" in runner.labels(HELPER)
    await runner.tap(HELPER, "Undo clean the leaves")
    text = runner.text(HELPER)
    assert "done by Anna" not in text and "More for Monstera" in text
    assert "🧽 Clean the leaves" in runner.labels(HELPER)
    occ = await runner.world.services.tasks.get(behind[0].occurrence_id)
    assert occ.state is TaskState.open


async def test_a_sheet_opened_from_the_list_goes_back_to_the_list(runner: Runner) -> None:
    await sent(runner)
    await runner.tap(HELPER, "More for Monstera")
    await runner.tap(HELPER, "Check for pests")
    assert "Check for pests" in runner.text(HELPER).split("\n")[0]  # the sheet
    assert "Back to the list" in " ".join(runner.labels(HELPER))
    await runner.tap(HELPER, "Back to the list")
    assert "More for Monstera" in runner.text(HELPER).split("\n")[0]
    assert len([label for label in runner.labels(HELPER) if "Check for pests" in label]) == 1
    await runner.tap(HELPER, "Back")
    assert any("More for Monstera (3)" in label for label in runner.labels(HELPER))


async def test_the_list_shows_exactly_the_pinned_occurrences(runner: Runner) -> None:
    shown, behind = await sent(runner)
    store = runner.world.nudges
    keep = {i.occurrence_id for i in shown} | {behind[0].occurrence_id, behind[2].occurrence_id}
    store.pages_rows = [  # this copy's page pinned only two of the link's three items
        p.model_copy(update={"occurrence_ids": tuple(o for o in p.occurrence_ids if o in keep)})
        for p in store.pages_rows
    ]
    await runner.tap(HELPER, "More for Monstera")  # the real handler, on that page
    labels = runner.labels(HELPER)
    assert "🧽 Clean the leaves" in labels and "🪴 Check the roots" in labels
    assert not any("Check for pests" in label for label in labels)
    assert runner.text(HELPER).count("<b>Monstera</b>") == 2


async def test_a_purged_plant_leaves_an_empty_list_with_back_not_an_error(runner: Runner) -> None:
    await sent(runner)
    await runner.tap(HELPER, "More for Monstera")
    await runner.world.services.inventory.purge(
        runner.actor("alex", Role.admin), runner.plant("monstera")
    )
    await runner.emit()
    await runner.tap(HELPER, "Check for pests")  # a button of the list that is stale now
    text = runner.text(HELPER)
    assert GONE_LINE in text and "More for this plant" in text  # nothing of it is left to list
    assert text.count("<b>Monstera</b>") == 0
    assert runner.labels(HELPER) == ["← Back"]
    await runner.tap(HELPER, "Back")
    assert "More for" not in " ".join(runner.labels(HELPER))
    assert "went wrong" not in runner.text(HELPER).lower()


async def make_occ(runner: Runner, plant: PlantId, kind: TaskKind, key: str) -> CareItem:
    today = runner.world.services.store.today()
    occ = await runner.world.services.tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=plant,
            kind=kind,
            origin=TaskOrigin.recurrence,
            due_on=today,
            earliest_on=today,
            latest_on=today,
            idempotency_key=key,
        ),
    )
    room = RoomId(runner.h.ids["living_room"])
    return CareItem(
        occurrence_id=occ.id,
        plant_id=plant,
        room_id=room,
        kind=kind,
        origin=TaskOrigin.recurrence,
        must_do=False,
        alert=False,
        care_state_revision=0,
    )


async def test_thirty_long_named_plants_with_more_buttons_page_within_both_limits(
    runner: Runner,
) -> None:
    inventory = runner.world.services.inventory
    admin = runner.actor("alex", Role.admin)
    room = RoomId(runner.h.ids["living_room"])
    shown: list[CareItem] = []
    links: list[MoreLink] = []
    for i in range(30):
        name = f"{i:02d}" + "🌿" * 31 + "x"
        plant = await inventory.create_plant(admin, NewPlant(room_id=room, nickname=name))
        shown.append(await make_occ(runner, plant.id, TaskKind.water, f"m:{i}:w"))
        behind = [await make_occ(runner, plant.id, k, f"m:{i}:{k.value}") for k in BEHIND[:2]]
        links.append(MoreLink(plant_id=plant.id, items=tuple(behind)))
    group = RoomGroup(room_id=room, items=tuple(shown), more=tuple(links))
    content = CareMessageContent(
        local_date=runner.world.services.store.today(),
        weather=None,
        trouble=(),
        rooms=(group,),
        photo_requests=(),
    )
    nudge = await runner.create(content, ["anna"])
    await runner.release()
    messages = [m for m in runner.h.session.messages(HELPER) if m.from_bot]
    assert len(messages) > 1
    pinned: set[int] = set()
    for page in await runner.world.nudges.pages(nudge.id):
        pinned |= set(page.occurrence_ids)
    for m in messages:
        assert rendered_length(m.text) <= MESSAGE_LIMIT
        assert sum(len(row) for row in m.rows) <= 100
    assert sum(1 for m in messages for row in m.rows for b in row if "More for" in b.text) == 30
    for link in links:  # every More link sits whole on one page, like an item
        assert {i.occurrence_id for i in link.items} <= pinned


async def test_today_leaves_out_an_early_decision_item_until_its_due_day(runner: Runner) -> None:
    h = runner.h
    today = runner.world.services.store.today()
    tasks = runner.world.services.tasks
    plant = runner.plant("monstera")
    early = await tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=plant,
            kind=TaskKind.water,
            origin=TaskOrigin.decision,
            due_on=today + timedelta(days=2),
            earliest_on=today,
            latest_on=today + timedelta(days=3),
            idempotency_key="p5:early",
        ),
    )
    assert early.id in [o.id for o in await tasks.due_on(today)]  # the service lists it
    h.session.text(HELPER, "/start")
    await h.pump()
    await h.tap_and_pump(HELPER, "Today")
    assert "Monstera" not in due_part(h.screen(HELPER).text)
    h.clock.advance(timedelta(days=2))
    h.session.text(HELPER, "/start")
    await h.pump()
    await h.tap_and_pump(HELPER, "Today")
    assert "Monstera" in due_part(h.screen(HELPER).text)


def due_part(text: str) -> str:
    """The due list of the Today screen, without the Upcoming part."""
    return text.split("Upcoming")[0]


# -- Home and Today count the same things ---------------------------------------------------------------
async def early_item(runner: Runner, plant_key: str, key: str) -> None:
    today = runner.world.services.store.today()
    await runner.world.services.tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=runner.plant(plant_key),
            kind=TaskKind.water,
            origin=TaskOrigin.decision,
            due_on=today + timedelta(days=2),
            earliest_on=today,
            latest_on=today + timedelta(days=3),
            idempotency_key=key,
        ),
    )


def today_rows(text: str) -> int:
    """The tasks listed on the Today screen (before Upcoming): one line each, "<mark> <task> · <b>plant</b>"."""
    return sum(1 for line in due_part(text).splitlines() if " · <b>" in line)


async def home_and_today(runner: Runner) -> tuple[str, int]:
    h = runner.h
    h.session.text(HELPER, "/start")
    await h.pump()
    home = h.screen(HELPER).text
    await h.tap_and_pump(HELPER, "Today")
    return home, today_rows(h.screen(HELPER).text)


def due_count(home: str) -> int:
    return int(home.split("Due today: ")[1].split("\n")[0]) if "Due today: " in home else 0


async def test_home_counts_an_early_decision_item_only_from_its_due_day(runner: Runner) -> None:
    await early_item(runner, "monstera", "p5:home-early")
    home, rows = await home_and_today(runner)
    assert "Nothing is due today." in home and rows == 0
    runner.h.clock.advance(timedelta(days=2))
    home, rows = await home_and_today(runner)
    assert "Due today: 1" in home and rows == 1


async def test_home_and_today_agree_when_a_plant_is_archived(runner: Runner) -> None:
    today = runner.world.services.store.today()
    tasks = runner.world.services.tasks
    await runner.item("monstera")
    await runner.item("fern")
    await early_item(runner, "aloe", "p5:agree-early")
    listed = list(await tasks.due_on(today))
    home, rows = await home_and_today(runner)
    assert due_count(home) == rows == 2
    await runner.world.services.inventory.archive(
        runner.actor("alex", Role.admin), runner.plant("monstera")
    )

    async def still_lists_everything(day: Any) -> Any:
        return listed  # a Tasks service that still returns the archived plant's open item

    tasks.due_on = still_lists_everything
    home, rows = await home_and_today(runner)
    assert due_count(home) == rows == 1


# -- one estimate label per line ----------------------------------------------------------------------------
async def test_a_watering_line_and_sheet_carry_one_estimate_label(runner: Runner) -> None:
    engine = runner.world.engine
    real = engine.guarded_advice

    async def worded(plant_id: Any, *, lang: Language = Language.en) -> Any:
        advice = await real(plant_id)
        return advice.model_copy(
            update={
                "technique": "About 400 to 650 ml (estimate), soak and drain.",
                "estimate_flags": (EstimateFlag.no_cycle_yet,),
            }
        )

    engine.guarded_advice = worded
    item = await runner.item("monstera")
    await runner.create(await runner.care_content([item]), ["anna"])
    await runner.release()
    line = next(x for x in runner.text(HELPER).splitlines() if "soak and drain" in x)
    assert line.count("(estimate)") == 1
    await runner.tap(HELPER, "1")
    sheet_line = next(x for x in runner.text(HELPER).splitlines() if "soak and drain" in x)
    assert sheet_line.count("(estimate)") == 1

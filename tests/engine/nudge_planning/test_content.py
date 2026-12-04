"""Care message and reminder content (nudges.md section 3): sections, walk order, soil-walk links."""

from __future__ import annotations

from datetime import date
from typing import Any, cast

from plantnurse.domain.enums import PlantStatus, TaskKind, TaskOrigin
from plantnurse.domain.nudges import CareItem, CareMessageContent, EveningReminderContent
from plantnurse.engine.nudge_planning.content import (
    Entry,
    care_message_content,
    evening_reminder_content,
    occurrence_plants,
    page_plant_ids,
)

DAY = date(2026, 12, 1)


def entry(
    n: int,
    kind: TaskKind = TaskKind.water,
    *,
    origin: TaskOrigin = TaskOrigin.decision,
    room: int | None = 1,
    status: PlantStatus = PlantStatus.healthy,
    outdoor: bool = False,
    plant: int | None = None,
) -> Entry:
    return Entry(
        item=CareItem(
            occurrence_id=cast(Any, n),
            plant_id=cast(Any, plant or n),
            room_id=cast(Any, room),
            kind=kind,
            origin=origin,
            must_do=False,
            alert=False,
            care_state_revision=0,
        ),
        status=status,
        outdoor=outdoor,
    )


def ids(group_items: Any) -> list[int]:
    return [int(i.occurrence_id) for i in group_items]


def test_trouble_holds_the_waterings_and_checks_of_plants_in_trouble_only() -> None:
    content = care_message_content(
        DAY,
        [
            entry(1, TaskKind.water, status=PlantStatus.critical),
            entry(2, TaskKind.check, status=PlantStatus.stressed),
            entry(
                3, TaskKind.rotate, status=PlantStatus.critical, plant=1
            ),  # a chore: any plant's place
            entry(4, TaskKind.water),
            entry(5, TaskKind.follow_up, status=PlantStatus.stressed, plant=2),
        ],
        weather=None,
        report=None,
    )
    assert [ids(g.items) for g in content.trouble] == [[1, 2, 5]]
    assert [ids(g.items) for g in content.rooms] == [[3, 4]]


def test_photo_requests_stand_apart_and_every_item_appears_exactly_once() -> None:
    entries = [
        entry(1, TaskKind.photo_request, status=PlantStatus.critical),
        entry(2, TaskKind.water),
        entry(3, TaskKind.photo_request),
    ]
    content = care_message_content(DAY, entries, weather=None, report=None)
    assert ids(content.photo_requests) == [1, 3]
    assert sorted(int(o) for o, _ in occurrence_plants(content)) == [1, 2, 3]


def test_first_checks_become_soil_walk_links_only_above_the_threshold() -> None:
    five = [
        entry(n, TaskKind.check, origin=TaskOrigin.first_check, room=n % 2 + 1) for n in range(1, 6)
    ]
    content = care_message_content(DAY, five, weather=None, report=None)
    assert content.soil_walks == () and sum(len(g.items) for g in content.rooms) == 5
    six = [*five, entry(6, TaskKind.check, origin=TaskOrigin.first_check, room=2)]
    content = care_message_content(DAY, six, weather=None, report=None)
    assert content.rooms == ()
    assert [
        (int(s.room_id or 0), [int(o) for o in s.occurrence_ids]) for s in content.soil_walks
    ] == [
        (1, [2, 4]),
        (2, [1, 3, 5, 6]),
    ]
    assert [[int(p) for p in s.plant_ids] for s in content.soil_walks] == [[2, 4], [1, 3, 5, 6]]


def test_a_first_check_of_a_plant_in_trouble_stays_in_trouble() -> None:
    entries = [
        entry(
            n,
            TaskKind.check,
            origin=TaskOrigin.first_check,
            status=PlantStatus.critical if n == 1 else PlantStatus.healthy,
        )
        for n in range(1, 8)
    ]
    content = care_message_content(DAY, entries, weather=None, report=None)
    assert ids(content.trouble[0].items) == [1]
    assert [len(s.occurrence_ids) for s in content.soil_walks] == [
        6
    ]  # six others: above the threshold


def test_walk_order_is_indoor_rooms_then_outdoor_then_unplaced_each_by_id() -> None:
    entries = [
        entry(1, room=None),
        entry(2, room=7, outdoor=True),
        entry(3, room=9),
        entry(4, room=2),
        entry(5, room=2, plant=1),
    ]
    content = care_message_content(DAY, entries, weather=None, report=None)
    assert [(g.room_id, ids(g.items)) for g in content.rooms] == [
        (2, [5, 4]),  # by plant ID, then occurrence ID
        (9, [3]),
        (7, [2]),
        (None, [1]),
    ]


def test_the_report_line_is_copied_and_the_content_round_trips() -> None:
    content = care_message_content(
        DAY,
        [entry(1)],
        weather=None,
        report=("2026-11", "Your monthly plant report is ready."),
    )
    assert (content.report_month, content.report_line) == (
        "2026-11",
        "Your monthly plant report is ready.",
    )
    assert CareMessageContent.model_validate(content.model_dump(mode="json")) == content
    assert care_message_content(DAY, [entry(1)], weather=None, report=None).report_line is None


def test_the_reminder_has_rooms_only_and_page_plants_follow_display_order() -> None:
    entries = [entry(2, status=PlantStatus.critical), entry(1, room=3)]
    reminder = evening_reminder_content(DAY, entries)
    assert isinstance(reminder, EveningReminderContent)
    assert [(g.room_id, ids(g.items)) for g in reminder.rooms] == [(1, [2]), (3, [1])]
    content = care_message_content(DAY, entries, weather=None, report=None)
    assert [
        int(p) for p in page_plant_ids(content, [cast(Any, 1), cast(Any, 2), cast(Any, 1)])
    ] == [1, 2]

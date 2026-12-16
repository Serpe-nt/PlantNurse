"""P4: the per-plant cap in a care message and an evening reminder (nudges.md section 3 rule 11)."""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any, cast

from plantnurse.domain.enums import PlantStatus, TaskKind, TaskOrigin
from plantnurse.domain.nudges import CareItem, CareMessageContent, MoreLink
from plantnurse.engine.nudge_planning.content import (
    Entry,
    care_message_content,
    evening_reminder_content,
    occurrence_plants,
)

DAY = date(2026, 12, 1)


def entry(
    n: int,
    kind: TaskKind,
    plant: int = 1,
    *,
    must_do: bool = False,
    latest: int = 0,
    origin: TaskOrigin = TaskOrigin.decision,
    status: PlantStatus = PlantStatus.healthy,
    room: int | None = 1,
) -> Entry:
    return Entry(
        item=CareItem(
            occurrence_id=cast(Any, n),
            plant_id=cast(Any, plant),
            room_id=cast(Any, room),
            kind=kind,
            origin=origin,
            must_do=must_do,
            alert=False,
            care_state_revision=0,
        ),
        status=status,
        outdoor=False,
        latest_on=DAY + timedelta(days=latest),
    )


def ids(items: tuple[CareItem, ...]) -> list[int]:
    return [int(i.occurrence_id) for i in items]


def more_of(content: CareMessageContent, plant: int) -> MoreLink | None:
    links = [m for g in content.rooms for m in g.more if int(m.plant_id) == plant]
    return links[0] if links else None


SEVEN = [  # one plant's seven items, ids in no helpful order
    entry(11, TaskKind.photo_request, origin=TaskOrigin.photo_request, latest=0),
    entry(12, TaskKind.risk_fix, origin=TaskOrigin.risk_fix, must_do=True, latest=0),
    entry(13, TaskKind.rotate, must_do=True, latest=3),
    entry(14, TaskKind.water, latest=5),
    entry(15, TaskKind.clean_leaves, latest=2),
    entry(16, TaskKind.pest_check, must_do=True, latest=1),
    entry(17, TaskKind.intake_question, origin=TaskOrigin.intake_question, latest=0),
]


def test_a_plant_shows_three_items_ranked_and_the_rest_wait_behind_one_more_link() -> None:
    content = care_message_content(DAY, SEVEN, weather=None, report=None)
    (group,) = content.rooms
    # rank 2 (water), rank 3 (must-do chores by latest day), rank 4 (clean leaves) and rank 5 last
    assert ids(group.items) == [13, 14, 16]  # shown in plant, then occurrence order
    (link,) = group.more
    assert int(link.plant_id) == 1
    assert ids(link.items) == [15, 11, 12, 17]  # rank 4, then rank 5 by latest day and ID
    assert content.photo_requests == () and content.trouble == ()


def test_every_item_is_named_exactly_once_and_the_lapse_view_leaves_the_hidden_ones_out() -> None:
    content = care_message_content(DAY, SEVEN, weather=None, report=None)
    named = [int(o) for o, _ in occurrence_plants(content)]
    assert sorted(named) == [11, 12, 13, 14, 15, 16, 17]
    shown = [int(o) for o, _ in occurrence_plants(content, shown_only=True)]
    assert sorted(shown) == [13, 14, 16]


def test_content_without_a_more_field_counts_every_item_as_shown() -> None:
    content = care_message_content(DAY, SEVEN[:3], weather=None, report=None)
    assert content.rooms[0].more == ()
    assert occurrence_plants(content, shown_only=True) == occurrence_plants(content)


def test_the_output_is_the_same_whatever_the_input_order() -> None:
    expected = care_message_content(DAY, SEVEN, weather=None, report=None)
    rng = random.Random(7)
    for _ in range(5):
        shuffled = SEVEN[:]
        rng.shuffle(shuffled)
        assert care_message_content(DAY, shuffled, weather=None, report=None) == expected


def test_trouble_items_rank_first_and_the_group_exists_when_everything_is_behind_more() -> None:
    sick = PlantStatus.stressed
    entries = [
        entry(1, TaskKind.water, status=sick, must_do=True),
        entry(2, TaskKind.check, status=sick, latest=1),
        entry(3, TaskKind.follow_up, status=sick, latest=2),
        entry(4, TaskKind.rescue_checkpoint, status=sick, latest=3),
        entry(5, TaskKind.rotate, status=sick, must_do=True),
    ]
    content = care_message_content(DAY, entries, weather=None, report=None)
    assert [ids(g.items) for g in content.trouble] == [[1, 2, 3]]
    (group,) = content.rooms  # no shown item in rooms, yet the group holds the More link
    assert group.items == () and ids(group.more[0].items) == [4, 5]


def test_each_plant_has_its_own_cap_and_its_own_room_group() -> None:
    entries = [
        *(entry(n, TaskKind.rotate, plant=1, latest=n, room=1) for n in range(1, 6)),
        *(entry(n, TaskKind.rotate, plant=2, latest=n, room=2) for n in range(11, 14)),
        *(entry(n, TaskKind.rotate, plant=3, latest=n, room=2) for n in range(21, 26)),
    ]
    content = care_message_content(DAY, entries, weather=None, report=None)
    assert [
        (g.room_id, len(g.items), [int(m.plant_id) for m in g.more]) for g in content.rooms
    ] == [
        (1, 3, [1]),
        (2, 6, [3]),
    ]
    assert ids(more_of(content, 1).items) == [4, 5]  # type: ignore[union-attr]
    assert more_of(content, 2) is None


def test_soil_walk_links_and_cadence_questions_are_outside_the_cap() -> None:
    firsts = [
        entry(n, TaskKind.check, plant=n, origin=TaskOrigin.first_check, room=1)
        for n in range(1, 7)  # six: above the soil-walk threshold
    ]
    four_more = [entry(n, TaskKind.rotate, plant=1, latest=n) for n in range(30, 33)]
    content = care_message_content(DAY, [*firsts, *four_more], weather=None, report=None)
    assert len(content.soil_walks) == 1 and 1 in [int(p) for p in content.soil_walks[0].plant_ids]
    assert ids(content.rooms[0].items) == [30, 31, 32]  # three more beside the walk link: no More
    assert content.rooms[0].more == ()


def test_the_photo_requests_count_toward_the_cap_and_the_last_rank_waits() -> None:
    entries = [
        entry(1, TaskKind.photo_request, origin=TaskOrigin.photo_request, latest=0),
        *(entry(n, TaskKind.rotate, latest=n, must_do=True) for n in (2, 3, 4)),
    ]
    content = care_message_content(DAY, entries, weather=None, report=None)
    assert content.photo_requests == () and ids(content.rooms[0].items) == [2, 3, 4]
    assert ids(content.rooms[0].more[0].items) == [1]


def test_an_evening_reminder_is_capped_the_same_way() -> None:
    entries = [entry(n, TaskKind.rotate, must_do=True, latest=n) for n in range(1, 6)]
    content = evening_reminder_content(DAY, entries)
    (group,) = content.rooms
    assert ids(group.items) == [1, 2, 3] and ids(group.more[0].items) == [4, 5]
    assert sorted(int(o) for o, _ in occurrence_plants(content)) == [1, 2, 3, 4, 5]
    assert sorted(int(o) for o, _ in occurrence_plants(content, shown_only=True)) == [1, 2, 3]

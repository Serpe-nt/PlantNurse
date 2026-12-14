"""Care-day back-off and ride-along items (care-rules.md 7.1; QA Q16 and Q17), as pure functions."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from plantnurse.domain.enums import TaskKind, TaskOrigin
from plantnurse.domain.ids import PlantId
from plantnurse.engine.care_windows import care_days
from tests.fakes import factories

BERLIN = ZoneInfo("Europe/Berlin")
MONDAY = date(2026, 12, 7)
HEALTHY = frozenset({PlantId(1)})


def offsets(days: tuple[date, ...]) -> list[int]:
    return [(d - MONDAY).days for d in days]


def test_a_healthy_plants_ignored_watering_makes_care_days_on_l_then_every_third_day() -> None:
    item = factories.occurrence(1, 1, due_on=MONDAY - timedelta(days=1))  # latest day: Monday
    result = care_days([item], (), MONDAY, 12, healthy_plants=HEALTHY)
    assert offsets(result) == [0, 1, 2, 5, 8, 11]


def test_stale_items_of_one_plant_or_several_share_one_phase() -> None:
    """Final QA round E1/N1 (probe_pure): staggered items never make every day a care day."""
    one = [
        factories.occurrence(i, 1, kind=TaskKind.rotate, due_on=MONDAY + timedelta(days=n - 1))
        for i, n in enumerate([0, 1, 2], start=1)
    ]
    # latest 0,1,2: own days 0-4, then one phase from the earliest start: 5, 8, 11
    assert offsets(care_days(one, (), MONDAY, 14, healthy_plants=HEALTHY)) == [
        0,
        1,
        2,
        3,
        4,
        5,
        8,
        11,
    ]
    chores = [
        factories.occurrence(i, 1, kind=TaskKind.rotate, due_on=MONDAY + timedelta(days=n - 1))
        for i, n in enumerate([3, 5, 8, 12, 13], start=1)
    ]  # five chores of one ignored plant, latest days 3, 5, 8, 12, 13
    # each chore has its three own days (3-15 together), then one phase from the earliest start (3 + 5, ...)
    assert offsets(care_days(chores, (), MONDAY, 40, healthy_plants=HEALTHY)) == [
        *range(3, 16),
        17,
        20,
        23,
        26,
        29,
        32,
        35,
        38,
    ]


def test_an_item_created_overdue_starts_on_its_creation_day() -> None:
    item = factories.occurrence(1, 1, due_on=MONDAY - timedelta(days=5)).model_copy(
        update={"created_at": datetime(2026, 12, 7, 9, 0, tzinfo=UTC)}
    )  # latest day four days back, created on Monday
    assert offsets(care_days([item], (), MONDAY, 10, healthy_plants=HEALTHY, zone=BERLIN)) == [
        0,
        1,
        2,
        5,
        8,
    ]


def test_an_intake_question_rides_along_and_never_makes_a_care_day() -> None:
    question = factories.occurrence(
        1, 1, kind=TaskKind.intake_question, origin=TaskOrigin.intake_question, due_on=MONDAY
    )
    assert care_days([question], (), MONDAY, 10) == ()
    assert care_days([question], (), MONDAY, 10, healthy_plants=HEALTHY) == ()


def test_a_plant_in_trouble_stays_daily_and_none_means_no_back_off() -> None:
    item = factories.occurrence(1, 1, due_on=MONDAY - timedelta(days=1))
    assert len(care_days([item], (), MONDAY, 12, healthy_plants=frozenset())) == 12
    assert len(care_days([item], (), MONDAY, 12)) == 12


def test_a_risk_photo_or_a_risk_fix_never_makes_a_care_day_alone() -> None:
    photo = factories.occurrence(
        1, 1, kind=TaskKind.photo_request, origin=TaskOrigin.photo_request, due_on=MONDAY
    ).model_copy(update={"source_ref": "risk_photo:1"})
    fix = factories.occurrence(2, 2, kind=TaskKind.risk_fix, due_on=MONDAY)
    assert care_days([photo, fix], (), MONDAY, 10) == ()
    assert care_days([photo, fix], (), MONDAY, 10, healthy_plants=HEALTHY) == ()


def test_a_risk_photo_beside_a_real_item_does_not_hide_that_items_day() -> None:
    photo = factories.occurrence(
        1, 1, kind=TaskKind.photo_request, origin=TaskOrigin.photo_request, due_on=MONDAY
    ).model_copy(update={"source_ref": "risk_photo:1"})
    water = factories.occurrence(2, 2, due_on=MONDAY + timedelta(days=2))
    assert offsets(care_days([photo, water], (), MONDAY, 6)) == [3, 4, 5]


def test_other_photo_requests_still_make_a_care_day() -> None:
    rescue = factories.occurrence(
        1, 1, kind=TaskKind.photo_request, origin=TaskOrigin.photo_request, due_on=MONDAY
    ).model_copy(update={"source_ref": "episode:7"})
    assert offsets(care_days([rescue], (), MONDAY, 3)) == [1, 2]

"""Care-day back-off and ride-along items (care-rules.md 7.1; QA Q16 and Q17), as pure functions."""

from __future__ import annotations

from datetime import date, timedelta

from plantnurse.domain.enums import TaskKind, TaskOrigin
from plantnurse.domain.ids import PlantId
from plantnurse.engine.care_windows import care_days
from tests.fakes import factories

MONDAY = date(2026, 12, 7)
HEALTHY = frozenset({PlantId(1)})


def offsets(days: tuple[date, ...]) -> list[int]:
    return [(d - MONDAY).days for d in days]


def test_a_healthy_plants_ignored_watering_makes_care_days_on_l_then_every_third_day() -> None:
    item = factories.occurrence(1, 1, due_on=MONDAY - timedelta(days=1))  # latest day: Monday
    result = care_days([item], (), MONDAY, 12, healthy_plants=HEALTHY)
    assert offsets(result) == [0, 1, 2, 5, 8, 11]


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

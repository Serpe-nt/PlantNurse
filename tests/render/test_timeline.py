"""Acceptance 9: the timeline draws household photos only; the window, ribbon and ticks."""

from __future__ import annotations

from datetime import timedelta
from itertools import pairwise

import pytest
from pydantic import ValidationError

from plantnurse.domain.enums import CareKind, LastWateringBand, PhotoSize, PlantStatus, StatusSource
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import PlantId
from plantnurse.domain.render import (
    ArtRef,
    CareTick,
    HealthTimelineInput,
    PhotoRef,
    PlaceholderRef,
    StatusMark,
    TimelinePhoto,
)
from plantnurse.domain.services import CareInput, UndoTarget
from plantnurse.render.timeline import build_health_timeline, status_segments
from tests.render import factories as f
from tests.render.conftest import World

ART = ArtRef(asset_id=1, key="species:fern", sha256="a" * 64)


@pytest.mark.parametrize("bad", [ART, PlaceholderRef(name="plant")])
def test_an_image_that_is_not_a_household_photo_is_rejected(bad: object) -> None:
    with pytest.raises(ValidationError):
        TimelinePhoto(on=f.TODAY, photo=bad)


def test_a_forged_timeline_input_is_still_refused_by_the_renderer() -> None:
    forged = TimelinePhoto.model_construct(on=f.TODAY, photo=ART)  # type: ignore[arg-type]
    data = HealthTimelineInput.model_construct(**{**f.timeline().__dict__, "photos": (forged,)})
    with pytest.raises(ValidationFailed) as caught:
        build_health_timeline(data)
    assert caught.value.field == "photos"


def test_the_status_ribbon_covers_the_window_and_clips_early_marks() -> None:
    day = f.TODAY
    data = f.timeline(
        initial_status=PlantStatus.healthy,
        status_changes=(
            StatusMark(
                on=day - timedelta(days=200), status=PlantStatus.critical
            ),  # before the window
            StatusMark(on=day - timedelta(days=30), status=PlantStatus.stressed),
            StatusMark(
                on=day - timedelta(days=30), status=PlantStatus.healthy
            ),  # same day: the later wins
        ),
    )
    segments = status_segments(data)
    assert segments[0][0] == data.start_on and segments[-1][1] == data.end_on
    # the early mark replaces the initial status on day one; of two same-day marks the later wins
    assert [s for _, _, s in segments] == [PlantStatus.critical, PlantStatus.healthy]
    assert segments[0][1] == day - timedelta(days=31)
    for (_, end, _), (start, _, _) in pairwise(segments):
        assert start == end + timedelta(days=1)


def test_ribbon_words_have_icons_and_a_legend() -> None:
    spec = build_health_timeline(
        f.timeline(
            status_changes=(
                StatusMark(on=f.TODAY - timedelta(days=40), status=PlantStatus.stressed),
            )
        )
    )
    assert {t.text for t in spec.texts if t.role == "status_legend"} == {
        "Healthy",
        "Stressed",
        "Critical",
    }
    assert {t.text for t in spec.texts if t.role == "ribbon_word"} == {"Healthy", "Stressed"}


def test_photos_are_drawn_in_order_with_their_dates() -> None:
    day = f.TODAY
    photos = tuple(
        TimelinePhoto(on=day - timedelta(days=d), photo=f.photo(n))
        for n, d in enumerate((60, 30, 1), 1)
    )
    spec = build_health_timeline(f.timeline(photos=photos))
    assert [t.text for t in spec.texts if t.role == "photo_date"] == ["2 Oct", "1 Nov", "30 Nov"]
    assert [s.ref.attachment_id for s in spec.slots if s.role == "thumb"] == [1, 2, 3]  # type: ignore[union-attr]
    assert all(isinstance(s.ref, PhotoRef) for s in spec.slots)


def test_care_ticks_are_one_row_per_kind_present() -> None:
    ticks = (
        CareTick(on=f.TODAY, kind=CareKind.water),
        CareTick(on=f.TODAY - timedelta(days=3), kind=CareKind.water),
        CareTick(on=f.TODAY, kind=CareKind.feed),
    )
    spec = build_health_timeline(f.timeline(care_ticks=ticks))
    assert [t.text for t in spec.texts if t.role == "care_label"] == ["Watered", "Fed"]
    assert len(spec.of_role("care_tick:water")) == 2 and len(spec.of_role("care_tick:feed")) == 1


# -- through the resolver ------------------------------------------------------------------------


async def timeline_input(world: World, plant_id: PlantId, days: int = 90) -> HealthTimelineInput:
    data = (await world.render._resolver.health_timeline(plant_id, days)).data
    assert isinstance(data, HealthTimelineInput)
    return data


async def test_the_window_is_the_days_ending_today_and_photos_are_household_only(
    world: World,
) -> None:
    pid = world.ids["monstera"]
    for n, days in enumerate((100, 80, 70, 60, 50, 40, 30, 20, 15, 10, 5, 2, 0)):
        await world.add_photo(pid, n, days_ago=days)
    data = await timeline_input(world, pid, 90)
    assert (data.start_on.isoformat(), data.end_on.isoformat()) == ("2026-09-03", "2026-12-01")
    assert len(data.photos) == 9
    assert [p.on for p in data.photos] == sorted(p.on for p in data.photos)
    assert all(
        isinstance(p.photo, PhotoRef) and p.photo.size is PhotoSize.thumbnail for p in data.photos
    )
    assert min(p.on for p in data.photos) >= data.start_on
    assert data.photos[-1].on == data.end_on  # the newest photo is kept
    short = await timeline_input(world, pid, 7)
    assert [p.on.isoformat() for p in short.photos] == ["2026-11-26", "2026-11-29", "2026-12-01"]
    assert (await timeline_input(world, pid, 1)).start_on == f.TODAY
    assert (await timeline_input(world, pid, 365)).start_on == f.TODAY - timedelta(days=364)


async def test_days_outside_one_to_365_are_refused(world: World) -> None:
    for days in (0, 366, -5):
        with pytest.raises(ValidationFailed) as caught:
            await world.render.health_timeline(world.ids["monstera"], days)
        assert caught.value.field == "days"


async def test_status_changes_and_care_ticks_come_from_health_and_care(world: World) -> None:
    pid = world.ids["pothos_reservoir"]  # healthy since load time
    await world.water(pid, 10)
    await world.water(pid, 3, CareKind.feed)
    await world.services.care.log_intake_watering(world.admin, pid, LastWateringBand.about_week)
    entry = await world.services.care.log_care(
        world.admin,
        pid,
        CareInput(kind=CareKind.mist),
    )
    await world.services.care.void(world.admin, UndoTarget(kind="care", id=entry.entry.id))
    data = await timeline_input(world, pid, 30)
    kinds = sorted(t.kind.value for t in data.care_ticks)
    assert kinds == ["feed", "water"]  # no intake entry, no voided entry
    assert [t.on for t in data.care_ticks] == sorted(t.on for t in data.care_ticks)
    original = world.clock.now()
    world.clock.set(original - timedelta(days=5))
    await world.services.health.set_status(
        world.admin, pid, PlantStatus.stressed, reason="t", source=StatusSource.admin
    )
    world.clock.set(original)
    data = await timeline_input(world, pid, 30)
    assert data.initial_status is PlantStatus.healthy
    assert [(m.on.isoformat(), m.status) for m in data.status_changes] == [
        ("2026-11-26", PlantStatus.stressed)
    ]

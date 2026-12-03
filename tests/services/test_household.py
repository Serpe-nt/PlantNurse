"""Household: settings, validation, location, time zone, stored UTC."""

from __future__ import annotations

from datetime import UTC, time
from decimal import Decimal

import pytest
from sqlalchemy import text

from plantnurse.domain.enums import RoomKind
from plantnurse.domain.errors import PermissionDenied, Refused
from plantnurse.domain.light_weather import GeocodeCandidate
from plantnurse.domain.services import NewPlant, RoomGeometry, SettingsUpdate
from tests.services.conftest import World

AUCKLAND = GeocodeCandidate(
    city="Auckland",
    region=None,
    country="New Zealand",
    country_code="NZ",
    latitude=-36.848,
    longitude=174.763,
    elevation_m=20.0,
    time_zone="Pacific/Auckland",
)


async def test_defaults_are_the_configured_ones(bare_world: World) -> None:
    s = await bare_world.household.settings()
    assert (s.care_round_time, s.evening_reminder_time) == (time(8, 0), time(19, 0))
    assert (s.quiet_hours_start, s.quiet_hours_end) == (time(22, 0), time(7, 0))
    assert (s.routine_cutoff_time, s.evaluation_time) == (time(20, 0), time(6, 0))
    assert s.preferred_care_days == () and s.quiet_week_note_on
    assert not s.plantnet_on and not s.art_on
    assert s.spend_soft_threshold_usd is None
    await bare_world.household.ensure_row()  # the row now exists, with the same values
    assert await bare_world.household.settings() == s
    assert await bare_world.household.time_zone() == "Europe/Berlin"  # the configured default
    assert await bare_world.household.location() is None


async def test_care_round_inside_quiet_hours_is_refused_and_the_old_value_kept(
    world: World,
) -> None:
    before = await world.household.settings()
    for bad in (time(23, 0), time(6, 30)):
        with pytest.raises(Refused) as err:
            await world.household.update_settings(world.admin, SettingsUpdate(care_round_time=bad))
        assert err.value.code == "care_round_in_quiet_hours"
    assert await world.household.settings() == before
    for ok in (time(7, 0), time(8, 0)):
        updated = await world.household.update_settings(
            world.admin, SettingsUpdate(care_round_time=ok)
        )
        assert updated.care_round_time == ok
    # the evaluation must stay earlier than the care round: 07:00 is fine with 06:00
    assert (await world.household.settings()).evaluation_time == time(6, 0)


async def test_reminder_after_the_cutoff_is_refused(world: World) -> None:
    with pytest.raises(Refused) as err:
        await world.household.update_settings(
            world.admin, SettingsUpdate(evening_reminder_time=time(20, 30))
        )
    assert err.value.code == "reminder_after_cutoff"
    with pytest.raises(Refused) as late:
        await world.household.update_settings(
            world.admin, SettingsUpdate(care_round_time=time(20, 30))
        )
    assert late.value.code == "care_round_after_cutoff"
    moved = await world.household.update_settings(
        world.admin,
        SettingsUpdate(routine_cutoff_time=time(21, 0), evening_reminder_time=time(20, 30)),
    )
    assert moved.evening_reminder_time == time(20, 30)  # the whole result is what counts


async def test_quiet_hours_may_span_midnight_or_not(world: World) -> None:
    daytime = await world.household.update_settings(
        world.admin,
        SettingsUpdate(
            quiet_hours_start=time(1, 0), quiet_hours_end=time(5, 0), evaluation_time=time(5, 30)
        ),
    )
    assert daytime.quiet_hours_end == time(5, 0)
    with pytest.raises(Refused) as err:
        await world.household.update_settings(
            world.admin, SettingsUpdate(care_round_time=time(3, 0))
        )
    assert err.value.code == "care_round_in_quiet_hours"


async def test_spend_threshold_is_off_by_default_admin_only_and_read_through_household(
    world: World,
) -> None:
    assert (await world.household.settings()).spend_soft_threshold_usd is None
    with pytest.raises(PermissionDenied):
        await world.household.update_settings(
            world.helper, SettingsUpdate(spend_soft_threshold_usd=Decimal("20"))
        )
    set_ = await world.household.update_settings(
        world.admin, SettingsUpdate(spend_soft_threshold_usd=Decimal("20.50"))
    )
    assert set_.spend_soft_threshold_usd == Decimal("20.50")
    assert (await world.household.settings()).spend_soft_threshold_usd == Decimal("20.50")
    with pytest.raises(Refused) as neg:
        await world.household.update_settings(
            world.admin, SettingsUpdate(spend_soft_threshold_usd=Decimal("-1"))
        )
    assert neg.value.code == "negative_threshold"
    cleared = await world.household.update_settings(
        world.admin, SettingsUpdate(spend_soft_threshold_usd=None)
    )
    assert cleared.spend_soft_threshold_usd is None


async def test_an_update_that_changes_nothing_writes_nothing(world: World) -> None:
    before_settings = await world.household.settings()
    before = await world.outbox_count()
    same = await world.household.update_settings(
        world.admin, SettingsUpdate(care_round_time=before_settings.care_round_time)
    )
    assert same == before_settings and await world.outbox_count() == before
    await world.household.update_settings(
        world.admin, SettingsUpdate(plantnet_on=True, preferred_care_days=(2, 5))
    )
    (event,) = await world.events("settings_changed")
    assert event.fields == ("plantnet_on", "preferred_care_days")
    assert event.revision == before_settings.revision + 1


async def test_location_replaces_the_old_one_and_sets_the_time_zone(world: World) -> None:
    old = await world.household.location()
    assert old is not None and old.city == "Berlin"
    new = await world.household.set_location(world.admin, AUCKLAND)
    assert new.id != old.id and (new.latitude, new.longitude) == (-36.85, 174.76)
    assert await world.household.time_zone() == "Pacific/Auckland"
    assert (await world.household.location()) == new
    bad = AUCKLAND.model_copy(update={"time_zone": "Mars/Olympus"})
    with pytest.raises(Exception, match="unknown"):
        await world.household.set_location(world.admin, bad)
    assert (await world.household.location()) == new


async def test_everything_is_stored_in_utc_whatever_the_household_zone(world: World) -> None:
    await world.household.set_location(world.admin, AUCKLAND)  # UTC+13 in December
    room = await world.inventory.create_room(
        world.admin,
        RoomGeometry(
            name="Hall", kind=RoomKind.indoor, width_m=3, depth_m=3, height_m=2.5, rotation_deg=0
        ),
    )
    plant = await world.inventory.create_plant(
        world.admin, NewPlant(room_id=room.id, nickname="Fig")
    )
    assert plant.added_at == world.clock.now() and plant.added_at.utcoffset() == UTC.utcoffset(None)
    assert plant.placement is not None and plant.placement.effective_from == world.clock.now()
    async with world.uow.session() as session:
        raw = (
            await session.execute(
                text("select added_at from plants where id = :i"), {"i": plant.id}
            )
        ).scalar_one()
    assert raw == "2026-12-01T05:00:00.000000Z"  # the instant, not Auckland's 18:00

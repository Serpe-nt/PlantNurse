"""Column types: UTC instants, local dates and times, canonical JSON, enums as text."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import StatementError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from plantnurse.db.models import services
from plantnurse.domain import enums as e

from . import rows
from .conftest import Add


async def test_naive_datetime_is_refused(add: Add) -> None:
    row = rows.user()
    row.joined_at = datetime(2026, 12, 2, 12, 0)  # noqa: DTZ001 - the point of the test
    with pytest.raises(StatementError, match="naive datetime refused"):
        await add(row)


async def test_aware_non_utc_is_stored_as_the_same_instant_in_utc(
    engine: AsyncEngine, add: Add
) -> None:
    oslo = timezone(timedelta(hours=1))
    local = datetime(2026, 12, 2, 13, 30, 15, 250000, tzinfo=oslo)
    row = rows.user()
    row.joined_at = local
    await add(row)
    async with AsyncSession(engine) as session:
        stored = (await session.execute(text("SELECT joined_at FROM users"))).scalar_one()
        back = await session.get(services.UserRow, row.id)
    assert stored == "2026-12-02T12:30:15.250000Z"
    assert back is not None
    assert back.joined_at == local
    assert back.joined_at.utcoffset() == timedelta(0)
    assert back.joined_at.tzinfo is UTC


async def test_local_date_and_time_roundtrip_and_refusals(engine: AsyncEngine, add: Add) -> None:
    await add(rows.household())
    async with AsyncSession(engine) as session:
        raw = (await session.execute(text("SELECT care_round_time FROM household"))).scalar_one()
        household = await session.get(services.HouseholdRow, 1)
    assert raw == "09:00"
    assert household is not None
    assert household.care_round_time == time(9, 0)
    assert household.preferred_care_days == [1, 2, 3, 4, 5, 6, 7]

    occurrence_date = rows.occurrence(1)
    occurrence_date.due_on = datetime(2026, 12, 2, tzinfo=UTC)  # a datetime is not a date here
    with pytest.raises(StatementError, match="not a datetime"):
        await add(occurrence_date)
    bad_time = rows.household(2)
    bad_time.care_round_time = time(9, 0, 30)
    with pytest.raises(StatementError, match="HH:MM"):
        await add(bad_time)


async def test_json_is_stored_as_canonical_text(engine: AsyncEngine, add: Add) -> None:
    user = rows.user()
    await add(user)
    plant = rows.plant(user.id)
    await add(plant)
    note = rows.decision(plant.id)
    note.extra_tasks = {"b": [1.0, -0.0], "a": "é"}
    await add(note)
    async with AsyncSession(engine) as session:
        raw = (await session.execute(text("SELECT extra_tasks FROM decisions"))).scalar_one()
        back = await session.get(type(note), note.id)
    assert raw == '{"a":"é","b":[1.0,0.0]}'
    assert back is not None
    assert back.extra_tasks == {"a": "é", "b": [1.0, 0.0]}


async def test_enum_is_stored_as_its_value_and_read_back_as_the_member(
    engine: AsyncEngine, add: Add
) -> None:
    row = rows.user(role=e.Role.helper)
    await add(row)
    async with AsyncSession(engine) as session:
        assert (await session.execute(text("SELECT role FROM users"))).scalar_one() == "helper"
        back = await session.get(services.UserRow, row.id)
    assert back is not None
    assert back.role is e.Role.helper


async def test_enum_refuses_an_unknown_value(add: Add) -> None:
    row = rows.user()
    row.role = "owner"  # type: ignore[assignment]
    with pytest.raises(StatementError, match="not a valid Role"):
        await add(row)

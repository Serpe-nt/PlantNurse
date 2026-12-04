"""Household: the one settings row, the one location, the time zone (services.md Household)."""

from __future__ import annotations

from datetime import UTC, datetime, time
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.config import HOUSEHOLD_DEFAULTS
from plantnurse.db.models.services import (
    HouseholdRow,
    InviteRow,
    LocationRow,
    PlantRow,
    RoomRow,
    UserRow,
)
from plantnurse.domain import events as ev
from plantnurse.domain.actor import Actor
from plantnurse.domain.errors import Refused, ValidationFailed
from plantnurse.domain.ids import LocationId
from plantnurse.domain.light_weather import GeocodeCandidate
from plantnurse.domain.services import HouseholdSettings, Location, SettingsUpdate, SetupStatus
from plantnurse.services.common.permissions import require_admin
from plantnurse.services.common.uow import Tx, UnitOfWork, scope_memo

_TIME_FIELDS = (
    "care_round_time",
    "evening_reminder_time",
    "quiet_hours_start",
    "quiet_hours_end",
    "routine_cutoff_time",
    "evaluation_time",
)
_BOOL_FIELDS = ("quiet_week_note_on", "plantnet_on", "art_on")
_VALUE_FIELDS = (*_TIME_FIELDS, "preferred_care_days", *_BOOL_FIELDS, "spend_soft_threshold_usd")


def in_quiet_hours(at: time, start: time, end: time) -> bool:
    """Quiet hours may span midnight; start == end means none."""
    if start == end:
        return False
    return start <= at < end if start < end else at >= start or at < end


def validate_settings(v: HouseholdSettings) -> None:
    """The whole result is checked, so a change cannot leave the settings inconsistent. The first
    failed rule raises Refused(code) and the old values stay."""
    start, end = v.quiet_hours_start, v.quiet_hours_end
    days = v.preferred_care_days
    checks: list[tuple[bool, str]] = [
        (in_quiet_hours(v.care_round_time, start, end), "care_round_in_quiet_hours"),
        (v.care_round_time >= v.routine_cutoff_time, "care_round_after_cutoff"),
        (in_quiet_hours(v.evening_reminder_time, start, end), "reminder_in_quiet_hours"),
        (v.evening_reminder_time >= v.routine_cutoff_time, "reminder_after_cutoff"),
        (in_quiet_hours(v.routine_cutoff_time, start, end), "cutoff_in_quiet_hours"),
        (v.evaluation_time >= v.care_round_time, "evaluation_not_before_care_round"),
        (
            any(not 1 <= d <= 7 for d in days) or list(days) != sorted(set(days)),
            "bad_weekday",
        ),
        (
            v.spend_soft_threshold_usd is not None and v.spend_soft_threshold_usd < 0,
            "negative_threshold",
        ),
    ]
    for failed, code in checks:
        if failed:
            raise Refused(code)


def _settings_of(row: HouseholdRow) -> HouseholdSettings:
    threshold = row.spend_soft_threshold_usd
    return HouseholdSettings(
        care_round_time=row.care_round_time,
        evening_reminder_time=row.evening_reminder_time,
        quiet_hours_start=row.quiet_hours_start,
        quiet_hours_end=row.quiet_hours_end,
        routine_cutoff_time=row.routine_cutoff_time,
        evaluation_time=row.evaluation_time,
        preferred_care_days=tuple(row.preferred_care_days),
        quiet_week_note_on=row.quiet_week_note_on,
        plantnet_on=row.plantnet_on,
        art_on=row.art_on,
        spend_soft_threshold_usd=None if threshold is None else Decimal(threshold),
        revision=row.revision,
    )


def _default_settings() -> HouseholdSettings:
    d = HOUSEHOLD_DEFAULTS
    return HouseholdSettings(
        care_round_time=d.care_round_time,
        evening_reminder_time=d.evening_reminder_time,
        quiet_hours_start=d.quiet_hours_start,
        quiet_hours_end=d.quiet_hours_end,
        routine_cutoff_time=d.routine_cutoff_time,
        evaluation_time=d.evaluation_time,
        preferred_care_days=d.preferred_care_days,
        quiet_week_note_on=d.quiet_week_note_on,
        plantnet_on=d.plantnet_on,
        art_on=d.art_on,
        spend_soft_threshold_usd=None
        if d.spend_soft_threshold_usd is None
        else Decimal(str(d.spend_soft_threshold_usd)),
        revision=1,
    )


def _location_of(row: LocationRow) -> Location:
    return Location(
        id=LocationId(row.id),
        city=row.city,
        region=row.region,
        country=row.country,
        latitude=row.latitude,
        longitude=row.longitude,
        elevation_m=row.elevation_m,
        time_zone=row.time_zone,
    )


class HouseholdService:
    def __init__(self, uow: UnitOfWork, default_time_zone: str) -> None:
        self._uow = uow
        self._default_zone = default_time_zone

    async def ensure_row(self) -> None:
        """Create the single household row if it is missing (startup; also on first write)."""
        async with self._uow.transaction() as tx:
            tx.no_event()
            await self._row(tx)

    async def _row(self, tx: Tx) -> HouseholdRow:
        row = await tx.session.get(HouseholdRow, 1)
        if row is None:
            d = _default_settings()
            row = HouseholdRow(
                id=1,
                care_round_time=d.care_round_time,
                evening_reminder_time=d.evening_reminder_time,
                quiet_hours_start=d.quiet_hours_start,
                quiet_hours_end=d.quiet_hours_end,
                routine_cutoff_time=d.routine_cutoff_time,
                evaluation_time=d.evaluation_time,
                preferred_care_days=list(d.preferred_care_days),
                quiet_week_note_on=d.quiet_week_note_on,
                plantnet_on=d.plantnet_on,
                art_on=d.art_on,
                spend_soft_threshold_usd=None,
                location_id=None,
                revision=1,
                updated_at=tx.now,
            )
            tx.session.add(row)
            await tx.session.flush()
        return row

    # -- settings --------------------------------------------------------------------------------

    async def settings(self) -> HouseholdSettings:
        async with self._uow.session() as session:
            row = await session.get(HouseholdRow, 1)
        return _default_settings() if row is None else _settings_of(row)

    async def update_settings(self, actor: Actor, update: SettingsUpdate) -> HouseholdSettings:
        require_admin(actor, "update_settings")
        async with self._uow.transaction() as tx:
            row = await self._row(tx)
            old = _settings_of(row)
            given = {name: getattr(update, name) for name in update.model_fields_set}
            for name, value in given.items():
                if value is None and name != "spend_soft_threshold_usd":
                    raise ValidationFailed(name, "required")
                if name in _TIME_FIELDS and (
                    value.tzinfo is not None or value.second or value.microsecond
                ):
                    raise ValidationFailed(name, "not_a_clock_time")
                if name == "spend_soft_threshold_usd" and value is not None:
                    try:
                        finite = Decimal(value).is_finite()
                    except InvalidOperation:
                        finite = False
                    if not finite:
                        raise ValidationFailed(name, "not_a_number")
            new = old.model_copy(update=given)
            validate_settings(new)
            changed = tuple(sorted(n for n in _VALUE_FIELDS if getattr(old, n) != getattr(new, n)))
            if not changed:
                tx.no_event()
                return old
            for n in changed:
                value = getattr(new, n)
                if n == "preferred_care_days":
                    value = list(value)
                elif n == "spend_soft_threshold_usd":
                    value = None if value is None else str(value)
                setattr(row, n, value)
            row.revision += 1
            row.updated_at = tx.now
            await tx.session.flush()
            await tx.emit(ev.SettingsChangedEvent, fields=changed, revision=row.revision)
            return _settings_of(row)

    # -- location --------------------------------------------------------------------------------

    async def location(self) -> Location | None:
        async def read() -> Location | None:
            async with self._uow.session() as session:
                return await self._location(session)

        return await scope_memo(self._uow.db, "household.location", read)

    async def _location(self, session: AsyncSession) -> Location | None:
        stmt = select(LocationRow).join(HouseholdRow, HouseholdRow.location_id == LocationRow.id)
        row = (await session.execute(stmt)).scalar_one_or_none()
        return None if row is None else _location_of(row)

    async def set_location(self, actor: Actor, candidate: GeocodeCandidate) -> Location:
        require_admin(actor, "set_location")
        if not candidate.city.strip():
            raise ValidationFailed("city", "empty")
        if not -90 <= candidate.latitude <= 90:
            raise ValidationFailed("latitude", "out_of_range")
        if not -180 <= candidate.longitude <= 180:
            raise ValidationFailed("longitude", "out_of_range")
        try:
            ZoneInfo(candidate.time_zone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValidationFailed("time_zone", "unknown") from None
        async with self._uow.transaction() as tx:
            household = await self._row(tx)
            previous = household.location_id
            row = LocationRow(
                city=candidate.city,
                region=candidate.region,
                country=candidate.country,
                latitude=round(candidate.latitude, 2),  # city level only
                longitude=round(candidate.longitude, 2),
                elevation_m=candidate.elevation_m,
                time_zone=candidate.time_zone,
                created_at=tx.now,
            )
            tx.session.add(row)
            await tx.session.flush()
            household.location_id = row.id
            household.updated_at = tx.now
            await tx.session.flush()
            await self._drop_location(tx, previous)
            await tx.emit(ev.LocationChangedEvent, location_id=row.id)
            return _location_of(row)

    async def clear_location(self, actor: Actor) -> None:
        require_admin(actor, "clear_location")
        async with self._uow.transaction() as tx:
            household = await self._row(tx)
            previous = household.location_id
            if previous is None:
                tx.no_event()
                return
            household.location_id = None
            household.updated_at = tx.now
            await tx.session.flush()
            await self._drop_location(tx, previous)
            await tx.emit(ev.LocationChangedEvent, location_id=None)

    @staticmethod
    async def _drop_location(tx: Tx, location_id: int | None) -> None:
        if location_id is not None:
            old = await tx.session.get(LocationRow, location_id)
            if old is not None:
                await tx.session.delete(old)
                await tx.session.flush()

    async def time_zone(self) -> str:
        location = await self.location()
        return location.time_zone if location is not None else self._default_zone

    # -- setup -----------------------------------------------------------------------------------

    async def setup_status(self) -> SetupStatus:
        now: datetime = self._uow.clock.now().astimezone(UTC)
        async with self._uow.session() as session:
            location = await self._location(session)
            rooms = await session.scalar(select(func.count()).select_from(RoomRow))
            plants = await session.scalar(
                select(func.count()).select_from(PlantRow).where(PlantRow.archived_at.is_(None))
            )
            members = await session.scalar(
                select(func.count()).select_from(UserRow).where(UserRow.removed_at.is_(None))
            )
            pending = await session.scalar(
                select(func.count())
                .select_from(InviteRow)
                .where(
                    InviteRow.used_at.is_(None),
                    InviteRow.revoked_at.is_(None),
                    InviteRow.expires_at > now,
                )
            )
        return SetupStatus(
            has_location=location is not None,
            has_room=bool(rooms),
            has_plant=bool(plants),
            member_count=members or 0,
            pending_invites=pending or 0,
        )

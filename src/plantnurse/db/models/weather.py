"""Tables owned by weather (domain.md section 7). Only the weather package touches them with SQL."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import LargeBinary, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from plantnurse.db.models.base import (
    CASCADE,
    SET_NULL,
    Base,
    fk,
)
from plantnurse.db.types import EnumText, JsonText
from plantnurse.domain import enums as e


class WeatherHourlyRow(Base):
    __tablename__ = "weather_hourly"

    location_id: Mapped[int] = fk("locations.id", CASCADE, primary_key=True)
    hour_end: Mapped[datetime] = mapped_column(primary_key=True)
    is_forecast: Mapped[bool]
    fetched_at: Mapped[datetime]
    direct_radiation: Mapped[float | None]  # W/m2, horizontal beam, mean over the preceding hour
    direct_normal_irradiance: Mapped[float | None]
    diffuse_radiation: Mapped[float | None]
    shortwave_radiation: Mapped[float | None]
    cloud_cover: Mapped[float | None]  # %
    temperature_c: Mapped[float | None]
    relative_humidity: Mapped[float | None]  # %
    precipitation_mm: Mapped[float | None]
    wind_speed_ms: Mapped[float | None]
    wind_gusts_ms: Mapped[float | None]
    snow_depth_m: Mapped[float | None]


class WeatherArchiveHourlyRow(Base):
    __tablename__ = "weather_archive_hourly"

    location_id: Mapped[int] = fk("locations.id", CASCADE, primary_key=True)
    hour_end: Mapped[datetime] = mapped_column(primary_key=True)
    beam_horizontal: Mapped[float]
    dni: Mapped[float]
    dhi: Mapped[float]
    ghi: Mapped[float]
    temperature_c: Mapped[float | None]
    snow_depth_m: Mapped[float | None]


class SunPositionRow(Base):
    __tablename__ = "sun_positions"

    location_id: Mapped[int] = fk("locations.id", CASCADE, primary_key=True)
    year: Mapped[int] = mapped_column(primary_key=True)
    scheme: Mapped[str] = mapped_column(primary_key=True)
    model_version: Mapped[str] = mapped_column(primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary)  # compressed azimuth, elevation, ETN arrays
    created_at: Mapped[datetime]


class LightTableRow(Base):
    __tablename__ = "light_tables"

    geometry_hash: Mapped[str] = mapped_column(primary_key=True)
    model_key: Mapped[str] = mapped_column(primary_key=True)
    plant_id: Mapped[int | None] = fk("plants.id", SET_NULL)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    built_at: Mapped[datetime]


class RoomLightTableRow(Base):
    __tablename__ = "room_light_tables"

    geometry_hash: Mapped[str] = mapped_column(primary_key=True)
    model_key: Mapped[str] = mapped_column(primary_key=True)
    room_id: Mapped[int | None] = fk("rooms.id", SET_NULL)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    built_at: Mapped[datetime]


class LightDailyRow(Base):
    __tablename__ = "light_daily"

    plant_id: Mapped[int] = fk("plants.id", CASCADE, primary_key=True)
    local_date: Mapped[date] = mapped_column(primary_key=True)
    dli_level: Mapped[float]
    dli_tilted: Mapped[float]
    beam: Mapped[float]
    sky: Mapped[float]
    ground: Mapped[float]
    reflected: Mapped[float]  # mol/m2/day components on the level plane
    direct_sun_hours: Mapped[float]
    peak_umol: Mapped[float]
    exceedance: Mapped[Any] = mapped_column(JsonText)  # hours above 300, 500 and 800 umol/m2/s
    geometry_hashes: Mapped[Any] = mapped_column(JsonText)
    model_key: Mapped[str]
    computed_at: Mapped[datetime]


class LightMonthlyRow(Base):
    __tablename__ = "light_monthly"

    geometry_hash: Mapped[str] = mapped_column(primary_key=True)
    location_id: Mapped[int] = fk("locations.id", CASCADE, primary_key=True)
    archive_revision: Mapped[int] = mapped_column(primary_key=True)  # newest complete UTC year held
    model_key: Mapped[str] = mapped_column(primary_key=True)
    months: Mapped[Any] = mapped_column(JsonText)  # 12 entries
    computed_at: Mapped[datetime]


class HeatmapRow(Base):
    __tablename__ = "heatmaps"
    __table_args__ = (UniqueConstraint("room_id", "key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    room_id: Mapped[int] = fk("rooms.id", CASCADE)
    key: Mapped[str]  # room geometry, plant positions, location, archive revision, model key
    state: Mapped[e.HeatmapState] = mapped_column(EnumText(e.HeatmapState))
    rerun_queued: Mapped[bool]
    result: Mapped[bytes | None] = mapped_column(LargeBinary)
    requested_at: Mapped[datetime]
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]

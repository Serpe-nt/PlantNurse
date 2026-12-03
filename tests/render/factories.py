"""Plain input DTOs for the pure layout tests: no database, no fakes."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from plantnurse.domain.enums import (
    CareKind,
    HeightSource,
    LightBand,
    LightClass,
    PhotoSize,
    PlantStatus,
    RoomKind,
    StandingRiskKind,
    Wall,
)
from plantnurse.domain.render import (
    ChartMonth,
    HealthTimelineInput,
    LastWatering,
    LightSummary,
    MapPlant,
    MapWindow,
    NextAction,
    PhotoRef,
    PlaceholderRef,
    PlantCardInput,
    RoomMapInput,
    SpeciesLabel,
    SunChartInput,
    SunPoint,
)

TODAY = date(2026, 12, 1)  # a Tuesday


def card(**kw: Any) -> PlantCardInput:
    base: dict[str, Any] = {
        "plant_id": 1,
        "nickname": "Fern",
        "species": SpeciesLabel(name="Nephrolepis exaltata", state="estimate"),
        "status": PlantStatus.healthy,
        "archived": False,
        "room_name": "Bedroom",
        "light": LightSummary(band=LightBand.good),
        "risks": (),
        "next_action": NextAction(action="water", amount_ml=250),
        "last_watering": LastWatering(on=date(2026, 11, 28), member_name="Anna", reported=False),
        "image": PlaceholderRef(name="plant"),
        "backdrop": None,
    }
    base.update(kw)
    return PlantCardInput(**base)


def room(**kw: Any) -> RoomMapInput:
    base: dict[str, Any] = {
        "room_id": 1,
        "name": "Living room",
        "kind": RoomKind.indoor,
        "width_m": 5.0,
        "depth_m": 4.0,
        "rotation_deg": 0.0,
        "windows": (),
        "plants": (),
        "local_date": TODAY,
        "sun_path": (),
        "sun_path_unavailable": None,
    }
    base.update(kw)
    return RoomMapInput(**base)


def window(wall: Wall = Wall.B, offset: float = 1.0, width: float = 1.2, wid: int = 1) -> MapWindow:
    return MapWindow(window_id=wid, wall=wall, offset_m=offset, width_m=width)


def plant(
    n: int,
    x: float | None = 1.0,
    y: float | None = 1.0,
    band: LightBand | None = LightBand.good,
    name: str | None = None,
    scorch: bool = False,
) -> MapPlant:
    return MapPlant(
        plant_id=n, nickname=name or f"Plant {n}", x_m=x, y_m=y, band=band, scorch=scorch
    )


def sun(*pairs: tuple[float, float]) -> tuple[SunPoint, ...]:
    return tuple(SunPoint(azimuth_deg=a, elevation_deg=e) for a, e in pairs)


def months(
    values: list[float], tilted: list[float] | None = None, hours: list[float] | None = None
) -> tuple[ChartMonth, ...]:
    tilted = tilted or values
    hours = hours or [3.0] * 12
    return tuple(
        ChartMonth(month=i + 1, dli_level=values[i], dli_tilted=tilted[i], sun_hours=hours[i])
        for i in range(12)
    )


MEDIUM_YEAR = [0.4, 0.8, 1.6, 2.4, 3.2, 3.8, 3.6, 3.0, 2.0, 1.2, 0.6, 0.3]


def chart(**kw: Any) -> SunChartInput:
    base: dict[str, Any] = {
        "plant_id": 1,
        "nickname": "Fern",
        "unavailable": None,
        "months": months(MEDIUM_YEAR, [v * 1.4 for v in MEDIUM_YEAR]),
        "light_class": LightClass.medium,
        "survival": 1.0,
        "good_growth": 3.0,
        "growing_season_months": (4, 5, 6, 7, 8, 9),
        "current_month": 12,
        "canopy_height_m": 1.2,
        "height_source": HeightSource.entered,
        "profile_reviewed": True,
    }
    base.update(kw)
    return SunChartInput(**base)


def photo(n: int) -> PhotoRef:
    return PhotoRef(attachment_id=n, size=PhotoSize.thumbnail, sha256=f"{n:064x}")


def timeline(**kw: Any) -> HealthTimelineInput:
    base: dict[str, Any] = {
        "plant_id": 1,
        "nickname": "Fern",
        "start_on": TODAY - timedelta(days=89),
        "end_on": TODAY,
        "initial_status": PlantStatus.healthy,
        "status_changes": (),
        "photos": (),
        "care_ticks": (),
    }
    base.update(kw)
    return HealthTimelineInput(**base)


ALL_RISKS = tuple(StandingRiskKind)
ALL_CARE = tuple(CareKind)

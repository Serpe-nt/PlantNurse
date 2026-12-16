"""Render: the four code-drawn images (docs/contracts/render.md).

Protocol, input DTOs and RENDER_SIZES. The implementation is plantnurse.render (T32); the cache key
constants (THEME_VERSION, RENDERER_VERSIONS, LIBRARY_VERSIONS) live in plantnurse.render.constants.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from plantnurse.domain.enums import (
    CareKind,
    DecisionAction,
    GrowingMedium,
    HeightSource,
    Language,
    LightBand,
    LightClass,
    PhotoSize,
    PlantStatus,
    RenderKind,
    RoomKind,
    StandingRiskKind,
    UnavailableReason,
    Wall,
)
from plantnurse.domain.ids import ArtAssetId, AssetKey, AttachmentId, PlantId, RoomId, WindowId

# (width, height) in pixels per image kind. Only plant_card is fixed; the rest are starting values.
RENDER_SIZES: Mapping[RenderKind, tuple[int, int]] = MappingProxyType(
    {
        RenderKind.plant_card: (1080, 1350),
        RenderKind.room_map: (1080, 1350),  # starting value
        RenderKind.sun_chart: (1080, 1080),  # starting value
        RenderKind.health_timeline: (1080, 1350),  # starting value
    }
)


class RenderResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str  # cache key: 64 lowercase hex characters
    kind: RenderKind
    path: Path  # absolute; DATA_DIR/render/<key[:2]>/<key>.png
    width: int  # pixels, equals RENDER_SIZES[kind]
    height: int
    telegram_file_id: str | None  # set once the bot uploaded this exact file


class Render(Protocol):
    async def plant_card(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> RenderResult: ...
    async def room_map(self, room_id: RoomId, *, lang: Language = Language.en) -> RenderResult: ...
    async def sun_chart(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> RenderResult: ...
    async def health_timeline(
        self, plant_id: PlantId, days: int = 90, *, lang: Language = Language.en
    ) -> RenderResult: ...
    async def set_file_id(self, key: str, file_id: str) -> None: ...
    async def forget_file_id(self, key: str) -> None: ...


# --- Input DTOs: what Render hashes and draws ----------------------------------------------------


class PhotoRef(BaseModel):  # a household photo; the only image type a timeline accepts
    model_config = ConfigDict(frozen=True)

    type: Literal["photo"] = "photo"
    attachment_id: AttachmentId
    size: PhotoSize  # which stored copy is drawn
    sha256: str  # hash of that copy (Photos.stored(...).sha256)


class ArtRef(BaseModel):  # an approved art asset (ArtLibrary.get)
    model_config = ConfigDict(frozen=True)

    type: Literal["art"] = "art"
    asset_id: ArtAssetId
    key: AssetKey
    sha256: str


class PlaceholderRef(BaseModel):  # a built-in flat-style placeholder of the theme
    model_config = ConfigDict(frozen=True)

    type: Literal["placeholder"] = "placeholder"
    name: str


CardImage = Annotated[PhotoRef | ArtRef | PlaceholderRef, Field(discriminator="type")]


class SpeciesLabel(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str | None  # display name; None when not identified
    state: Literal["confirmed", "estimate", "not_identified"]


class LightSummary(BaseModel):  # from Light.light_verdict
    model_config = ConfigDict(frozen=True)

    band: LightBand | None  # None when unavailable or no species profile
    scorch: bool = False  # LightVerdict.scorch_risk
    unavailable: UnavailableReason | None = None
    no_species: bool = False  # no species profile, so no thresholds and no verdict


class NextAction(BaseModel):  # from Engine.guarded_advice
    model_config = ConfigDict(frozen=True)

    action: DecisionAction
    amount_ml: int | None = None
    medium: GrowingMedium = GrowingMedium.unknown  # the plant's, for the check wording (QA round 6)


class LastWatering(BaseModel):  # from Care.last_watering(plant_id, include_intake=True)
    model_config = ConfigDict(frozen=True)

    on: date  # household-local date of happened_at
    member_name: str | None  # who watered; None when unknown or reported at intake
    reported: bool  # CareEntry.origin == intake (approximate)


class PlantCardInput(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    nickname: str
    species: SpeciesLabel
    status: PlantStatus
    archived: bool
    room_name: str | None  # None: no placement
    light: LightSummary
    risks: tuple[
        StandingRiskKind, ...
    ]  # all open risks, oldest first; drawn: three, then "+N more"
    next_action: NextAction | None  # None for archived plants
    last_watering: LastWatering | None
    image: CardImage
    backdrop: ArtRef | None


class MapWindow(BaseModel):
    model_config = ConfigDict(frozen=True)

    window_id: WindowId
    wall: Wall
    offset_m: float
    width_m: float


class MapPlant(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    nickname: str
    x_m: float | None  # None: room known, position not set
    y_m: float | None
    band: LightBand | None
    scorch: bool = False


class SunPoint(BaseModel):
    model_config = ConfigDict(frozen=True)

    azimuth_deg: float  # compass, clockwise from north
    elevation_deg: float  # > 0 only


class RoomMapInput(BaseModel):
    model_config = ConfigDict(frozen=True)

    room_id: RoomId
    name: str
    kind: RoomKind
    width_m: float
    depth_m: float
    rotation_deg: float
    windows: tuple[MapWindow, ...]  # ordered by window_id
    plants: tuple[MapPlant, ...]  # ordered by plant_id; non-archived plants placed in this room
    local_date: date  # date of the sun path
    sun_path: tuple[SunPoint, ...]  # Light.sun_path(local_date).samples; empty when unavailable
    sun_path_unavailable: UnavailableReason | None = None


class ChartMonth(BaseModel):  # one MonthLight of Light.monthly_profile, the drawn fields only
    model_config = ConfigDict(frozen=True)

    month: int  # 1-12
    dli_level: float  # mol/m²/day, level plane at canopy height
    dli_tilted: float  # mol/m²/day, tilted plane; extra information only
    sun_hours: float  # direct-sun hours per day


class SunChartInput(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    nickname: str
    unavailable: UnavailableReason | None = None  # set: draw the not-available card; months empty
    months: tuple[ChartMonth, ...]  # 12 entries, January first, or empty
    light_class: LightClass | None  # None: no species profile
    survival: float | None  # Light.thresholds(light_class).survival_min (level plane)
    good_growth: float | None  # .good_growth_min
    growing_season_months: tuple[int, ...]  # MonthlyProfile.brightest_months, ascending
    current_month: int
    canopy_height_m: float
    height_source: HeightSource
    profile_reviewed: bool | None  # SpeciesProfile.reviewed; None: no species profile


class StatusMark(BaseModel):
    model_config = ConfigDict(frozen=True)

    on: date
    status: PlantStatus


class TimelinePhoto(BaseModel):
    model_config = ConfigDict(frozen=True)

    on: date
    photo: PhotoRef  # household photos only, by type


class CareTick(BaseModel):
    model_config = ConfigDict(frozen=True)

    on: date
    kind: CareKind


class HealthTimelineInput(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    nickname: str
    start_on: date
    end_on: date
    initial_status: PlantStatus  # status at start_on
    status_changes: tuple[StatusMark, ...]  # ascending
    photos: tuple[TimelinePhoto, ...]  # at most TIMELINE_MAX_PHOTOS, ascending
    care_ticks: tuple[CareTick, ...]  # ascending by (on, kind)

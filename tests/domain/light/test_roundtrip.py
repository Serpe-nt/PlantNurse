"""JSON round trips of DTOs, unions included."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

from plantnurse.domain import art
from plantnurse.domain import light_weather as lw
from plantnurse.domain import render as rd
from plantnurse.domain.enums import (
    ArtKind,
    ArtState,
    CareKind,
    Compass8,
    DecisionAction,
    HeatmapSpotKind,
    HeightSource,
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
from plantnurse.domain.ids import (
    ArtAssetId,
    AssetKey,
    AttachmentId,
    LocationId,
    PlantId,
    RoomId,
    WindowId,
)

NOW = datetime(2026, 3, 20, 12, 0, tzinfo=UTC)
EXC = lw.ExceedanceHours(above_300=2.0, above_500=1.0, above_800=0.5)
THR = lw.ClassThresholds(
    light_class=LightClass.medium, survival_min=1.0, good_growth_min=3.0, very_bright_from=9.0
)
SPOT = lw.HeatmapSpot(
    kind=HeatmapSpotKind.sill,
    x_m=1.0,
    y_m=2.0,
    height_m=0.8,
    window_id=WindowId(3),
    window_facing=Compass8.e,
    window_distance_m=0.15,
    plant_id=None,
    months=tuple(
        lw.SpotMonth(month=m, dli_level=float(m), sun_hours=1.5, exceedance=EXC)
        for m in range(1, 13)
    ),
)
RESULT = lw.HeatmapResult(
    room_id=RoomId(1),
    key="k",
    archive_revision=2025,
    model_key="m",
    computed_at=NOW,
    grid_m=0.25,
    heights_m=(0.3, 0.8, 1.2),
    spots=(SPOT,),
)
PHOTO = rd.PhotoRef(attachment_id=AttachmentId(4), size=PhotoSize.px1568, sha256="ab" * 32)
ASSET = art.ArtAsset(
    asset_id=ArtAssetId(1),
    key=AssetKey("backdrop:1"),
    version=1,
    kind=ArtKind.card_backdrop,
    style_version="1",
    state=ArtState.pending,
    sha256="cd" * 32,
    cost_usd=Decimal("0.01"),
    telegram_file_id=None,
    created_at=NOW,
    decided_by=None,
    decided_at=None,
)
USAGE = art.ArtUsage(
    generated=1,
    cap=500,
    cost_usd=Decimal("0.01"),
    pending=1,
    missing=0,
    key_configured=True,
    art_on=True,
    generation_available=True,
    portrait_available=False,
)
MONTH = lw.MonthLight(
    month=1, dli_level=1.0, dli_tilted=2.0, sun_hours=3.0, exceedance=EXC, max_peak_umol=400.0
)

MODELS: list[BaseModel] = [
    lw.RoomFrame(width_m=4, depth_m=5, height_m=2.6, rotation_deg=137),
    lw.WindowSpan(
        start=(0, 1),
        end=(0, 2),
        outer_start=(-0.2, 1),
        outer_end=(-0.2, 2),
        z_bottom=0.8,
        z_top=2.2,
        outward_normal=(-1, 0),
        outward_azimuth_deg=270,
        facing=Compass8.w,
    ),
    lw.WeatherHour(
        hour_end=NOW,
        is_forecast=True,
        fetched_at=NOW,
        temperature_c=3.5,
        relative_humidity=None,
        precipitation_mm=0.0,
        cloud_cover=40,
        wind_speed_ms=2,
        wind_gusts_ms=5,
        snow_depth_m=None,
        direct_radiation=100,
        direct_normal_irradiance=300,
        diffuse_radiation=50,
        shortwave_radiation=150,
    ),
    lw.SyncResult(location_id=None, requested=False, hours_written=0, synced_at=None),
    lw.MonthlyProfile(
        plant_id=PlantId(1),
        months=(MONTH,) * 12,
        brightest_months=(4, 5, 6, 7, 8, 9),
        growing_season_dli=1.0,
        growing_season_tilted_dli=2.0,
        geometry_hash="g",
        location_id=LocationId(1),
        archive_revision=2025,
        archive_years=(2023, 2025),
        model_key="m",
        height_source=HeightSource.default,
        computed_at=NOW,
    ),
    lw.HeatmapReady(result=RESULT),
    lw.HeatmapComputing(previous=RESULT),
    lw.HeatmapNotAvailable(reason=UnavailableReason.not_computed),
    lw.SuitableSpots(
        room_id=RoomId(1),
        thresholds=THR,
        spots=(
            lw.RatedSpot(
                room_id=RoomId(1),
                spot=SPOT,
                growing_season_dli=4.0,
                band=LightBand.good,
                month_bands=(LightBand.good,) * 12,
                current_month_dli=3.0,
                suits=True,
                scorch_risk=None,
            ),
        ),
        stale=False,
    ),
    rd.RenderResult(
        key="a" * 64,
        kind=RenderKind.sun_chart,
        path=Path("/d/render/aa/x.png"),
        width=1080,
        height=1080,
        telegram_file_id=None,
    ),
    rd.PlantCardInput(
        plant_id=PlantId(1),
        nickname="Fern",
        species=rd.SpeciesLabel(name=None, state="not_identified"),
        status=PlantStatus.healthy,
        archived=False,
        room_name=None,
        light=rd.LightSummary(band=None, unavailable=UnavailableReason.no_location),
        risks=(StandingRiskKind.too_dark,),
        next_action=None,
        last_watering=rd.LastWatering(on=date(2026, 3, 1), member_name=None, reported=True),
        image=rd.ArtRef(asset_id=ArtAssetId(1), key=AssetKey("species:ficus"), sha256="e" * 64),
        backdrop=None,
    ),
    rd.PlantCardInput(
        plant_id=PlantId(2),
        nickname="Palm",
        species=rd.SpeciesLabel(name="Palm", state="estimate"),
        status=PlantStatus.stressed,
        archived=False,
        room_name="Hall",
        light=rd.LightSummary(band=LightBand.good, scorch=True),
        risks=(),
        next_action=rd.NextAction(action=DecisionAction.water, amount_ml=200),
        last_watering=None,
        image=rd.PlaceholderRef(name="plant"),
        backdrop=None,
    ),
    rd.HealthTimelineInput(
        plant_id=PlantId(1),
        nickname="Fern",
        start_on=date(2026, 1, 1),
        end_on=date(2026, 3, 31),
        initial_status=PlantStatus.healthy,
        status_changes=(rd.StatusMark(on=date(2026, 2, 1), status=PlantStatus.stressed),),
        photos=(rd.TimelinePhoto(on=date(2026, 2, 2), photo=PHOTO),),
        care_ticks=(rd.CareTick(on=date(2026, 2, 3), kind=CareKind.water),),
    ),
    rd.RoomMapInput(
        room_id=RoomId(1),
        name="Hall",
        kind=RoomKind.indoor,
        width_m=4,
        depth_m=5,
        rotation_deg=30,
        windows=(rd.MapWindow(window_id=WindowId(1), wall=Wall.C, offset_m=1, width_m=1.2),),
        plants=(rd.MapPlant(plant_id=PlantId(1), nickname="A", x_m=None, y_m=None, band=None),),
        local_date=date(2026, 3, 20),
        sun_path=(rd.SunPoint(azimuth_deg=90, elevation_deg=10),),
    ),
    ASSET,
    art.PendingArt(asset=ASSET, path=Path("/d/art/cd/x.png"), served_asset_id=None),
    art.GenerationReport(
        generated=(ASSET,),
        failed=(AssetKey("ui:empty.plants"),),
        stopped_at_cap=False,
        stopped_on_errors=False,
        usage=USAGE,
    ),
    art.ArtStoreReport(
        checked=1,
        problems=(
            art.ArtFileProblem(asset_id=ArtAssetId(1), key=AssetKey("avatar:1"), problem="missing"),
        ),
        ok=False,
    ),
]


@pytest.mark.parametrize("model", MODELS, ids=lambda m: type(m).__name__)
def test_json_round_trip(model: BaseModel) -> None:
    assert type(model).model_validate_json(model.model_dump_json()) == model


HEATMAPS = [m for m in MODELS if type(m).__name__.startswith("Heatmap")]
CARD_IMAGES: list[BaseModel] = [
    PHOTO,
    rd.ArtRef(asset_id=ArtAssetId(1), key=AssetKey("avatar:1"), sha256="y"),
    rd.PlaceholderRef(name="z"),
]


@pytest.mark.parametrize(
    ("adapter", "models"),
    [(TypeAdapter(lw.HeatmapView), HEATMAPS), (TypeAdapter(rd.CardImage), CARD_IMAGES)],
)
def test_discriminated_unions_pick_the_right_member(
    adapter: TypeAdapter[Any], models: list[Any]
) -> None:
    assert len(models) == 3
    for m in models:
        assert adapter.validate_json(m.model_dump_json()) == m
        assert type(adapter.validate_python(m.model_dump(mode="json"))) is type(m)


def test_timeline_accepts_household_photos_only() -> None:
    art_ref = rd.ArtRef(asset_id=ArtAssetId(1), key=AssetKey("avatar:1"), sha256="y").model_dump()
    with pytest.raises(ValidationError):
        rd.TimelinePhoto.model_validate({"on": date(2026, 1, 1), "photo": art_ref})

"""QA9 Q34 regressions of the Mini App backend (web-api.md 2.2, 10.8, 10.9, 10.12, 10.18)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from plantnurse.domain.enums import (
    HeightPreset,
    HeightSource,
    RoomKind,
    TaskKind,
    UrgentAlertKind,
    WallReflectance,
)
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import PlacementId, PlantId, RoomId
from plantnurse.domain.nudges import FrostPayload
from plantnurse.domain.services import Plant, Room
from plantnurse.web.app_routes import router
from plantnurse.web.geometry_models import RoomGeometryIn, geometry_from_request
from tests.web.screen_fixtures import Screens, make_screens, make_task

NOW = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
async def screens(web, fake_services, canonical_household) -> Screens:  # type: ignore[no-untyped-def]
    return await make_screens(web, fake_services, canonical_household)


# --- M076, M078: a room save and a 1.0.0 archived placement outside the room ---------------------


def _indoor_kind() -> RoomKind:
    return next(k for k in RoomKind if k is not RoomKind.outdoor)


def _room(width: float, depth: float = 2.0) -> Room:
    return cast(
        Room,
        SimpleNamespace(
            id=RoomId(1),
            name="Lounge",
            kind=_indoor_kind(),
            width_m=width,
            depth_m=depth,
            height_m=2.5,
            rotation_deg=0.0,
            wall_reflectance=WallReflectance.light,
            outdoor=None,
            windows=(),
            revision=3,
        ),
    )


def _body(room: Room, **changes: object) -> RoomGeometryIn:
    fields: dict[str, object] = {
        "name": "Front room",
        "kind": room.kind,
        "width_m": room.width_m,
        "depth_m": room.depth_m,
        "height_m": room.height_m,
        "rotation_deg": 0.0,
        "wall_reflectance": WallReflectance.light,
        "windows": (),
    }
    return RoomGeometryIn(**{**fields, **changes})


def _plant(x: float, *, archived: bool) -> Plant:
    placement = SimpleNamespace(
        id=PlacementId(9),
        plant_id=PlantId(7),
        room_id=RoomId(1),
        x_m=x,
        y_m=0.5,
        canopy_height_m=0.4,
        height_preset=HeightPreset.table,
        height_source=HeightSource.entered,
        canopy_width_m=None,
        window_id=None,
        spot_distance=None,
        spot_side=None,
        effective_from=NOW,
        recorded_at=NOW,
    )
    return cast(
        Plant,
        SimpleNamespace(
            id=PlantId(7),
            nickname="Old fern",
            placement=placement,
            archived_at=NOW if archived else None,
        ),
    )


def test_a_rename_is_not_refused_for_an_archived_placement_1_0_0_left_outside() -> None:
    # 1.0.0 shrank the room to 1.0 m; the archived plant still sits at x = 1.5 m
    stored = _room(width=1.0)
    geometry = geometry_from_request(stored, _body(stored), [_plant(1.5, archived=True)])
    assert geometry.name == "Front room"


def test_a_save_may_still_not_strand_an_archived_plant_that_is_inside_now() -> None:
    stored = _room(width=2.0)
    with pytest.raises(ValidationFailed) as refused:
        geometry_from_request(stored, _body(stored, width_m=1.0), [_plant(1.5, archived=True)])
    assert (refused.value.field, refused.value.reason) == ("room.width_m", "outside_floor")


def test_an_active_plant_outside_the_room_still_refuses_the_save() -> None:
    stored = _room(width=1.0)
    with pytest.raises(ValidationFailed) as refused:
        geometry_from_request(stored, _body(stored), [_plant(1.5, archived=False)])
    assert (refused.value.field, refused.value.reason) == ("room.width_m", "outside_floor")


# --- M077: an over-long /app/ path segment ---------------------------------------------------------


def _static_client(tmp_path: Path) -> TestClient:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!DOCTYPE html><html></html>", encoding="utf-8")
    (tmp_path / "data" / "assets").mkdir(parents=True)
    settings = SimpleNamespace(webapp_dist_dir=dist, webapp_dir=tmp_path / "data")
    app = FastAPI()
    app.include_router(router)
    app.state.web = SimpleNamespace(container=SimpleNamespace(settings=settings))
    return TestClient(app, raise_server_exceptions=False)


def test_an_overlong_root_segment_gets_the_spa_index(tmp_path: Path) -> None:
    response = _static_client(tmp_path).get("/app/" + "a" * 300 + ".js")
    assert response.status_code == 200
    assert response.text.startswith("<!DOCTYPE html>")


def test_an_overlong_asset_name_is_a_404(tmp_path: Path) -> None:
    response = _static_client(tmp_path).get("/app/assets/" + "b" * 300 + ".js")
    assert response.status_code == 404


# --- B029: a repeated Mini App snooze ---------------------------------------------------------------


async def test_a_repeated_snooze_after_a_lost_response_is_the_first_result(
    screens: Screens,
) -> None:
    water = await make_task(screens, "monstera", TaskKind.water)
    async with screens.session() as api:
        first = await api.ok(await api.post(f"/api/occurrences/{water}/snooze"))
        again = await api.post(f"/api/occurrences/{water}/snooze")
    assert again.status_code == 200, again.text
    item = next(i for i in again.json()["items"] if i["occurrence_id"] == water)
    assert item["state"] == "snoozed"
    assert item == next(i for i in first["items"] if i["occurrence_id"] == water)


async def test_a_snooze_refused_for_another_reason_stays_a_refusal(screens: Screens) -> None:
    occurrence = await make_task(screens, "fern", TaskKind.check)
    async with screens.session() as api:
        refused = await api.post(f"/api/occurrences/{occurrence}/snooze")
    assert refused.status_code == 409 and refused.json()["error"] == "not_allowed"


# --- B038: the plant detail of an archived plant lists no open alert ----------------------------------


async def test_plant_detail_of_an_archived_plant_lists_no_open_alert(screens: Screens) -> None:
    world, pid = screens.world, screens.ids["basil"]
    await world.urgent.raise_alert(
        "frost:basil",
        UrgentAlertKind.frost,
        (PlantId(pid),),
        FrostPayload(forecast_min_c=-2.0, species_min_c=None, first_cold_hour=world.clock.now()),
    )
    async with screens.session() as api:
        before = await api.ok(await api.get(f"/api/plants/{pid}"))
        await world.services.inventory.archive(await world.admin(), PlantId(pid))
        after = await api.ok(await api.get(f"/api/plants/{pid}"))
    assert len(before["alerts"]) == 1
    assert after["alerts"] == []

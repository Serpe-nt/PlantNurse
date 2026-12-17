"""QA8 regressions of the Mini App backend (web-api.md 10.8, 10.10, 10.11, 11.3, 12.3)."""

from __future__ import annotations

import pytest

from plantnurse.domain.enums import CareKind, TaskKind, UrgentAlertKind
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.nudges import FrostPayload
from plantnurse.domain.services import PlacementInput
from tests.fakes.household import HouseholdIds
from tests.fakes.plugin_core import FakeWorld
from tests.web.conftest import Web
from tests.web.room_fixtures import admin_api, helper_api, save_in, spot_in
from tests.web.screen_fixtures import Screens, make_screens, make_task


@pytest.fixture
async def screens(web: Web, fake_services: FakeWorld, canonical_household: HouseholdIds) -> Screens:
    return await make_screens(web, fake_services, canonical_household)


async def test_a_helper_outdoor_put_is_refused_before_validation_and_lookup(
    web: Web, canonical_household: HouseholdIds
) -> None:
    ids = canonical_household
    await web.helper()
    app = web.build()
    async with web.client(app) as http:
        helper = helper_api(web, http)
        read = await helper.get(f"/api/plants/{ids['basil']}/outdoor")
        spot = read.json()
        unchanged = await helper.put(f"/api/plants/{ids['basil']}/outdoor", spot_in(spot))
        bad = await helper.put(
            f"/api/plants/{ids['basil']}/outdoor", spot_in(spot, distance_m=-1.0)
        )
        unknown = await helper.put("/api/plants/999999/outdoor", spot_in(spot))
    for refused in (unchanged, bad, unknown):
        assert refused.status_code == 403, refused.text
        assert refused.json()["error"] == "permission_denied"


async def test_saving_the_shown_distance_places_a_plant_without_a_position(
    web: Web, canonical_household: HouseholdIds, fake_services: FakeWorld
) -> None:
    ids = canonical_household
    inventory = fake_services.services.inventory
    await inventory.place(
        await web.admin(),
        PlantId(ids["basil"]),
        PlacementInput(room_id=RoomId(ids["balcony"]), x_m=None, y_m=None),
    )
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        before = await api.spot(ids["basil"])
        saved = await api.put(f"/api/plants/{ids['basil']}/outdoor", spot_in(before))
    assert saved.status_code == 200, saved.text
    placed = (await inventory.plant(PlantId(ids["basil"]))).placement
    assert placed is not None and placed.x_m is not None
    assert placed.y_m == before["distance_m"]


async def test_a_room_shrink_cannot_strand_an_archived_plant_outside_the_room(
    web: Web, canonical_household: HouseholdIds, fake_services: FakeWorld
) -> None:
    ids = canonical_household
    inventory = fake_services.services.inventory
    admin = await web.admin()
    pid = PlantId(ids["basil"])
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        room = await api.room(ids["balcony"])
        placed = (await inventory.plant(pid)).placement
        assert placed is not None and placed.y_m is not None
        for plant in await inventory.plants(room_id=RoomId(ids["balcony"])):
            await inventory.archive(admin, plant.id)  # no active plant is left to object
        shrunk = await api.put(
            f"/api/rooms/{ids['balcony']}",
            save_in(room, depth_m=placed.y_m / 2, windows=[]),
        )
    assert shrunk.status_code == 422, shrunk.text
    assert shrunk.json()["field"] == "room.depth_m"


async def test_quick_water_of_a_water_culture_plant_is_a_water_change(screens: Screens) -> None:
    change = await make_task(screens, "tradescantia_water", TaskKind.water_change)
    pid = screens.ids["tradescantia_water"]
    async with screens.session() as api:
        logged = await api.ok(
            await api.post(
                f"/api/plants/{pid}/care", {"kind": "water", "operation_id": "web:qa8-water"}
            )
        )
    assert change in logged["resolved_occurrence_ids"]
    entries = await screens.world.services.care.entries(PlantId(pid), limit=1)
    assert entries[0].kind is CareKind.water_change


async def test_the_dashboard_hides_the_alert_of_an_archived_plant(screens: Screens) -> None:
    world, ids = screens.world, screens.ids
    for key, plant in (("frost:basil", "basil"), ("frost:rosemary", "rosemary")):
        await world.urgent.raise_alert(
            key,
            UrgentAlertKind.frost,
            (PlantId(ids[plant]),),
            FrostPayload(
                forecast_min_c=-2.0, species_min_c=None, first_cold_hour=world.clock.now()
            ),
        )
    await world.services.inventory.archive(await world.admin(), PlantId(ids["basil"]))
    async with screens.session() as api:
        body = await api.ok(await api.get("/api/dashboard"))
    assert [a["plant"]["nickname"] for a in body["alerts"]] == ["Rosemary"]

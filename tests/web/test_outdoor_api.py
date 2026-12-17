from __future__ import annotations

from datetime import timedelta

from plantnurse.app import App
from plantnurse.domain.enums import HeightSource
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.services import NewPlant
from tests.fakes.household import HouseholdIds
from tests.fakes.plugin_core import FakeWorld
from tests.web.conftest import Web
from tests.web.room_fixtures import Json, admin_api, helper_api, spot_in


async def test_the_spot_reads_the_shared_answers_and_the_plants_placement(
    web: Web, canonical_household: HouseholdIds
) -> None:
    ids = canonical_household
    app = web.build()
    async with web.client(app) as http:
        spot = await admin_api(web, http).spot(ids["basil"])
    assert spot["plant_id"] == ids["basil"] and spot["room_id"] == ids["balcony"]
    assert spot["room_name"] == "Balcony"
    assert spot["facing_deg"] == 270.0
    assert (spot["distance_m"], spot["canopy_height_m"], spot["height_is_estimate"]) == (
        0.5,
        0.4,
        False,
    )
    assert (spot["slab_above"], spot["slab_height_m"], spot["slab_depth_m"]) == (True, 2.5, 1.5)
    assert (spot["railing"], spot["railing_height_m"], spot["railing_distance_m"]) == (
        "glass",
        1.0,
        1.5,
    )
    assert [p["nickname"] for p in spot["shared_with"]] == ["Pelargonium", "Rosemary"]
    assert "transmittance" not in str(spot).lower()  # the form shows the type, never a number


async def test_the_spot_round_trips_facing_distance_slab_and_railing(
    web: Web, canonical_household: HouseholdIds, fake_services: FakeWorld
) -> None:
    ids = canonical_household
    inventory = fake_services.services.inventory
    placements = len(await inventory.placements(PlantId(ids["basil"])))
    web.clock.advance(timedelta(hours=1))
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        before = await api.spot(ids["basil"])
        saved = await api.put(
            f"/api/plants/{ids['basil']}/outdoor",
            spot_in(
                before,
                facing_deg=135.5,
                distance_m=0.7004,
                canopy_height_m=0.65,
                slab_above=False,
                slab_height_m=None,
                slab_depth_m=None,
                railing="open",
                railing_height_m=1.1,
                railing_distance_m=1.0,
            ),
        )
        after = await api.spot(ids["basil"])
    assert saved.status_code == 200, saved.text
    assert saved.json() == after
    assert after["room_revision"] == before["room_revision"] + 1
    assert (after["facing_deg"], after["distance_m"], after["canopy_height_m"]) == (
        135.5,
        0.7,
        0.65,
    )
    assert after["slab_above"] is False
    assert (after["railing"], after["railing_height_m"], after["railing_distance_m"]) == (
        "open",
        1.1,
        1.0,
    )
    history = await inventory.placements(PlantId(ids["basil"]))
    assert len(history) == placements + 1  # the move is a new dated placement
    assert history[-1].height_preset.value == "exact" and history[-1].y_m == 0.7
    assert history[-1].x_m == 0.5  # x along the facade is kept
    # the neighbours share the facing, slab and railing
    other = await _spot(web, ids["rosemary"], app)
    assert (other["facing_deg"], other["railing"], other["slab_above"]) == (135.5, "open", False)


async def _spot(web: Web, plant_id: int, app: App) -> Json:
    async with web.client(app) as http:
        return await admin_api(web, http).spot(plant_id)


async def test_only_the_plant_changes_when_only_its_numbers_change(
    web: Web, canonical_household: HouseholdIds
) -> None:
    ids = canonical_household
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        before = await api.spot(ids["basil"])
        saved = await api.put(
            f"/api/plants/{ids['basil']}/outdoor", spot_in(before, distance_m=0.9)
        )
    assert saved.status_code == 200
    assert saved.json()["room_revision"] == before["room_revision"]  # the room was not saved
    assert saved.json()["distance_m"] == 0.9


async def test_nothing_differs_nothing_is_written_and_the_revision_is_not_checked(
    web: Web, canonical_household: HouseholdIds, fake_services: FakeWorld
) -> None:
    ids = canonical_household
    inventory = fake_services.services.inventory
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        before = await api.spot(ids["basil"])
        count = len(await inventory.placements(PlantId(ids["basil"])))
        same = await api.put(
            f"/api/plants/{ids['basil']}/outdoor", spot_in(before, expected_room_revision=99)
        )
    assert same.status_code == 200 and same.json() == before
    assert len(await inventory.placements(PlantId(ids["basil"]))) == count


async def test_a_stale_room_revision_gets_409_with_the_current_spot(
    web: Web, canonical_household: HouseholdIds
) -> None:
    ids = canonical_household
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        before = await api.spot(ids["basil"])
        first = await api.put(
            f"/api/plants/{ids['basil']}/outdoor", spot_in(before, facing_deg=180.0)
        )
        stale = await api.put(
            f"/api/plants/{ids['basil']}/outdoor", spot_in(before, facing_deg=90.0)
        )
        current = await api.spot(ids["basil"])
    assert first.status_code == 200 and stale.status_code == 409
    assert stale.json()["error"] == "conflict" and stale.json()["reason"] == "room_revision"
    assert stale.json()["current"] == current and current["facing_deg"] == 180.0


async def test_a_plant_that_is_not_outdoors_has_no_spot(
    web: Web, canonical_household: HouseholdIds
) -> None:
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        read = await api.get(f"/api/plants/{canonical_household['monstera']}/outdoor")
        write = await api.put(
            f"/api/plants/{canonical_household['monstera']}/outdoor",
            spot_in(await api.spot(canonical_household["basil"])),
        )
        unknown = await api.get("/api/plants/9999/outdoor")
    for response in (read, write):
        assert response.status_code == 404
        assert response.json() == {
            "error": "not_found", "entity": "outdoor_spot", "id": canonical_household["monstera"],
        }  # fmt: skip
    assert unknown.status_code == 404 and unknown.json()["entity"] == "plant"


async def _refused(web: Web, plant_id: int, field: str, reason: str, **changes: object) -> None:
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        before = await api.spot(plant_id)
        response = await api.put(f"/api/plants/{plant_id}/outdoor", spot_in(before, **changes))
        after = await api.spot(plant_id)
    assert response.status_code == 422, response.text
    assert response.json() == {"error": "validation_failed", "field": field, "reason": reason}
    assert after == before


async def test_the_spot_must_fit_the_room_and_its_fields_must_be_complete(
    web: Web, canonical_household: HouseholdIds
) -> None:
    plant = canonical_household["basil"]  # the balcony is 3.0 x 1.5 x 2.5
    await _refused(web, plant, "distance_m", "outside_floor", distance_m=1.6)
    await _refused(web, plant, "canopy_height_m", "exceeds_ceiling", canopy_height_m=2.6)
    await _refused(web, plant, "distance_m", "greater_than", distance_m=0)
    await _refused(web, plant, "facing_deg", "less_than", facing_deg=360.0)
    await _refused(web, plant, "slab_height_m", "outdoor_fields_required", slab_height_m=None)
    await _refused(web, plant, "slab_depth_m", "greater_than", slab_depth_m=0)
    await _refused(
        web, plant, "railing_distance_m", "outdoor_fields_required",
        railing="solid", railing_distance_m=None,
    )  # fmt: skip
    await _refused(web, plant, "railing", "enum", railing="net")
    await _refused(web, plant, "slab_above", "bool_parsing", slab_above="maybe")


async def test_a_railing_of_none_needs_no_measurements(
    web: Web, canonical_household: HouseholdIds
) -> None:
    ids = canonical_household
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        before = await api.spot(ids["basil"])
        saved = await api.put(
            f"/api/plants/{ids['basil']}/outdoor",
            spot_in(before, railing="none", railing_height_m=None, railing_distance_m=None),
        )
    assert saved.status_code == 200, saved.text
    assert saved.json()["railing"] == "none"


async def test_a_helper_reads_but_the_service_refuses_every_spot_write(
    web: Web, canonical_household: HouseholdIds, fake_services: FakeWorld
) -> None:
    ids = canonical_household
    await web.helper()
    app = web.build()
    async with web.client(app) as http:
        helper = helper_api(web, http)
        read = await helper.get(f"/api/plants/{ids['basil']}/outdoor")
        room_change = await helper.put(
            f"/api/plants/{ids['basil']}/outdoor", spot_in(read.json(), facing_deg=180.0)
        )
        placement_change = await helper.put(
            f"/api/plants/{ids['basil']}/outdoor", spot_in(read.json(), distance_m=0.9)
        )
        after = await admin_api(web, http).spot(ids["basil"])
    assert read.status_code == 200
    assert room_change.status_code == placement_change.status_code == 403
    # web-api.md 12.3: refused by the web layer before the body is read, whatever the change
    expected = {"error": "permission_denied", "operation": "save_spot"}
    assert room_change.json() == placement_change.json() == expected
    assert after == read.json()


async def test_a_spot_save_with_only_the_distance_changed_keeps_the_estimate(
    web: Web, canonical_household: HouseholdIds, fake_services: FakeWorld
) -> None:
    ids = canonical_household
    inventory = fake_services.services.inventory
    plant = await inventory.create_plant(
        await fake_services.admin(), NewPlant(room_id=RoomId(ids["balcony"]), nickname="Mint")
    )
    created = plant.placement
    assert created is not None
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        before = await api.spot(plant.id)
        assert before["height_is_estimate"] is True
        body = spot_in(
            before, distance_m=0.9, canopy_height_m=None
        )  # the member changed the distance only
        saved = await api.put(f"/api/plants/{plant.id}/outdoor", body)
        retried = await api.put(f"/api/plants/{plant.id}/outdoor", body)
    assert saved.status_code == 200 and retried.status_code == 200, saved.text
    assert saved.json()["distance_m"] == 0.9
    assert saved.json()["canopy_height_m"] == before["canopy_height_m"]
    assert saved.json()["height_is_estimate"] is True
    kept = (await inventory.placements(plant.id))[-1]
    assert (
        kept.height_source is HeightSource.default and kept.height_preset is created.height_preset
    )
    assert len(await inventory.placements(plant.id)) == 2  # the retry wrote nothing


async def test_a_spot_save_with_a_changed_height_stores_it_as_entered(
    web: Web, canonical_household: HouseholdIds, fake_services: FakeWorld
) -> None:
    ids = canonical_household
    plant = await fake_services.services.inventory.create_plant(
        await fake_services.admin(), NewPlant(room_id=RoomId(ids["balcony"]), nickname="Mint")
    )
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        before = await api.spot(plant.id)
        saved = await api.put(
            f"/api/plants/{plant.id}/outdoor", spot_in(before, canopy_height_m=0.7)
        )
    assert saved.status_code == 200, saved.text
    assert (saved.json()["canopy_height_m"], saved.json()["height_is_estimate"]) == (0.7, False)


async def test_a_kept_height_is_validated_like_a_given_one(
    web: Web, canonical_household: HouseholdIds, fake_services: FakeWorld
) -> None:
    ids = canonical_household
    plant = await fake_services.services.inventory.create_plant(
        await fake_services.admin(), NewPlant(room_id=RoomId(ids["balcony"]), nickname="Mint")
    )
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        before = await api.spot(plant.id)
        saved = await api.put(
            f"/api/plants/{plant.id}/outdoor", spot_in(before, distance_m=99, canopy_height_m=None)
        )
    assert saved.status_code == 422
    assert (saved.json()["field"], saved.json()["reason"]) == ("distance_m", "outside_floor")

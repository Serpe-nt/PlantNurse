from __future__ import annotations

from datetime import timedelta

from plantnurse.domain.enums import HeightPreset
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.services import NewPlant, PlacementInput
from tests.fakes.household import HouseholdIds
from tests.fakes.plugin_core import FakeWorld
from tests.web.conftest import Web
from tests.web.room_fixtures import Json, admin_api, helper_api, placement_in


async def test_a_move_adds_a_dated_placement_and_keeps_the_earlier_one(
    web: Web, canonical_household: HouseholdIds, fake_services: FakeWorld
) -> None:
    ids = canonical_household
    inventory = fake_services.services.inventory
    before = await inventory.placements(PlantId(ids["monstera"]))
    web.clock.advance(timedelta(hours=2))
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        response = await api.put(
            f"/api/rooms/{ids['living_room']}/placements",
            {"placements": [placement_in(ids["monstera"], 2.25, 3.0, "table", canopy_width_m=0.8)]},
        )
    assert response.status_code == 200, response.text
    history = await inventory.placements(PlantId(ids["monstera"]))
    assert len(history) == len(before) + 1
    assert history[:-1] == before  # the earlier placement stays, unchanged
    moved = history[-1]
    assert (moved.x_m, moved.y_m, moved.canopy_width_m) == (2.25, 3.0, 0.8)
    assert moved.effective_from > before[-1].effective_from
    shown = next(p for p in response.json()["plants"] if p["plant"]["plant_id"] == ids["monstera"])
    assert (shown["x_m"], shown["y_m"]) == (2.25, 3.0)
    assert (shown["height_preset"], shown["canopy_height_m"]) == ("table", 0.9)
    assert (shown["canopy_width_m"], shown["width_is_estimate"]) == (0.8, False)


async def test_two_plants_may_share_a_floor_position_at_different_heights(
    web: Web, canonical_household: HouseholdIds
) -> None:
    ids = canonical_household
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        response = await api.put(
            f"/api/rooms/{ids['living_room']}/placements",
            {
                "placements": [
                    placement_in(ids["monstera"], 3.0, 2.0, "floor"),
                    placement_in(ids["orchid"], 3.0, 2.0, "exact", canopy_height_m=1.1234),
                ]
            },
        )
        room = await api.room(ids["living_room"])
    assert response.status_code == 200, response.text
    by_name = {p["plant"]["nickname"]: p for p in room["plants"]}
    assert (by_name["Monstera"]["x_m"], by_name["Monstera"]["y_m"]) == (3.0, 2.0)
    assert (by_name["Orchid"]["x_m"], by_name["Orchid"]["y_m"]) == (3.0, 2.0)
    assert by_name["Monstera"]["canopy_height_m"] == 0.4
    assert by_name["Orchid"]["canopy_height_m"] == 1.123  # rounded to the millimetre
    assert by_name["Orchid"]["height_source"] == "entered"
    assert by_name["Monstera"]["height_source"] == "preset"


async def test_an_unchanged_entry_writes_nothing_so_a_retry_is_harmless(
    web: Web, canonical_household: HouseholdIds, fake_services: FakeWorld
) -> None:
    ids = canonical_household
    inventory = fake_services.services.inventory
    body = {"placements": [placement_in(ids["monstera"], 2.0, 2.0, "shelf")]}
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        first = await api.put(f"/api/rooms/{ids['living_room']}/placements", body)
        count = len(await inventory.placements(PlantId(ids["monstera"])))
        retry = await api.put(f"/api/rooms/{ids['living_room']}/placements", body)
    assert first.status_code == retry.status_code == 200
    assert len(await inventory.placements(PlantId(ids["monstera"]))) == count
    assert retry.json() == first.json()


async def test_a_plant_can_move_into_another_room(
    web: Web, canonical_household: HouseholdIds
) -> None:
    ids = canonical_household
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        response = await api.put(
            f"/api/rooms/{ids['balcony']}/placements",
            {"placements": [placement_in(ids["monstera"], 1.0, 1.0)]},
        )
        living = await api.room(ids["living_room"])
    assert response.status_code == 200
    assert "Monstera" in [p["plant"]["nickname"] for p in response.json()["plants"]]
    assert "Monstera" not in [p["plant"]["nickname"] for p in living["plants"]]


async def _refused(
    web: Web,
    room: int,
    entries: list[Json],
    field: str,
    reason: str,
) -> None:
    app = web.build()
    async with web.client(app) as http:
        response = await admin_api(web, http).put(
            f"/api/rooms/{room}/placements", {"placements": entries}
        )
    assert response.status_code == 422, response.text
    assert response.json() == {"error": "validation_failed", "field": field, "reason": reason}


async def test_positions_and_heights_are_checked_against_the_room(
    web: Web, canonical_household: HouseholdIds
) -> None:
    ids, room = canonical_household, canonical_household["living_room"]  # 5.0 x 4.0 x 2.6
    plant = ids["monstera"]
    await _refused(
        web, room, [placement_in(plant, 5.001, 1.0)], "placements.0.x_m", "outside_floor"
    )
    await _refused(web, room, [placement_in(plant, 1.0, -0.1)], "placements.0.y_m", "outside_floor")
    await _refused(
        web, room, [placement_in(plant, 1.0, 1.0), placement_in(ids["orchid"], 1.0, 4.5)],
        "placements.1.y_m", "outside_floor",
    )  # fmt: skip
    await _refused(
        web, room, [placement_in(plant, 1.0, 1.0, "exact", canopy_height_m=2.7)],
        "placements.0.canopy_height_m", "exceeds_ceiling",
    )  # fmt: skip
    await _refused(
        web, room, [placement_in(plant, 1.0, 1.0, "exact")],
        "placements.0.canopy_height_m", "exact_height_required",
    )  # fmt: skip
    await _refused(
        web, room, [placement_in(plant, 1.0, 1.0, "exact", canopy_height_m=0)],
        "placements.0.canopy_height_m", "greater_than",
    )  # fmt: skip
    await _refused(
        web, room, [placement_in(plant, 1.0, 1.0, canopy_width_m=-1)],
        "placements.0.canopy_width_m", "greater_than",
    )  # fmt: skip
    await _refused(
        web, room, [placement_in(plant, 1.0, 1.0), placement_in(plant, 2.0, 2.0)],
        "placements", "value_error",
    )  # fmt: skip
    await _refused(web, room, [], "placements", "too_short")


async def test_the_boundary_of_the_floor_is_inside(
    web: Web, canonical_household: HouseholdIds
) -> None:
    ids = canonical_household
    app = web.build()
    async with web.client(app) as http:
        response = await admin_api(web, http).put(
            f"/api/rooms/{ids['living_room']}/placements",
            {"placements": [placement_in(ids["monstera"], 5.0, 4.0, "exact", canopy_height_m=2.6)]},
        )
    assert response.status_code == 200, response.text


async def test_a_failure_stops_the_request_and_earlier_entries_stay_applied(
    web: Web, canonical_household: HouseholdIds
) -> None:
    ids = canonical_household
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        response = await api.put(
            f"/api/rooms/{ids['living_room']}/placements",
            {"placements": [placement_in(ids["monstera"], 4.0, 3.0), placement_in(9999, 1.0, 1.0)]},
        )
        room = await api.room(ids["living_room"])
    assert response.status_code == 404 and response.json()["entity"] == "plant"
    monstera = next(p for p in room["plants"] if p["plant"]["nickname"] == "Monstera")
    assert (monstera["x_m"], monstera["y_m"]) == (4.0, 3.0)


async def test_a_helper_cannot_place_and_the_router_does_not_pre_empt_the_service(
    web: Web, canonical_household: HouseholdIds, fake_services: FakeWorld
) -> None:
    ids = canonical_household
    inventory = fake_services.services.inventory
    before = await inventory.placements(PlantId(ids["monstera"]))
    await web.helper()
    app = web.build()
    async with web.client(app) as http:
        helper = helper_api(web, http)
        refused = await helper.put(
            f"/api/rooms/{ids['living_room']}/placements",
            {"placements": [placement_in(ids["monstera"], 3.0, 3.0)]},
        )
        anonymous = await http.put(f"/api/rooms/{ids['living_room']}/placements", json={})
    assert refused.status_code == 403
    assert refused.json() == {"error": "permission_denied", "operation": "place"}
    assert anonymous.status_code == 401
    assert await inventory.placements(PlantId(ids["monstera"])) == before


async def test_unknown_room_is_404(web: Web, canonical_household: HouseholdIds) -> None:
    app = web.build()
    async with web.client(app) as http:
        response = await admin_api(web, http).put(
            "/api/rooms/9999/placements",
            {"placements": [placement_in(canonical_household["monstera"], 1.0, 1.0)]},
        )
    assert response.status_code == 404 and response.json()["entity"] == "room"


async def test_moving_a_plant_with_a_default_height_leaves_it_an_estimate(
    web: Web, canonical_household: HouseholdIds, fake_services: FakeWorld
) -> None:
    ids = canonical_household
    room = RoomId(ids["living_room"])
    inventory = fake_services.services.inventory
    fig = await inventory.create_plant(
        await fake_services.admin(), NewPlant(room_id=room, nickname="Fig")
    )
    entry = {"placements": [placement_in(fig.id, 2.0, 2.0, None)]}  # a plain move: no height_preset
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        moved = await api.put(f"/api/rooms/{room}/placements", entry)
        retried = await api.put(f"/api/rooms/{room}/placements", entry)
    assert moved.status_code == 200 and retried.status_code == 200, moved.text
    after = next(p for p in moved.json()["plants"] if p["plant"]["plant_id"] == fig.id)
    assert (after["x_m"], after["y_m"]) == (2.0, 2.0)
    assert (after["canopy_height_m"], after["height_preset"]) == (0.8, "table")
    assert (after["height_source"], after["height_is_estimate"]) == ("default", True)
    assert (
        len(await inventory.placements(fig.id)) == 2
    )  # the first placement and the move; the retry wrote nothing


async def test_a_kept_height_is_checked_against_the_room_it_moves_into(
    web: Web, canonical_household: HouseholdIds, fake_services: FakeWorld
) -> None:
    ids = canonical_household
    inventory = fake_services.services.inventory
    admin = await fake_services.admin()
    async with web.client(web.build()) as http:
        api = admin_api(web, http)
        low = (await api.room(ids["balcony"]))["height_m"]  # lower than the living room
        tall = await inventory.create_plant(
            admin, NewPlant(room_id=RoomId(ids["living_room"]), nickname="Palm")
        )
        await inventory.place(
            admin,
            tall.id,
            PlacementInput(
                room_id=RoomId(ids["living_room"]),
                x_m=1.0,
                y_m=1.0,
                height_preset=HeightPreset.exact,
                canopy_height_m=low + 0.05,
            ),
        )
        response = await api.put(
            f"/api/rooms/{ids['balcony']}/placements",
            {"placements": [placement_in(tall.id, 1.0, 1.0, None)]},
        )
    assert response.status_code == 422, response.text
    assert (response.json()["field"], response.json()["reason"]) == (
        "placements.0.canopy_height_m",
        "exceeds_ceiling",
    )


async def test_choosing_the_preset_an_estimate_already_names_is_written_not_skipped(
    web: Web, canonical_household: HouseholdIds, fake_services: FakeWorld
) -> None:
    ids = canonical_household
    balcony = RoomId(ids["balcony"])
    plant = await fake_services.services.inventory.create_plant(
        await fake_services.admin(), NewPlant(room_id=balcony, nickname="Mint")
    )
    current = plant.placement
    assert current is not None and current.height_source.value == "default"
    assert current.x_m is not None and current.y_m is not None
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        response = await api.put(
            f"/api/rooms/{balcony}/placements",
            {
                "placements": [
                    placement_in(plant.id, current.x_m, current.y_m, current.height_preset.value)
                ]
            },
        )
        retried = await api.put(
            f"/api/rooms/{balcony}/placements",
            {
                "placements": [
                    placement_in(plant.id, current.x_m, current.y_m, current.height_preset.value)
                ]
            },
        )
    assert response.status_code == 200 and retried.status_code == 200
    history = await fake_services.services.inventory.placements(plant.id)
    assert (
        len(history) == 2
    )  # the default placement and one chosen-preset placement; the retry wrote nothing
    assert history[-1].height_source.value == "preset"


async def test_a_helper_gets_403_before_any_lookup_or_validation(
    web: Web, canonical_household: HouseholdIds
) -> None:
    ids = canonical_household
    await web.helper()
    app = web.build()
    async with web.client(app) as http:
        helper = helper_api(web, http)
        unknown_plant = await helper.put(
            f"/api/rooms/{ids['living_room']}/placements",
            {"placements": [placement_in(999999, 1.0, 1.0, None)]},
        )
        out_of_room = await helper.put(
            f"/api/rooms/{ids['living_room']}/placements",
            {"placements": [placement_in(ids["monstera"], 99.0, 1.0)]},
        )
        unknown_room = await helper.put(
            "/api/rooms/999999/placements",
            {"placements": [placement_in(ids["monstera"], 1.0, 1.0)]},
        )
    denied = {"error": "permission_denied", "operation": "place"}
    for refused in (unknown_plant, out_of_room, unknown_room):
        assert (refused.status_code, refused.json()) == (403, denied)


async def test_a_retry_without_a_width_writes_nothing_when_the_plant_has_one(
    web: Web, canonical_household: HouseholdIds, fake_services: FakeWorld
) -> None:
    ids = canonical_household
    inventory = fake_services.services.inventory
    url = f"/api/rooms/{ids['living_room']}/placements"
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        await api.put(
            url,
            {"placements": [placement_in(ids["monstera"], 2.0, 2.0, "shelf", canopy_width_m=0.8)]},
        )
        body = {
            "placements": [placement_in(ids["monstera"], 2.5, 2.5, "shelf")]
        }  # no width: keep 0.8
        first = await api.put(url, body)
        count = len(await inventory.placements(PlantId(ids["monstera"])))
        retry = await api.put(url, body)
    assert first.status_code == retry.status_code == 200
    assert len(await inventory.placements(PlantId(ids["monstera"]))) == count
    kept = (await inventory.placements(PlantId(ids["monstera"])))[-1]
    assert kept.canopy_width_m == 0.8

from __future__ import annotations

from collections.abc import Callable

from plantnurse.domain.enums import ObstructionPreset, Wall
from plantnurse.domain.ids import RoomId
from plantnurse.domain.presets import obstruction_profile
from tests.fakes.household import HouseholdIds
from tests.fakes.plugin_core import FakeWorld
from tests.web.conftest import Web
from tests.web.room_fixtures import Json, admin_api, helper_api, new_window, save_in, window_in


async def test_rooms_list_has_counts_and_plants_by_name(
    web: Web, canonical_household: HouseholdIds
) -> None:
    app = web.build()
    async with web.client(app) as http:
        response = await admin_api(web, http).get("/api/rooms")
    rooms = response.json()["rooms"]
    assert [r["name"] for r in rooms] == ["Balcony", "Bedroom", "Living room"]
    by_name = {r["name"]: r for r in rooms}
    assert by_name["Balcony"]["kind"] == "outdoor" and by_name["Balcony"]["rotation_deg"] == 270
    assert by_name["Living room"]["plant_count"] == 5 == len(by_name["Living room"]["plants"])
    nicknames = [p["nickname"] for p in by_name["Living room"]["plants"]]
    assert nicknames == sorted(nicknames, key=str.casefold)
    assert set(by_name["Bedroom"]) == {
        "room_id", "name", "kind", "rotation_deg", "revision", "plant_count", "plants",
    }  # fmt: skip


async def test_read_room_with_windows_and_plants(
    web: Web, canonical_household: HouseholdIds
) -> None:
    ids = canonical_household
    app = web.build()
    async with web.client(app) as http:
        room = await admin_api(web, http).room(ids["living_room"])
    assert room["room_id"] == ids["living_room"] and room["kind"] == "indoor"
    assert (room["width_m"], room["depth_m"], room["height_m"], room["rotation_deg"]) == (
        5.0, 4.0, 2.6, 0.0,
    )  # fmt: skip
    assert (
        room["slab_above"] is None and room["railing"] is None
    )  # indoor: the outdoor six are null
    assert [(w["wall"], w["offset_m"]) for w in room["windows"]] == [("B", 1.5), ("C", 1.7)]
    south = room["windows"][1]
    assert south["window_id"] == ids["living_room_south"]
    assert south["obstruction"] == {"elevations": [0.0] * 24, "preset": "open_sky"}
    assert south["overhang_depth_m"] is None and south["overhang_height_m"] is None
    monstera = next(p for p in room["plants"] if p["plant"]["nickname"] == "Monstera")
    assert (monstera["x_m"], monstera["y_m"]) == (1.0, 1.0)
    assert monstera["height_preset"] == "floor" and monstera["canopy_height_m"] == 0.4
    assert monstera["height_source"] == "preset" and monstera["height_is_estimate"] is False
    # nobody entered a width: 0.3 m is shown and labelled an estimate
    assert (monstera["canopy_width_m"], monstera["width_is_estimate"]) == (0.3, True)


async def test_a_flat_horizon_is_a_custom_obstruction(
    web: Web, canonical_household: HouseholdIds
) -> None:
    app = web.build()
    async with web.client(app) as http:
        room = await admin_api(web, http).room(canonical_household["bedroom"])
    obstruction = room["windows"][0]["obstruction"]
    assert obstruction["preset"] is None and obstruction["elevations"] == [20.0] * 24


async def test_the_editor_saves_what_the_api_returns_to_the_millimetre(
    web: Web, canonical_household: HouseholdIds
) -> None:
    rid = canonical_household["living_room"]
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        before = await api.room(rid)
        extra = new_window(
            "A",
            offset_m=1.2344,  # sub-millimetre input is rounded, not rejected
            width_m=1.2,
            height_m=1.4,
            sill_m=0.85,
            reveal_depth_m=0.35,
            glazing="triple",
            glazed_fraction=0.6,
            opens_for_airing=True,
            obstruction={"preset": "partly_blocked"},
            overhang_depth_m=0.5,
            overhang_height_m=2.4,
        )
        windows = [window_in(w) for w in before["windows"]] + [extra]
        body = save_in(before, windows, rotation_deg=37.5, name="Lounge", wall_reflectance="dark")
        saved = await api.put(f"/api/rooms/{rid}", body)
        after = await api.room(rid)
    assert saved.status_code == 200, saved.text
    assert saved.json() == after
    assert after["revision"] == before["revision"] + 1
    assert (after["name"], after["rotation_deg"], after["wall_reflectance"]) == (
        "Lounge", 37.5, "dark",
    )  # fmt: skip
    added = next(w for w in after["windows"] if w["wall"] == "A")
    assert added["window_id"] not in {w["window_id"] for w in before["windows"]}
    assert (added["offset_m"], added["width_m"], added["height_m"], added["sill_m"]) == (
        1.234, 1.2, 1.4, 0.85,
    )  # fmt: skip
    assert (added["reveal_depth_m"], added["glazing"], added["glazed_fraction"]) == (
        0.35,
        "triple",
        0.6,
    )
    assert added["opens_for_airing"] is True
    assert (added["overhang_depth_m"], added["overhang_height_m"]) == (0.5, 2.4)
    # the preset was expanded for the new rotation, and reads back as the same preset
    expected = obstruction_profile(ObstructionPreset.partly_blocked, 37.5, Wall.A)
    assert added["obstruction"] == {"elevations": list(expected), "preset": "partly_blocked"}
    # the windows that were not touched keep their identity and values
    kept = {w["window_id"]: w for w in after["windows"]}
    for old in before["windows"]:
        assert {k: v for k, v in kept[old["window_id"]].items() if k != "obstruction"} == {
            k: v for k, v in old.items() if k != "obstruction"
        }


async def test_a_stale_revision_gets_409_with_the_current_room(
    web: Web, canonical_household: HouseholdIds
) -> None:
    rid = canonical_household["living_room"]
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        before = await api.room(rid)
        first = await api.put(f"/api/rooms/{rid}", save_in(before, name="First"))
        stale = await api.put(f"/api/rooms/{rid}", save_in(before, name="Second"))
        current = await api.room(rid)
    assert first.status_code == 200
    assert stale.status_code == 409
    body = stale.json()
    assert (body["error"], body["reason"]) == ("conflict", "room_revision")
    assert body["current"] == current and current["name"] == "First"  # nothing of the stale save


async def _invalid(
    web: Web, rid: int, mutate: Callable[[Json], None], *, expected: tuple[str, str]
) -> None:
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        before = await api.room(rid)
        body = save_in(before)
        mutate(body["room"])
        response = await api.put(f"/api/rooms/{rid}", body)
        after = await api.room(rid)
    assert response.status_code == 422, response.text
    assert response.json() == {
        "error": "validation_failed", "field": expected[0], "reason": expected[1],
    }  # fmt: skip
    assert after == before  # an invalid save writes nothing


async def test_a_window_past_the_end_of_its_wall_is_422(
    web: Web, canonical_household: HouseholdIds
) -> None:
    def mutate(room: Json) -> None:
        room["windows"][0]["offset_m"] = 4.5  # wall B is 4 m long, the window 1.0 m wide

    await _invalid(
        web, canonical_household["living_room"], mutate,
        expected=("room.windows.0.offset_m", "exceeds_wall"),
    )  # fmt: skip


async def test_two_windows_on_one_wall_may_touch_but_not_overlap(
    web: Web, canonical_household: HouseholdIds
) -> None:
    rid = canonical_household["living_room"]
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        room = await api.room(rid)
        south = next(w for w in room["windows"] if w["wall"] == "C")  # x 1.7 to 3.3
        touching = new_window("C", offset_m=3.3, width_m=1.0)
        overlapping = new_window("C", offset_m=3.2, width_m=1.0)
        base = [window_in(w) for w in room["windows"]]
        ok = await api.put(f"/api/rooms/{rid}", save_in(room, [*base, touching]))
        bad = await api.put(f"/api/rooms/{rid}", save_in(await api.room(rid), [*base, overlapping]))
    assert south["offset_m"] == 1.7 and ok.status_code == 200
    assert bad.status_code == 422
    assert bad.json()["field"] == "room.windows.2.offset_m"
    assert bad.json()["reason"] == "overlaps_window"


async def test_window_above_the_ceiling_is_422(web: Web, canonical_household: HouseholdIds) -> None:
    def mutate(room: Json) -> None:
        room["windows"][1].update(sill_m=1.5, height_m=1.5)  # 3.0 m under a 2.6 m ceiling

    await _invalid(
        web, canonical_household["living_room"], mutate,
        expected=("room.windows.1.height_m", "exceeds_ceiling"),
    )  # fmt: skip


async def test_request_models_name_the_field_and_the_pydantic_reason(
    web: Web, canonical_household: HouseholdIds
) -> None:
    rid = canonical_household["living_room"]
    cases: list[tuple[Json, str, str]] = [
        ({"rotation_deg": 360.0}, "room.rotation_deg", "less_than"),
        ({"width_m": 0.0004}, "room.width_m", "greater_than"),  # rounds to 0.000
        ({"name": ""}, "room.name", "string_too_short"),
        ({"wall_reflectance": "shiny"}, "room.wall_reflectance", "enum"),
        ({"surprise": 1}, "room.surprise", "extra_forbidden"),
    ]
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        before = await api.room(rid)
        for change, field, reason in cases:
            body = save_in(before, **change)
            response = await api.put(f"/api/rooms/{rid}", body)
            assert response.status_code == 422, change
            assert (response.json()["field"], response.json()["reason"]) == (field, reason), change
        window = window_in(before["windows"][0])
        for key, value, field, reason in (
            ("reveal_depth_m", 1.5, "reveal_depth_m", "less_than_equal"),
            ("glazed_fraction", 0.0, "glazed_fraction", "greater_than"),
            ("width_m", -1, "width_m", "greater_than"),
            ("offset_m", -0.5, "offset_m", "greater_than_equal"),
        ):
            body = save_in(before, [{**window, key: value}])
            response = await api.put(f"/api/rooms/{rid}", body)
            assert response.status_code == 422, key
            assert (response.json()["field"], response.json()["reason"]) == (
                f"room.windows.0.{field}", reason,
            ), key  # fmt: skip


async def test_obstruction_and_overhang_rules_name_their_fields(
    web: Web, canonical_household: HouseholdIds
) -> None:
    rid = canonical_household["living_room"]
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        before = await api.room(rid)
        window = window_in(before["windows"][0])
        cases: list[tuple[Json, str, str]] = [
            ({"obstruction": {}}, "room.windows.0.obstruction", "value_error"),
            (
                {"obstruction": {"preset": "open_sky", "elevations": [0] * 24}},
                "room.windows.0.obstruction",
                "value_error",
            ),
            ({"obstruction": {"elevations": [0] * 23}}, "room.windows.0.obstruction.elevations", "too_short"),
            ({"obstruction": {"elevations": [91] * 24}}, "room.windows.0.obstruction.elevations.0", "less_than_equal"),
            ({"overhang_depth_m": 0.4}, "room.windows.0", "value_error"),
            ({"overhang_height_m": 0.4}, "room.windows.0", "value_error"),
            ({"overhang_depth_m": 0.4, "overhang_height_m": 3.0}, "room.windows.0.overhang_height_m", "out_of_range"),
        ]  # fmt: skip
        for change, field, reason in cases:
            response = await api.put(f"/api/rooms/{rid}", save_in(before, [{**window, **change}]))
            assert response.status_code == 422, change
            assert (response.json()["field"], response.json()["reason"]) == (field, reason), change


async def test_room_kind_cannot_change_and_outdoor_fields_follow_the_kind(
    web: Web, canonical_household: HouseholdIds
) -> None:
    ids = canonical_household
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        indoor = await api.room(ids["living_room"])
        outdoor = await api.room(ids["balcony"])
        kind = await api.put(f"/api/rooms/{ids['living_room']}", save_in(indoor, kind="outdoor"))
        forbidden = await api.put(
            f"/api/rooms/{ids['living_room']}", save_in(indoor, slab_above=False)
        )
        missing = save_in(outdoor)
        del missing["room"]["railing"]
        required = await api.put(f"/api/rooms/{ids['balcony']}", missing)
        no_height = save_in(outdoor, railing_height_m=None)
        no_height_response = await api.put(f"/api/rooms/{ids['balcony']}", no_height)
        windows = await api.put(f"/api/rooms/{ids['balcony']}", save_in(outdoor, [new_window("A")]))
        round_trip = await api.put(
            f"/api/rooms/{ids['balcony']}", save_in(outdoor, rotation_deg=90.0)
        )
    assert (kind.json()["field"], kind.json()["reason"]) == ("room.kind", "kind_changed")
    assert (forbidden.json()["field"], forbidden.json()["reason"]) == (
        "room.slab_above", "outdoor_fields_forbidden",
    )  # fmt: skip
    assert (required.json()["field"], required.json()["reason"]) == (
        "room.railing", "outdoor_fields_required",
    )  # fmt: skip
    assert (no_height_response.json()["field"], no_height_response.json()["reason"]) == (
        "room.railing_height_m", "outdoor_fields_required",
    )  # fmt: skip
    assert (windows.json()["field"], windows.json()["reason"]) == (
        "room.windows",
        "windows_outdoor",
    )
    saved = round_trip.json()
    assert round_trip.status_code == 200 and saved["rotation_deg"] == 90.0
    assert (saved["slab_above"], saved["slab_height_m"], saved["railing"]) == (True, 2.5, "glass")


async def test_a_room_cannot_shrink_under_its_plants(
    web: Web, canonical_household: HouseholdIds
) -> None:
    def too_narrow(room: Json) -> None:
        room["width_m"] = 4.0  # the sansevieria stands at x = 4.2

    def too_low(room: Json) -> None:
        room["height_m"] = 0.8  # the orchid sits at the sill, 1.0 m up
        room["windows"] = []

    rid = canonical_household["living_room"]
    await _invalid(web, rid, too_narrow, expected=("room.width_m", "outside_floor"))
    await _invalid(web, rid, too_low, expected=("room.height_m", "exceeds_ceiling"))


async def test_a_blank_name_is_named_by_the_service_rule(
    web: Web, canonical_household: HouseholdIds
) -> None:
    def mutate(room: Json) -> None:
        room["name"] = "   "

    await _invalid(web, canonical_household["bedroom"], mutate, expected=("room.name", "empty"))


async def test_removing_a_window_deletes_it(web: Web, canonical_household: HouseholdIds) -> None:
    ids = canonical_household
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        room = await api.room(ids["living_room"])
        keep = [window_in(w) for w in room["windows"] if w["wall"] == "B"]
        saved = await api.put(f"/api/rooms/{ids['living_room']}", save_in(room, keep))
    assert [w["window_id"] for w in saved.json()["windows"]] == [ids["living_room_east"]]


async def test_a_helper_reads_but_the_service_refuses_the_write(
    web: Web, canonical_household: HouseholdIds, fake_services: FakeWorld
) -> None:
    rid = canonical_household["living_room"]
    await web.helper()
    app = web.build()
    async with web.client(app) as http:
        helper = helper_api(web, http)
        read = await helper.get(f"/api/rooms/{rid}")
        listing = await helper.get("/api/rooms")
        body = save_in(read.json(), name="Mine")
        refused = await helper.put(f"/api/rooms/{rid}", body)
        after = await admin_api(web, http).room(rid)
    assert read.status_code == listing.status_code == 200
    assert refused.status_code == 403
    assert refused.json() == {"error": "permission_denied", "operation": "save_room"}
    assert after == read.json()
    assert fake_services.services.store.rooms[RoomId(rid)].revision == read.json()["revision"]


async def test_unknown_room_and_missing_credentials(
    web: Web, canonical_household: HouseholdIds
) -> None:
    app = web.build()
    async with web.client(app) as http:
        api = admin_api(web, http)
        missing = await api.get("/api/rooms/9999")
        saving = await api.put(
            "/api/rooms/9999",
            {
                "expected_revision": 1,
                "room": {**save_in(await api.room(canonical_household["bedroom"]))["room"]},
            },
        )
        anonymous = await http.get("/api/rooms")
        anonymous_put = await http.put("/api/rooms/1", json={})
    assert missing.status_code == 404 and missing.json()["entity"] == "room"
    assert saving.status_code == 404
    assert anonymous.status_code == anonymous_put.status_code == 401


async def test_a_helper_gets_403_before_any_lookup_or_validation(
    web: Web, canonical_household: HouseholdIds
) -> None:
    rid = canonical_household["living_room"]
    await web.helper()
    app = web.build()
    async with web.client(app) as http:
        helper = helper_api(web, http)
        read = await helper.room(rid)
        bad_size = await helper.put(f"/api/rooms/{rid}", save_in(read, width_m=-1))
        missing = await helper.put("/api/rooms/999999", save_in(read))
    denied = {"error": "permission_denied", "operation": "save_room"}
    assert (bad_size.status_code, bad_size.json()) == (403, denied)
    assert (missing.status_code, missing.json()) == (403, denied)

from __future__ import annotations

import pytest

from plantnurse.domain.enums import HeatmapSpotKind, LightClass
from plantnurse.domain.ids import PlantId, RoomId
from tests.fakes.household import HouseholdIds
from tests.fakes.plugin_core import FakeWorld
from tests.web.conftest import Web
from tests.web.screen_fixtures import Screens, computed_since, make_screens

DASH = chr(0x2013)  # the legend's range separator


@pytest.fixture
async def screens(web: Web, fake_services: FakeWorld, canonical_household: HouseholdIds) -> Screens:
    return await make_screens(web, fake_services, canonical_household)


def path(screens: Screens, room: str = "living_room", plant: str | None = None) -> str:
    query = f"?plant_id={screens.ids[plant]}" if plant else ""
    return f"/api/rooms/{screens.ids[room]}/heatmap{query}"


async def prepared(screens: Screens) -> None:
    """The light track's job has run for the living room."""
    await screens.light.request_heatmap(RoomId(screens.ids["living_room"]))
    assert await screens.light.process_heatmap_queue() == screens.ids["living_room"]


def requests_of(screens: Screens) -> list[object]:
    return [a[0] for name, a in screens.light.calls if name == "request_heatmap"]


async def test_with_no_cached_result_it_queues_one_job_and_answers_202_at_once(
    screens: Screens,
) -> None:
    mark = len(screens.light.calls)
    async with screens.session() as api:
        response = await api.get(path(screens))
    assert response.status_code == 202
    assert response.json() == {"state": "preparing", "reason": None}
    assert requests_of(screens) == [screens.ids["living_room"]]  # exactly once
    assert computed_since(screens.light, mark) == []  # never computed on the request
    assert list(screens.light._jobs) == [screens.ids["living_room"]]


async def test_two_requests_while_preparing_ask_once_each_and_one_job_is_queued(
    screens: Screens,
) -> None:
    async with screens.session() as api:
        first = await api.get(path(screens))
        second = await api.get(path(screens))
    assert (first.status_code, second.status_code) == (202, 202)
    assert requests_of(screens) == [screens.ids["living_room"]] * 2
    assert list(screens.light._jobs) == [screens.ids["living_room"]]  # one job


async def test_a_cached_result_is_returned_as_the_grid_without_a_request_or_a_computation(
    screens: Screens,
) -> None:
    await prepared(screens)
    mark = len(screens.light.calls)
    async with screens.session() as api:
        body = await api.ok(await api.get(path(screens)))
    assert body["state"] == "ready" and body["stale"] is False
    assert body["heights_m"] == [0.3, 0.8, 1.2]
    assert requests_of(screens) == [screens.ids["living_room"]]  # only the one prepared() made
    assert computed_since(screens.light, mark) == []
    view = await screens.light.heatmap(RoomId(screens.ids["living_room"]))
    assert len(body["spots"]) == len(view.result.spots) > 0  # type: ignore[union-attr]
    assert {s["kind"] for s in body["spots"]} == {k.value for k in HeatmapSpotKind}
    assert [s["spot_id"] for s in body["spots"]] == [str(i) for i in range(len(body["spots"]))]
    assert body["selection"] == "none" and body["selected_plant_id"] is None
    assert body["selected_plant_position"] is None


async def test_every_spot_carries_twelve_months_and_the_legend_bin_of_each(
    screens: Screens,
) -> None:
    await prepared(screens)
    async with screens.session() as api:
        body = await api.ok(await api.get(path(screens)))
    legend = body["legend"]
    for spot in body["spots"]:
        assert len(spot["dli_level"]) == len(spot["sun_hours"]) == len(spot["bins"]) == 12
        for value, index in zip(spot["dli_level"], spot["bins"], strict=True):
            bin_ = legend[index]
            assert bin_["min_dli"] <= value and (bin_["max_dli"] is None or value < bin_["max_dli"])
        assert spot["suitable"] is None  # no plant is selected
    sills = [s for s in body["spots"] if s["kind"] == "sill"]
    assert sills and all(s["window_id"] is not None for s in sills)
    assert {s["height_m"] for s in sills} == {0.8 + 0.2}  # the canopy 0.2 m above the sill
    assert {s["height_m"] for s in body["spots"] if s["kind"] == "wall_band"} == {0.3, 0.8, 1.2}
    placed = {
        screens.ids[k]
        for k in ("monstera", "sansevieria", "orchid", "pothos_reservoir", "calathea")
    }
    assert {s["plant_id"] for s in body["spots"] if s["kind"] == "plant"} == placed


async def test_the_legend_has_six_text_labelled_bins_cut_at_the_five_good_growth_minimums(
    screens: Screens,
) -> None:
    await prepared(screens)
    async with screens.session() as api:
        legend = (await api.ok(await api.get(path(screens))))["legend"]
    edges = sorted(screens.light.thresholds(c).good_growth_min for c in LightClass)
    assert edges == [1.5, 3.0, 5.0, 8.0, 15.0]
    assert [b["index"] for b in legend] == list(range(6))
    assert [b["min_dli"] for b in legend] == [0.0, *edges]
    assert [b["max_dli"] for b in legend] == [*edges, None]
    assert [b["label"] for b in legend] == [
        "Under 1.5 mol/m²/day · too dark for most plants",
        f"1.5{DASH}3 · low-light plants",
        f"3{DASH}5 · medium-light plants",
        f"5{DASH}8 · bright indirect light",
        f"8{DASH}15 · some direct sun",
        "15+ · full sun",
    ]
    assert [b["reaches"] for b in legend] == [
        None, "low_light", "medium", "bright_indirect", "some_direct_sun", "full_sun",
    ]  # fmt: skip


async def test_a_result_for_older_geometry_is_shown_stale_while_the_new_one_is_computed(
    screens: Screens,
) -> None:
    await prepared(screens)
    await screens.light.arrange.move(PlantId(screens.ids["monstera"]), 2.0, 2.0, 0.4)
    before = len(requests_of(screens))
    async with screens.session() as api:
        body = await api.ok(await api.get(path(screens)))
    assert body["state"] == "ready" and body["stale"] is True
    assert len(requests_of(screens)) == before  # a job is already queued: no request
    await screens.light.process_heatmap_queue()
    async with screens.session() as api:
        fresh = await api.ok(await api.get(path(screens)))
    assert fresh["stale"] is False


async def test_without_a_location_it_says_not_available_and_asks_for_nothing(
    screens: Screens,
) -> None:
    await screens.light.arrange.clear_location()
    async with screens.session() as api:
        response = await api.get(path(screens))
    assert response.status_code == 200
    assert response.json() == {"state": "not_available", "reason": "no_location"}
    assert requests_of(screens) == []


async def test_a_selected_plant_marks_the_spots_that_suit_its_light_class(screens: Screens) -> None:
    await prepared(screens)
    async with screens.session() as api:
        body = await api.ok(await api.get(path(screens, plant="monstera")))
    rated = await screens.light.suitable_spots(
        RoomId(screens.ids["living_room"]), LightClass.medium
    )
    assert (body["selection"], body["selected_plant_id"]) == ("ready", screens.ids["monstera"])
    assert body["selected_plant_position"] == {"x_m": 1.0, "y_m": 1.0, "height_m": 0.4}
    suits = {
        (r.spot.kind.value, r.spot.x_m, r.spot.y_m, r.spot.height_m, r.spot.plant_id): r.suits
        for r in rated.spots
    }
    assert any(suits.values()) and not all(suits.values())  # the test sees both kinds
    for spot in body["spots"]:
        key = (spot["kind"], spot["x_m"], spot["y_m"], spot["height_m"], spot["plant_id"])
        assert spot["suitable"] is suits[key]


async def test_a_selected_plant_of_unknown_species_has_no_suitable_flags(screens: Screens) -> None:
    await prepared(screens)
    async with screens.session() as api:
        body = await api.ok(await api.get(path(screens, plant="unknown_plant")))
    assert body["selection"] == "species_unknown"
    assert all(s["suitable"] is None for s in body["spots"])
    assert body["selected_plant_position"] is None  # it stands in another room


async def test_an_unknown_plant_is_404_and_nothing_is_queued(screens: Screens) -> None:
    async with screens.session() as api:
        missing = await api.get(f"/api/rooms/{screens.ids['living_room']}/heatmap?plant_id=9999")
    assert missing.status_code == 404 and missing.json()["entity"] == "plant"
    assert requests_of(screens) == []


async def test_an_outdoor_room_has_no_heatmap_and_an_unknown_room_is_404(screens: Screens) -> None:
    async with screens.session() as api:
        outdoor = await api.get(path(screens, "balcony"))
        missing = await api.get("/api/rooms/9999/heatmap")
    assert outdoor.status_code == 422 and outdoor.json()["field"] == "room_id"
    assert missing.status_code == 404 and missing.json()["entity"] == "room"


async def test_a_helper_may_read_and_a_stranger_may_not(screens: Screens, web: Web) -> None:
    await prepared(screens)
    async with screens.session("helper") as api:
        assert (await api.get(path(screens))).status_code == 200
    async with web.client(screens.app) as http:
        assert (await http.get(path(screens))).status_code == 401

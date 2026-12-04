from __future__ import annotations

import pytest

from plantnurse.domain.enums import HeightSource, ProfileSource
from plantnurse.domain.ids import PlantId, SpeciesKey
from plantnurse.domain.light_weather import MonthlyProfile
from tests.fakes.engine import GENERIC_PROFILE
from tests.fakes.household import HouseholdIds
from tests.fakes.plugin_core import FakeWorld
from tests.web.conftest import Web
from tests.web.screen_fixtures import Json, Screens, make_screens, script_months

DLI = (0.6, 1.0, 2.0, 3.5, 5.0, 6.5, 6.0, 4.5, 3.0, 1.8, 0.8, 0.5)


@pytest.fixture
async def screens(web: Web, fake_services: FakeWorld, canonical_household: HouseholdIds) -> Screens:
    return await make_screens(web, fake_services, canonical_household)


async def monthly(screens: Screens, key: str, who: str = "admin") -> Json:
    async with screens.session("helper" if who == "helper" else "admin") as api:
        body: Json = await api.ok(await api.get(f"/api/plants/{screens.ids[key]}/light/monthly"))
    return body


async def test_twelve_months_of_level_and_tilted_light_and_sun_hours(screens: Screens) -> None:
    pid = screens.ids["monstera"]
    script_months(screens.light, pid, DLI)
    body = await monthly(screens, "monstera")
    profile = await screens.light.monthly_profile(PlantId(pid))
    assert body["state"] == "ready" and body["reason"] is None
    assert [m["month"] for m in body["months"]] == list(range(1, 13))
    assert [m["dli_level"] for m in body["months"]] == list(DLI)
    for shown, said in zip(body["months"], profile.months, strict=True):
        assert (shown["dli_tilted"], shown["sun_hours"]) == (said.dli_tilted, said.sun_hours)
    assert body["current_month"] == 12  # household-local: 2026-12-01 06:00 in Berlin


async def test_the_two_thresholds_of_the_species_light_class_come_with_the_estimate_flags(
    screens: Screens,
) -> None:
    body = await monthly(screens, "monstera")
    assert body["light_class"] == "medium"
    assert body["thresholds"] == {"survival": 1.0, "good_growth": 3.0}
    assert body["thresholds_are_estimate"] is True  # an unreviewed, generic profile
    assert body["height_is_estimate"] is True  # the canopy height is a default


async def test_reviewed_thresholds_and_a_known_height_are_not_marked_as_estimates(
    screens: Screens, monkeypatch: pytest.MonkeyPatch
) -> None:
    reviewed = GENERIC_PROFILE.model_copy(
        update={
            "species_key": SpeciesKey("monstera deliciosa"),
            "reviewed": True,
            "source": ProfileSource.seed,
        }
    )
    screens.world.profiles.put(reviewed)
    real = screens.light.monthly_profile

    async def with_preset_height(plant_id: PlantId) -> MonthlyProfile:
        return (await real(plant_id)).model_copy(update={"height_source": HeightSource.preset})

    monkeypatch.setattr(screens.light, "monthly_profile", with_preset_height)
    body = await monthly(screens, "monstera")
    assert body["state"] == "ready"
    assert body["thresholds_are_estimate"] is False
    assert body["height_is_estimate"] is False


async def test_an_unknown_species_still_gets_its_months_but_no_thresholds(screens: Screens) -> None:
    body = await monthly(screens, "unknown_plant")
    assert body["state"] == "ready" and len(body["months"]) == 12
    assert (body["light_class"], body["thresholds"]) == (None, None)


async def test_without_a_location_the_chart_is_not_available_and_says_why(screens: Screens) -> None:
    await screens.light.arrange.clear_location()
    body = await monthly(screens, "monstera")
    assert (body["state"], body["reason"], body["months"]) == ("not_available", "no_location", [])
    assert body["thresholds"] == {"survival": 1.0, "good_growth": 3.0}  # the class needs no light


async def test_a_helper_may_read_and_an_unknown_plant_is_404(screens: Screens) -> None:
    assert (await monthly(screens, "fern", "helper"))["state"] == "ready"
    async with screens.session() as api:
        missing = await api.get("/api/plants/9999/light/monthly")
    assert missing.status_code == 404 and missing.json()["entity"] == "plant"

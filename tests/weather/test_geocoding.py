"""Acceptance 6: geocoding returns candidates, stores nothing, rounds to 0.01; skip is valid."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import pytest

from plantnurse.domain.enums import UnavailableReason
from plantnurse.domain.errors import NotAvailable, ValidationFailed
from plantnurse.domain.events import LocationChangedEvent
from plantnurse.weather import store
from tests.weather.conftest import World
from tests.weather.openmeteo import GEOCODING_HOST, load


async def test_an_ambiguous_name_returns_candidates_and_stores_nothing(world: World) -> None:
    world.om.geocode = load("geocoding_berlin.json")
    found = await world.service.search("Berlin")
    assert len(found) >= 2
    assert {c.country_code for c in found} >= {"DE", "US"}
    assert [(c.latitude, c.longitude) for c in found[:2]] == [(52.52, 13.41), (44.47, -71.19)]
    for c in found:
        assert c.latitude == round(c.latitude, 2) and c.longitude == round(c.longitude, 2)
    assert await world.services.household.location() is None
    assert [e for e in world.services.store.events if isinstance(e, LocationChangedEvent)] == []
    async with world.db.session() as session:
        assert await store.archive_year_counts(session, 1) == {}


async def test_the_request_carries_the_name_a_count_and_a_language_only(world: World) -> None:
    world.om.geocode = load("geocoding_berlin.json")
    await world.service.search("  Berlin  ")
    (request,) = world.om.to(GEOCODING_HOST)
    assert dict(request.url.params) == {"name": "Berlin", "count": "5", "language": "en"}


async def test_the_confirmed_candidate_is_stored_by_household_rounded_to_a_hundredth(
    world: World,
) -> None:
    world.om.geocode = load("geocoding_berlin.json")
    chosen = (await world.service.search("Berlin"))[0]
    stored = await world.services.household.set_location(world.admin, chosen)
    assert (stored.latitude, stored.longitude, stored.time_zone) == (52.52, 13.41, "Europe/Berlin")


async def test_at_most_five_candidates_even_if_the_service_sends_more(world: World) -> None:
    payload = load("geocoding_berlin.json")
    payload["results"] = payload["results"] * 3
    world.om.geocode = payload
    assert len(await world.service.search("Berlin")) == 5


async def test_no_match_is_an_empty_tuple(world: World) -> None:
    world.om.geocode = load("geocoding_none.json")
    assert await world.service.search("Nowhereville") == ()


@pytest.mark.parametrize("text", ["", "   ", "x" * 101])
async def test_empty_or_long_text_is_refused_without_a_request(world: World, text: str) -> None:
    with pytest.raises(ValidationFailed) as err:
        await world.service.search(text)
    assert err.value.field == "text"
    assert world.om.requests == []


async def test_a_text_of_exactly_100_characters_is_searched(world: World) -> None:
    world.om.geocode = load("geocoding_none.json")
    assert await world.service.search("x" * 100) == ()


async def test_service_down_is_not_available(world: World) -> None:
    world.om.geocode = None
    with pytest.raises(NotAvailable) as err:
        await world.service.search("Berlin")
    assert err.value.reason is UnavailableReason.service_unavailable


async def test_with_the_city_step_skipped_every_query_is_not_available_and_no_request_is_made(
    world: World,
) -> None:
    plant = await world.outdoor_plant()
    assert await world.services.household.location() is None
    now = world.clock.now()
    day = now.date()
    calls: list[Callable[[], Awaitable[object]]] = [
        lambda: world.service.forecast(36),
        lambda: world.service.measured(now.replace(year=2026, month=11), now),
        lambda: world.service.summary(day),
        lambda: world.service.dark_months(),
        lambda: world.service.heating_season(),
        lambda: world.service.outdoor_alerts(plant.id, 5.0),
    ]
    for call in calls:
        with pytest.raises(NotAvailable) as err:
            await call()
        assert err.value.reason is UnavailableReason.no_location
    assert (await world.service.sync(force=True)).requested is False
    await world.service.archive_job()  # no location: nothing to fetch
    assert world.om.requests == []

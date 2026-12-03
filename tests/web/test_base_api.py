from __future__ import annotations

from datetime import date

from plantnurse.domain.enums import PhotoSource
from tests.fakes.household import HouseholdIds
from tests.fakes.plugin_core import FakeWorld
from tests.web.conftest import HELPER_TELEGRAM_ID, Web, png_bytes


async def test_me_for_the_admin_and_a_helper(web: Web) -> None:
    helper = await web.helper()
    app = web.build()
    async with web.client(app) as http:
        admin = (await http.get("/api/me", headers=web.auth())).json()
        other = (await http.get("/api/me", headers=web.auth(HELPER_TELEGRAM_ID))).json()
    assert admin["member"]["display_name"] == "Admin" and admin["is_admin"] is True
    assert other["member"] == {"member_id": helper.member_id, "display_name": "Helper"}
    assert (other["role"], other["is_admin"]) == ("helper", False)
    assert admin["time_zone"] == "Europe/Berlin"
    assert admin["today"] == "2026-12-01"  # 05:00 UTC is 06:00 in Berlin


async def test_household_summary_matches_the_services(
    web: Web, fake_services: FakeWorld, canonical_household: HouseholdIds
) -> None:
    services, today = fake_services.services, date(2026, 12, 1)
    app = web.build()
    async with web.client(app) as http:
        response = await http.get("/api/household", headers=web.auth())
    body = response.json()
    assert response.status_code == 200
    plants = await services.inventory.plants()
    due = await services.tasks.due_on(today)
    assert body["plants"]["total"] == len(plants) > 0
    assert body["plants"]["healthy"] + body["plants"]["stressed"] + body["plants"][
        "critical"
    ] == len(plants)
    assert body["rooms"] == len(await services.inventory.rooms()) > 0
    assert body["due_today"] == len(due)
    assert body["must_do_today"] == sum(o.latest_on <= today for o in due)
    assert body["attention"] == len(await fake_services.engine.attention())
    assert body["missing_facts"] == await services.inventory.missing_fact_count()
    assert body["location_set"] == (await services.household.location() is not None)
    assert set(body) == {
        "plants", "rooms", "due_today", "must_do_today", "attention", "next_care_day",
        "next_care_day_plant_count", "missing_facts", "location_set", "report_unseen",
    }  # fmt: skip


async def test_household_needs_authentication(web: Web) -> None:
    app = web.build()
    async with web.client(app) as http:
        assert (await http.get("/api/household")).status_code == 401
        assert (await http.get("/api/attributions")).status_code == 401


async def test_attributions(web: Web) -> None:
    app = web.build()
    async with web.client(app) as http:
        body = (await http.get("/api/attributions", headers=web.auth())).json()
    assert body == {
        "weather": "Weather data by Open-Meteo.com",
        "climate": "Generated using Copernicus Climate Change Service information",
    }


async def add_photo(web: Web) -> int:
    attachment = await web.world.services.photos.add(
        await web.admin(), None, png_bytes(), source=PhotoSource.timeline, operation_id="web-test:1"
    )
    return attachment.id


async def test_photo_bytes_need_the_header_and_never_carry_a_url(web: Web) -> None:
    photo_id = await add_photo(web)
    app = web.build()
    async with web.client(app) as http:
        for size in ("thumbnail", "1568"):
            response = await http.get(f"/api/photos/{photo_id}/{size}", headers=web.auth())
            assert response.status_code == 200
            assert response.headers["content-type"] == "image/png"
            assert response.headers["cache-control"] == "no-store"
            assert response.content[:8] == b"\x89PNG\r\n\x1a\n"
            assert int(response.headers["content-length"]) == len(response.content)
            assert "location" not in response.headers
        bare = await http.get(f"/api/photos/{photo_id}/thumbnail")
        in_query = await http.get(
            f"/api/photos/{photo_id}/thumbnail", params={"initData": web.init_data()}
        )
    assert bare.status_code == in_query.status_code == 401
    assert bare.content.startswith(b"{")  # JSON error, never image bytes
    assert in_query.content.startswith(b"{")


async def test_photo_not_found_and_other_sizes_are_404(web: Web) -> None:
    photo_id = await add_photo(web)
    app = web.build()
    async with web.client(app) as http:
        missing = await http.get("/api/photos/9999/thumbnail", headers=web.auth())
        original = await http.get(f"/api/photos/{photo_id}/original", headers=web.auth())
        big = await http.get(f"/api/photos/{photo_id}/2576", headers=web.auth())
    assert missing.status_code == 404
    assert missing.json()["entity"] == "attachment" and missing.json()["id"] == 9999
    assert original.json() == big.json() == {"error": "not_found", "entity": "route", "id": None}


async def test_helper_may_read_photos(web: Web) -> None:
    photo_id = await add_photo(web)
    await web.helper()
    app = web.build()
    async with web.client(app) as http:
        response = await http.get(
            f"/api/photos/{photo_id}/thumbnail", headers=web.auth(HELPER_TELEGRAM_ID)
        )
    assert response.status_code == 200

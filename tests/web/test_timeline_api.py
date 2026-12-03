from __future__ import annotations

from datetime import timedelta

import pytest

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import CareKind, PhotoSource, PlantStatus, StatusSource
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import CareInput, UndoTarget
from tests.fakes.household import HouseholdIds
from tests.fakes.plugin_core import FakeWorld
from tests.web.conftest import Web, png_bytes
from tests.web.screen_fixtures import Json, Screens, assert_no_credentials, make_screens


@pytest.fixture
async def screens(web: Web, fake_services: FakeWorld, canonical_household: HouseholdIds) -> Screens:
    return await make_screens(web, fake_services, canonical_household)


async def timeline(screens: Screens, key: str, who: str = "admin") -> Json:
    async with screens.session("helper" if who == "helper" else "admin") as api:
        body: Json = await api.ok(await api.get(f"/api/plants/{screens.ids[key]}/timeline"))
    return body


async def test_photos_status_changes_and_care_are_ordered_by_when_they_happened(
    screens: Screens,
) -> None:
    world, pid = screens.world, PlantId(screens.ids["monstera"])
    admin, clock = await world.admin(), world.clock
    photo = await world.services.photos.add(
        admin, pid, png_bytes(), source=PhotoSource.timeline, operation_id="p:1"
    )
    clock.advance(timedelta(hours=1))
    await world.services.care.log_care(
        admin, pid, CareInput(kind=CareKind.water), operation_id="c:1"
    )
    clock.advance(timedelta(hours=1))
    await world.services.health.set_status(
        admin, pid, PlantStatus.stressed, reason="drooping", source=StatusSource.admin
    )
    body = await timeline(screens, "monstera")
    assert [i["type"] for i in body["items"]] == ["photo", "care", "status"]
    first, second, third = body["items"]
    assert (first["attachment_id"], first["source"], first["uploader"]["display_name"]) == (
        photo.id,
        "timeline",
        "Alex",
    )
    assert second["entry"]["kind"] == "water" and second["entry"]["record"]["kind"] == "care"
    assert (third["old_status"], third["new_status"], third["reason"]) == (
        "healthy",
        "stressed",
        "drooping",
    )
    assert third["source"] == "admin" and third["member"]["display_name"] == "Alex"
    assert [i["happened_at"] for i in body["items"]] == sorted(
        i["happened_at"] for i in body["items"]
    )
    assert body["truncated"] is False and body["plant_id"] == pid


async def test_things_at_the_same_instant_list_the_status_first_then_care_then_the_photo(
    screens: Screens,
) -> None:
    world, pid = screens.world, PlantId(screens.ids["monstera"])
    admin = await world.admin()
    await world.services.photos.add(
        admin, pid, png_bytes(), source=PhotoSource.chat, operation_id="p:1"
    )
    await world.services.care.log_care(
        admin, pid, CareInput(kind=CareKind.mist), operation_id="c:1"
    )
    await world.services.health.set_status(
        admin, pid, PlantStatus.stressed, reason="x", source=StatusSource.admin
    )
    body = await timeline(screens, "monstera")
    assert [i["type"] for i in body["items"]] == ["status", "care", "photo"]


async def test_the_system_has_no_member_and_voided_care_is_left_out(screens: Screens) -> None:
    world, pid = screens.world, PlantId(screens.ids["monstera"])
    admin = await world.admin()
    await world.services.health.set_status(
        SYSTEM, pid, PlantStatus.stressed, reason="diagnosis", source=StatusSource.diagnosis
    )
    logged = await world.services.care.log_care(
        admin, pid, CareInput(kind=CareKind.mist), operation_id="c:1"
    )
    await world.services.care.undo(admin, UndoTarget(kind="care", id=logged.entry.id))
    body = await timeline(screens, "monstera")
    assert [i["type"] for i in body["items"]] == ["status"]
    assert body["items"][0]["member"] is None and body["items"][0]["source"] == "diagnosis"


async def test_only_the_newest_items_are_kept_when_there_are_too_many(
    screens: Screens, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("plantnurse.web.api.timeline.TIMELINE_LIMIT", 3)
    world, pid = screens.world, PlantId(screens.ids["monstera"])
    admin = await world.admin()
    for n in range(5):
        await world.services.care.log_care(
            admin, pid, CareInput(kind=CareKind.mist, amount_ml=n + 1), operation_id=f"c:{n}"
        )
        world.clock.advance(timedelta(minutes=1))
    body = await timeline(screens, "monstera")
    assert body["truncated"] is True
    assert [i["entry"]["amount_ml"] for i in body["items"]] == [
        3,
        4,
        5,
    ]  # the newest three, oldest first
    monkeypatch.setattr("plantnurse.web.api.timeline.TIMELINE_LIMIT", 5)
    assert (await timeline(screens, "monstera"))["truncated"] is False


async def test_photos_are_ids_never_urls_and_nothing_carries_a_credential(screens: Screens) -> None:
    world, pid = screens.world, PlantId(screens.ids["monstera"])
    await world.services.photos.add(
        await world.admin(), pid, png_bytes(), source=PhotoSource.timeline, operation_id="p:1"
    )
    body = await timeline(screens, "monstera")
    assert set(body["items"][0]) == {
        "type",
        "happened_at",
        "attachment_id",
        "source",
        "view_type",
        "uploader",
    }
    assert_no_credentials(body)


async def test_an_unknown_plant_is_404_and_a_helper_may_read(screens: Screens, web: Web) -> None:
    assert (await timeline(screens, "aloe", "helper"))["items"] == []
    async with screens.session() as api:
        missing = await api.get("/api/plants/9999/timeline")
    assert missing.status_code == 404 and missing.json()["entity"] == "plant"
    async with web.client(screens.app) as http:
        assert (await http.get(f"/api/plants/{screens.ids['fern']}/timeline")).status_code == 401

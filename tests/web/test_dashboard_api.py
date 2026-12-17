from __future__ import annotations

from datetime import date, timedelta

import pytest

from plantnurse.domain.enums import ClaimState, TaskKind, TaskOrigin, UrgentAlertKind
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.nudges import FrostPayload
from plantnurse.domain.services import SettingsUpdate
from tests.fakes.household import HouseholdIds
from tests.fakes.plugin_core import FakeWorld
from tests.web.conftest import Web
from tests.web.screen_fixtures import Json, Screens, make_screens, make_task, weather_day

TODAY = date(2026, 12, 1)


@pytest.fixture
async def screens(web: Web, fake_services: FakeWorld, canonical_household: HouseholdIds) -> Screens:
    return await make_screens(web, fake_services, canonical_household)


async def task(screens: Screens, key: str, kind: TaskKind, due_on: date = TODAY) -> OccurrenceId:
    return await screens.world.engine_arrange.occurrence(PlantId(screens.ids[key]), kind, due_on)


def by_kind(body: Json) -> dict[str, Json]:
    return {item["kind"]: item for item in body["due"]}


async def test_due_items_are_the_open_occurrences_of_today_with_their_own_responses(
    screens: Screens,
) -> None:
    water = await task(screens, "monstera", TaskKind.water)
    rotate = await task(screens, "sansevieria", TaskKind.rotate)
    async with screens.session() as api:
        body = await api.ok(await api.get("/api/dashboard"))
    items = by_kind(body)
    assert body["today"] == "2026-12-01"
    assert {i["occurrence_id"] for i in body["due"]} == {water, rotate}
    assert items["water"]["plant"] == {
        "plant_id": screens.ids["monstera"],
        "nickname": "Monstera",
        "status": "healthy",
    }
    assert (items["water"]["room_id"], items["water"]["room_name"]) == (
        screens.ids["living_room"],
        "Living room",
    )
    assert [o["label"] for o in items["water"]["responses"]] == [
        "Watered",
        "Not yet: moist",
        "Not yet: wet",
    ]
    assert [o["label"] for o in items["rotate"]["responses"]] == ["Done"]
    revision = (
        await screens.world.services.inventory.plant(PlantId(screens.ids["monstera"]))
    ).care_state_revision
    assert items["water"]["care_state_revision"] == revision
    assert items["water"]["snooze_to"] == "2026-12-02"  # the engine allows a snooze here
    assert (items["water"]["can_claim"], items["rotate"]["can_claim"]) == (True, False)


async def test_early_decision_item_stays_off_today_until_its_due_day(screens: Screens) -> None:
    early = await make_task(screens, "monstera", TaskKind.water, TODAY + timedelta(days=1))
    chore = await make_task(
        screens,
        "sansevieria",
        TaskKind.rotate,
        TODAY + timedelta(days=1),
        origin=TaskOrigin.recurrence,
    )
    occ = await screens.world.services.tasks.get(early)
    assert occ.includes(TODAY)  # the window alone would list it: only on_today_list leaves it out
    async with screens.session() as api:
        before = await api.ok(await api.get("/api/dashboard"))
        household = await api.ok(await api.get("/api/household"))
        screens.web.clock.advance(timedelta(days=1))
        after = await api.ok(await api.get("/api/dashboard"))
    assert {i["occurrence_id"] for i in before["due"]} == {chore}
    assert household["due_today"] == 1
    assert early in {i["occurrence_id"] for i in after["due"]}


async def test_due_items_list_must_do_first_then_by_plant_name(screens: Screens) -> None:
    await task(screens, "fern", TaskKind.rotate)
    await task(screens, "monstera", TaskKind.rotate)
    overdue = await task(screens, "orchid", TaskKind.water, TODAY - timedelta(days=3))
    async with screens.session() as api:
        body = await api.ok(await api.get("/api/dashboard"))
    assert [i["plant"]["nickname"] for i in body["due"]] == ["Orchid", "Fern", "Monstera"]
    first = body["due"][0]
    assert first["occurrence_id"] == overdue
    assert (first["must_do"], first["overdue"]) == (True, True)
    assert all(not i["must_do"] and not i["overdue"] for i in body["due"][1:])


async def test_nothing_due_still_carries_upcoming_for_the_next_care_day(screens: Screens) -> None:
    await task(screens, "monstera", TaskKind.water, TODAY + timedelta(days=4))
    expected = await screens.world.engine.upcoming(TODAY, 14)
    async with screens.session() as api:
        body = await api.ok(await api.get("/api/dashboard"))
    assert body["due"] == []
    upcoming = body["upcoming"]
    assert expected.next_care_day is not None
    assert upcoming["next_care_day"] == expected.next_care_day.isoformat()
    assert upcoming["next_care_day_plant_count"] == expected.next_care_day_plant_count > 0
    assert [d["day"] for d in upcoming["days"]] == [d.day.isoformat() for d in expected.days]
    assert len(upcoming["days"]) == 14


async def test_upcoming_lists_each_plant_by_next_date_with_unknown_last(screens: Screens) -> None:
    await task(screens, "sansevieria", TaskKind.rotate, TODAY + timedelta(days=5))
    await task(screens, "monstera", TaskKind.water, TODAY + timedelta(days=2))
    engine_view = {p.plant_id: p for p in (await screens.world.engine.upcoming(TODAY, 14)).plants}
    async with screens.session() as api:
        body = await api.ok(await api.get("/api/dashboard"))
    rows = body["upcoming"]["per_plant"]
    assert {r["plant"]["plant_id"] for r in rows} == set(engine_view)
    for row in rows:  # what the engine says, not recomputed
        said = engine_view[row["plant"]["plant_id"]]
        assert row["next_kind"] == (said.next_kind.value if said.next_kind else None)
        assert row["next_on"] == (said.next_on.isoformat() if said.next_on else None)
        assert row["is_estimate"] == said.is_estimate
    keys = [
        (r["next_on"] is None, r["next_on"] or "", r["plant"]["nickname"].casefold()) for r in rows
    ]
    assert keys == sorted(keys)
    assert sum(r["next_on"] is not None for r in rows) >= 2


async def test_weather_line_is_ready_with_a_summary_or_not_available_with_its_reason(
    screens: Screens,
) -> None:
    async with screens.session() as api:
        missing = (await api.ok(await api.get("/api/dashboard")))["weather"]
        weather_day(screens.weather, TODAY)
        ready = (await api.ok(await api.get("/api/dashboard")))["weather"]
    assert missing == {"state": "not_available", "summary": None, "reason": "not_computed"}
    assert (ready["state"], ready["reason"]) == ("ready", None)
    assert ready["summary"]["local_date"] == "2026-12-01"
    assert ready["summary"]["condition"] == "clear"


async def test_attention_keeps_the_engines_order_by_severity(screens: Screens) -> None:
    expected = await screens.world.engine.attention()
    async with screens.session() as api:
        body = await api.ok(await api.get("/api/dashboard"))
    shown = body["attention"]
    assert [a["plant"]["plant_id"] for a in shown] == [a.plant_id for a in expected]
    assert [a["rank"] for a in shown] == sorted(a["rank"] for a in shown)
    assert shown[0]["plant"]["nickname"] == "Calathea" and shown[0]["reasons"] == ["critical"]


async def test_open_urgent_alerts_are_listed_newest_first(screens: Screens) -> None:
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
        world.clock.advance(timedelta(minutes=1))
    async with screens.session() as api:
        body = await api.ok(await api.get("/api/dashboard"))
    assert [a["plant"]["nickname"] for a in body["alerts"]] == ["Rosemary", "Basil"]
    assert body["alerts"][0]["kind"] == "frost" and body["alerts"][0]["acknowledged_at"] is None


async def test_a_claim_shows_who_is_on_it_and_who_may_release_it(screens: Screens) -> None:
    occurrence = await task(screens, "monstera", TaskKind.water)
    helper = await screens.world.services.users.resolve(100002)
    await screens.world.services.tasks.claim(helper, occurrence)
    async with screens.session("admin") as admin_api, screens.session("helper") as helper_api:
        as_admin = (await admin_api.ok(await admin_api.get("/api/dashboard")))["due"][0]
        as_helper = (await helper_api.ok(await helper_api.get("/api/dashboard")))["due"][0]
    claim = as_admin["claim"]
    assert claim["claimant"]["display_name"] == "Anna" and claim["state"] == ClaimState.active
    assert (as_admin["can_claim"], as_admin["can_release_claim"]) == (False, False)
    assert (as_helper["can_claim"], as_helper["can_release_claim"]) == (False, True)


async def test_a_task_that_cannot_be_snoozed_offers_no_snooze_date(screens: Screens) -> None:
    await task(screens, "fern", TaskKind.check)  # a stressed plant's check: the engine says no
    async with screens.session() as api:
        body = await api.ok(await api.get("/api/dashboard"))
    assert by_kind(body)["check"]["snooze_to"] is None


async def test_the_dashboard_is_open_to_any_member_and_closed_to_everyone_else(
    web: Web, screens: Screens
) -> None:
    async with screens.session("helper") as helper_api:
        assert (await helper_api.get("/api/dashboard")).status_code == 200
    async with web.client(screens.app) as http:
        assert (await http.get("/api/dashboard")).status_code == 401
        stranger = await http.get("/api/dashboard", headers=web.auth(999_999))
    assert stranger.status_code == 403 and stranger.json() == {"error": "not_a_member"}


async def test_next_care_day_is_never_today_when_an_early_item_hides_from_today(
    screens: Screens,
) -> None:
    admin = await screens.world.admin()
    await screens.world.services.household.update_settings(
        admin, SettingsUpdate(preferred_care_days=(TODAY.isoweekday(),))
    )
    early = await make_task(screens, "monstera", TaskKind.water, TODAY + timedelta(days=1))
    async with screens.session() as api:
        body = await api.ok(await api.get("/api/dashboard"))
    assert early not in [i["occurrence_id"] for i in body["due"]]
    async with screens.session() as api:
        household = await api.ok(await api.get("/api/household"))
    # the early item's own window opens on a later care day (2026-12-03); today is skipped
    for shown in (body["upcoming"], household):
        assert shown["next_care_day"] == "2026-12-03"
        assert shown["next_care_day_plant_count"] == 1


async def test_next_care_day_skips_a_day_holding_only_plants_already_due(screens: Screens) -> None:
    due_id = await make_task(screens, "monstera", TaskKind.water, TODAY)
    await make_task(screens, "sansevieria", TaskKind.water, TODAY + timedelta(days=6))
    engine_days = (await screens.world.engine.upcoming(TODAY, 14)).days
    async with screens.session() as api:
        body = await api.ok(await api.get("/api/dashboard"))
        household = await api.ok(await api.get("/api/household"))
    assert [i["occurrence_id"] for i in body["due"]] == [due_id]
    # the engine's first care days after today (12-02 to 12-04) hold only the plant already due
    assert [d.plant_ids for d in engine_days[1:4]] == [(1,)] * 3
    # 12-07 holds both plants; only the one not in due counts
    for shown in (body["upcoming"], household):
        assert shown["next_care_day"] == "2026-12-07"
        assert shown["next_care_day_plant_count"] == 1


async def test_an_unconfirmed_claim_is_not_offered_to_others_but_to_its_claimant(
    screens: Screens,
) -> None:
    occurrence = await task(screens, "monstera", TaskKind.water)
    services = screens.world.services
    helper = await services.users.resolve(100002)
    await services.tasks.claim(helper, occurrence)
    screens.web.clock.advance(timedelta(hours=2))
    await services.tasks.expire_claims(screens.web.clock.now())
    async with screens.session("admin") as admin_api, screens.session("helper") as helper_api:
        as_admin = (await admin_api.ok(await admin_api.get("/api/dashboard")))["due"][0]
        as_helper = (await helper_api.ok(await helper_api.get("/api/dashboard")))["due"][0]
    assert as_admin["claim"]["state"] == ClaimState.expired_unconfirmed
    assert as_admin["can_claim"] is False
    assert (as_helper["can_claim"], as_helper["can_release_claim"]) == (True, False)

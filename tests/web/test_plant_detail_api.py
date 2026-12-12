from __future__ import annotations

from datetime import date, timedelta

import pytest

from plantnurse.domain.enums import (
    CareKind,
    CheckKind,
    DecisionAction,
    PhotoSource,
    ProfileSource,
    ReadingLevel,
    TaskKind,
    UrgentAlertKind,
)
from plantnurse.domain.ids import PlantId, SpeciesKey
from plantnurse.domain.nudges import FrostPayload
from plantnurse.domain.services import CareInput, PlantFactsUpdate, ReadingInput, UndoTarget
from tests.fakes.engine import GENERIC_PROFILE
from tests.fakes.factories import decision
from tests.fakes.household import HouseholdIds
from tests.fakes.plugin_core import FakeWorld
from tests.web.conftest import Web, png_bytes
from tests.web.screen_fixtures import (
    Json,
    Screens,
    assert_no_credentials,
    make_screens,
    script_months,
)

TODAY = date(2026, 12, 1)


@pytest.fixture
async def screens(web: Web, fake_services: FakeWorld, canonical_household: HouseholdIds) -> Screens:
    return await make_screens(web, fake_services, canonical_household)


async def detail(screens: Screens, key: str, who: str = "admin") -> Json:
    async with screens.session("helper" if who == "helper" else "admin") as api:
        body: Json = await api.ok(await api.get(f"/api/plants/{screens.ids[key]}"))
    return body


async def test_facts_placement_advice_and_wording_come_from_the_services(screens: Screens) -> None:
    ids, world = screens.ids, screens.world
    pid = PlantId(ids["monstera"])
    await world.engine_arrange.occurrence(pid, TaskKind.water, TODAY)
    body = await detail(screens, "monstera")
    facts, placement = body["facts"], body["placement"]
    assert facts["plant"] == {"plant_id": pid, "nickname": "Monstera", "status": "healthy"}
    assert (facts["species_key"], facts["medium"], facts["archived"]) == (
        "monstera deliciosa",
        "soil",
        False,
    )
    assert facts["added_by"]["display_name"] == "Alex"
    plant = await world.services.inventory.plant(pid)
    assert (facts["revision"], facts["care_state_revision"]) == (
        plant.revision,
        plant.care_state_revision,
    )
    assert (placement["room_name"], placement["room_kind"], placement["height_preset"]) == (
        "Living room",
        "indoor",
        "floor",
    )
    assert placement["height_is_estimate"] is False  # a preset is not a default
    advice = await world.engine.guarded_advice(pid)
    assert body["advice"]["advice"]["action"] == advice.action.value
    assert body["advice"]["advice"]["technique"] == advice.technique
    wording = await world.advisor.check_wording(pid)
    assert wording is not None and body["check"]["check_kind"] == wording.check_kind.value
    assert [a["label"] for a in body["check"]["answers"]] == [a.label for a in wording.answers]
    assert [i["kind"] for i in body["items"]] == ["water"]
    assert body["quick_care"] == ["water", "feed", "mist", "rotate", "clean_leaves"]


async def test_the_pot_and_plant_sizes_come_from_the_plant(screens: Screens) -> None:
    pid = PlantId(screens.ids["monstera"])
    body = await detail(screens, "monstera")
    assert (body["facts"]["pot_height_cm"], body["facts"]["plant_height_cm"]) == (None, None)
    await screens.world.services.inventory.update_facts(
        await screens.world.admin(),
        pid,
        PlantFactsUpdate(pot_diameter_cm=18, pot_height_cm=16, plant_height_cm=60),
    )
    facts = (await detail(screens, "monstera"))["facts"]
    assert (facts["pot_diameter_cm"], facts["pot_height_cm"], facts["plant_height_cm"]) == (
        18,
        16,
        60,
    )


async def test_standing_risks_and_best_spot_are_the_advisors_words_unchanged(
    screens: Screens,
) -> None:
    world, pid = screens.world, PlantId(screens.ids["calathea"])
    await world.advisor_arrange.settle()
    risks = await world.advisor.standing_risks(pid)
    best = await world.advisor.best_spot(pid)
    body = await detail(screens, "calathea")
    assert risks and [r["risk_id"] for r in body["standing_risks"]] == [r.risk_id for r in risks]
    assert body["standing_risks"][0]["fix"] == risks[0].fix
    assert body["standing_risks"][0]["explanation"] == risks[0].explanation
    assert (
        body["best_spot"]["text"] == best.text
        and body["best_spot"]["outcome"] == best.outcome.value
    )


async def test_the_light_verdict_has_the_numbers_behind_it_and_marks_estimates(
    screens: Screens,
) -> None:
    pid = screens.ids["monstera"]
    script_months(screens.light, pid, (1, 1, 2, 3, 4, 5, 5, 4, 3, 2, 1, 1))
    light = (await detail(screens, "monstera"))["light"]
    assert light["state"] == "ready" and light["reason"] is None
    assert light["light_class"] == "medium" and light["thresholds"] == {
        "survival": 1.0,
        "good_growth": 3.0,
    }
    assert light["basis_dli"] == pytest.approx(4.0)  # the mean of 5, 5, 4, 4, 3, 3
    assert light["band"] == "good" and light["scorch"] is False
    assert light["thresholds_are_estimate"] is True  # the canonical profiles are generic
    assert light["height_is_estimate"] is True  # the fake's heights are defaults


async def test_thresholds_of_a_reviewed_profile_are_not_marked_as_estimates(
    screens: Screens,
) -> None:
    reviewed = GENERIC_PROFILE.model_copy(
        update={
            "species_key": SpeciesKey("monstera deliciosa"),
            "reviewed": True,
            "source": ProfileSource.seed,
        }
    )
    screens.world.profiles.put(reviewed)
    light = (await detail(screens, "monstera"))["light"]
    assert light["state"] == "ready" and light["thresholds_are_estimate"] is False


async def test_an_unknown_species_gets_no_verdict_and_says_so(screens: Screens) -> None:
    light = (await detail(screens, "unknown_plant"))["light"]
    assert light == {
        "state": "species_unknown", "reason": None, "band": None, "scorch": None,
        "basis_dli": None, "light_class": None, "sun_tolerance": None, "thresholds": None,
        "thresholds_are_estimate": False, "height_is_estimate": False,
    }  # fmt: skip


async def test_a_verdict_that_cannot_be_made_gives_its_reason(screens: Screens) -> None:
    await screens.light.arrange.clear_location()
    light = (await detail(screens, "monstera"))["light"]
    assert (light["state"], light["reason"], light["band"]) == (
        "not_available",
        "no_location",
        None,
    )


async def test_recent_care_and_readings_newest_first_with_undo_for_the_one_who_recorded_them(
    screens: Screens,
) -> None:
    world, pid = screens.world, PlantId(screens.ids["monstera"])
    admin = await world.admin()
    care, clock = world.services.care, world.clock
    await care.log_care(admin, pid, CareInput(kind=CareKind.mist), operation_id="t:1")
    clock.advance(timedelta(minutes=2))
    await care.log_care(
        admin, pid, CareInput(kind=CareKind.water, amount_ml=500), operation_id="t:2"
    )
    await care.record_reading(
        admin, pid, ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.moist)
    )
    as_admin = await detail(screens, "monstera")
    as_helper = await detail(screens, "monstera", "helper")
    entries = as_admin["recent_care"]
    assert [e["kind"] for e in entries] == ["water", "mist"]
    assert entries[0]["amount_ml"] == 500 and entries[0]["member"]["display_name"] == "Alex"
    assert entries[0]["origin"] == "app" and entries[0]["occurrence_id"] is None
    assert entries[0]["record"]["kind"] == "care" and entries[0]["record"]["undo_until"] is not None
    assert as_admin["recent_readings"][0]["level"] == "moist"
    assert as_admin["recent_readings"][0]["meaning"] == "not_ready"
    assert as_admin["recent_readings"][0]["record"]["undo_until"] is not None
    assert all(
        e["record"]["undo_until"] is None for e in as_helper["recent_care"]
    )  # not Anna's own
    clock.advance(timedelta(minutes=11))
    later = await detail(screens, "monstera")
    assert all(e["record"]["undo_until"] is None for e in later["recent_care"])


async def test_voided_entries_are_not_listed(screens: Screens) -> None:
    world, pid = screens.world, PlantId(screens.ids["monstera"])
    admin = await world.admin()
    logged = await world.services.care.log_care(
        admin, pid, CareInput(kind=CareKind.mist), operation_id="t:1"
    )
    await world.services.care.undo(admin, UndoTarget(kind="care", id=logged.entry.id))
    assert (await detail(screens, "monstera"))["recent_care"] == []


async def test_the_decision_is_current_or_the_latest_older_one(screens: Screens) -> None:
    world, pid = screens.world, screens.ids["monstera"]
    assert (await detail(screens, "monstera"))["decision"] is None
    await world.decisions_arrange.store(
        decision(
            plant_id=pid,
            action=DecisionAction.skip,
            local_date=TODAY - timedelta(days=9),
            review_days=3,
        )
    )
    older = (await detail(screens, "monstera"))["decision"]
    assert older["is_current"] is False and older["decision"]["action"] == "skip"
    await world.decisions_arrange.store(
        decision(plant_id=pid, action=DecisionAction.water, local_date=TODAY)
    )
    current = (await detail(screens, "monstera"))["decision"]
    assert current["is_current"] is True and current["decision"]["action"] == "water"
    assert current["decision"]["reason"]


async def test_only_this_plants_open_alerts_are_shown(screens: Screens) -> None:
    world, ids = screens.world, screens.ids
    await world.urgent.raise_alert(
        "frost:basil",
        UrgentAlertKind.frost,
        (PlantId(ids["basil"]),),
        FrostPayload(forecast_min_c=-1.0, species_min_c=None, first_cold_hour=world.clock.now()),
    )
    basil = (await detail(screens, "basil"))["alerts"]
    assert [a["kind"] for a in basil] == ["frost"] and basil[0]["plant"]["nickname"] == "Basil"
    assert (await detail(screens, "monstera"))["alerts"] == []


async def test_the_latest_photo_is_an_id_and_no_response_carries_a_url_or_credential(
    screens: Screens,
) -> None:
    world, pid = screens.world, PlantId(screens.ids["monstera"])
    admin = await world.admin()
    photos = world.services.photos
    await photos.add(admin, pid, png_bytes(), source=PhotoSource.timeline, operation_id="p:1")
    world.clock.advance(timedelta(minutes=1))
    second = await photos.add(
        admin, pid, png_bytes(), source=PhotoSource.timeline, operation_id="p:2"
    )
    body = await detail(screens, "monstera")
    assert body["facts"]["latest_photo_id"] == second.id
    assert_no_credentials(body)


async def test_an_archived_plant_can_still_be_read_without_engine_advice(screens: Screens) -> None:
    world, pid = screens.world, PlantId(screens.ids["monstera"])
    await world.services.inventory.archive(await world.admin(), pid)
    body = await detail(screens, "monstera")
    assert body["facts"]["archived"] is True
    assert body["advice"] is None  # the engine advises active plants only
    best = await world.advisor.best_spot(pid)
    wording = await world.advisor.check_wording(pid)
    assert body["best_spot"]["text"] == best.text  # the advisor answers for archived plants too
    assert wording is not None and body["check"]["check_kind"] == wording.check_kind.value
    assert [r["risk_id"] for r in body["standing_risks"]] == [
        r.risk_id for r in await world.advisor.standing_risks(pid)
    ]


async def test_an_unknown_plant_is_404_and_any_member_may_read(screens: Screens, web: Web) -> None:
    async with screens.session("helper") as api:
        missing = await api.get("/api/plants/9999")
        known = await api.get(f"/api/plants/{screens.ids['fern']}")
    assert missing.status_code == 404 and missing.json()["entity"] == "plant"
    assert known.status_code == 200
    async with web.client(screens.app) as http:
        assert (await http.get(f"/api/plants/{screens.ids['fern']}")).status_code == 401


async def test_the_plant_list_is_by_name_without_archived_plants(screens: Screens) -> None:
    world = screens.world
    await world.services.inventory.archive(await world.admin(), PlantId(screens.ids["aloe"]))
    async with screens.session("helper") as api:
        body = await api.ok(await api.get("/api/plants"))
    names = [p["plant"]["nickname"] for p in body["plants"]]
    assert names == sorted(names, key=str.casefold) and "Aloe" not in names
    assert len(names) == len(await world.services.inventory.plants()) == 11
    basil = next(p for p in body["plants"] if p["plant"]["nickname"] == "Basil")
    assert basil["outdoor"] is True and basil["room_name"] == "Balcony"
    fern = next(p for p in body["plants"] if p["plant"]["nickname"] == "Fern")
    assert (fern["room_id"], fern["species_name"]) == (
        screens.ids["bedroom"],
        "Nephrolepis exaltata",
    )

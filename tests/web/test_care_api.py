from __future__ import annotations

import itertools
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    AdminNoticeKind,
    CareKind,
    CheckKind,
    ReadingLevel,
    TaskKind,
    TaskResponse,
    TaskState,
    UrgentAlertKind,
)
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.nudges import FrostPayload, SpendThresholdPayload
from plantnurse.domain.services import TASK_RESPONSES, CompletionInput, ReadingInput
from tests.fakes.household import HouseholdIds
from tests.fakes.plugin_core import FakeWorld
from tests.web.conftest import Web
from tests.web.room_fixtures import placement_in
from tests.web.screen_fixtures import (
    Json,
    ScreenApi,
    Screens,
    assert_no_credentials,
    make_screens,
    make_task,
)

TODAY = date(2026, 12, 1)
ANNA = 100002
_operations = itertools.count(1)


@pytest.fixture
async def screens(web: Web, fake_services: FakeWorld, canonical_household: HouseholdIds) -> Screens:
    return await make_screens(web, fake_services, canonical_household)


def op() -> str:
    return f"web:test-{next(_operations)}"


async def board_item(api: ScreenApi, occurrence_id: int) -> Json:
    """The task as the dashboard shows it: the screen the member is looking at."""
    body = await api.ok(await api.get("/api/dashboard"))
    return next(i for i in body["due"] if i["occurrence_id"] == occurrence_id)


def answer_body(item: Json, label: str, **more: Any) -> Json:
    """The request for tapping the option with this label on a screen that showed this item."""
    option = next(o for o in item["responses"] if o["label"] == label)
    body: Json = {
        "seen_care_revision": item["care_state_revision"],
        "response": option["response"],
        "operation_id": op(),
    }
    for field in ("check_kind", "level", "observation"):
        if option[field] is not None:
            body[field] = option[field]
    return {**body, **more}


async def tap(api: ScreenApi, item: Json, label: str, **more: Any) -> httpx.Response:
    return await api.post(
        f"/api/occurrences/{item['occurrence_id']}/complete", answer_body(item, label, **more)
    )


async def care_kinds(screens: Screens, key: str) -> list[str]:
    entries = await screens.world.services.care.entries(PlantId(screens.ids[key]))
    return sorted(e.kind.value for e in entries)


# --- the same rules as Telegram ---------------------------------------------------------------


async def test_a_ready_reading_opens_a_watering_and_logging_it_starts_a_new_cycle(
    screens: Screens,
) -> None:
    pid, care = PlantId(screens.ids["monstera"]), screens.world.services.care
    async with screens.session() as api:
        read = await api.ok(
            await api.post(
                f"/api/plants/{pid}/readings",
                {"check_kind": "finger_depth", "level": "dry", "operation_id": op()},
            )
        )
        opened = read["opened_watering_id"]
        assert read["meaning"] == "ready" and read["record"]["kind"] == "reading"
        assert read["record"]["undo_until"] is not None
        watering = next(i for i in read["state"]["items"] if i["occurrence_id"] == opened)
        assert (watering["kind"], watering["must_do"]) == ("water", True)
        assert watering["responses"][0]["label"] == "Watered"  # the screen then offers Watered
        assert (await care.care_cycle(pid)).current_reading is not None
        logged = await api.ok(
            await api.post(f"/api/plants/{pid}/care", {"kind": "water", "operation_id": op()})
        )
    assert logged["resolved_occurrence_ids"] == [opened]
    cycle = await care.care_cycle(pid)
    assert cycle.current_reading is None  # a new care cycle starts
    assert cycle.started_by is not None and cycle.started_by.id == logged["record"]["id"]
    assert [i["kind"] for i in logged["state"]["items"] if i["kind"] in ("water", "check")] == []


async def test_a_logged_watering_also_resolves_an_open_check(screens: Screens) -> None:
    check = await make_task(screens, "fern", TaskKind.check)
    async with screens.session() as api:
        logged = await api.ok(
            await api.post(
                f"/api/plants/{screens.ids['fern']}/care", {"kind": "water", "operation_id": op()}
            )
        )
    assert logged["resolved_occurrence_ids"] == [check]
    assert (await screens.world.services.tasks.get(check)).state is TaskState.done


async def test_a_completion_resolves_the_occurrence_as_the_telegram_button_does(
    screens: Screens,
) -> None:
    world = screens.world
    via_web = await make_task(screens, "monstera", TaskKind.rotate)
    via_bot = await make_task(screens, "sansevieria", TaskKind.rotate)
    admin = await world.admin()
    calls = world.services.store.calls
    async with screens.session() as api:
        item = await board_item(api, via_web)
        before = len(calls)
        await api.ok(await tap(api, item, "Done"))
    after_web = calls[before:]
    await world.services.tasks.complete(
        admin, via_bot, 0, CompletionInput(response=TaskResponse.done), operation_id="tg:1"
    )
    assert after_web.count("Tasks.complete") == 1 and after_web.count("Engine.can_complete") == 1
    web_task = await world.services.tasks.get(via_web)
    bot_task = await world.services.tasks.get(via_bot)
    for field in ("state", "response", "resolved_via", "resolved_by", "kind", "origin"):
        assert getattr(web_task, field) == getattr(bot_task, field), field
    assert (web_task.resolved_record or "").split(":")[0] == "care"
    assert (bot_task.resolved_record or "").split(":")[0] == "care"
    assert (
        await care_kinds(screens, "monstera")
        == await care_kinds(screens, "sansevieria")
        == ["rotate"]
    )


async def test_stale_screen_a_wet_reading_by_someone_else_changes_the_advice(
    screens: Screens,
) -> None:
    world, pid = screens.world, PlantId(screens.ids["monstera"])
    water = await make_task(screens, "monstera", TaskKind.water)
    rotate = await make_task(screens, "monstera", TaskKind.rotate)
    async with screens.session() as api:
        water_item, rotate_item = (
            await board_item(api, water),
            await board_item(api, rotate),
        )  # revision N
        anna = await world.services.users.resolve(ANNA)
        await world.services.care.record_reading(
            anna, pid, ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.wet)
        )
        stale = await api.ok(await tap(api, water_item, "Watered"))
        assert stale["outcome"] == "advice_changed" and stale["record"] is None
        assert stale["can_override"] is True  # "I already watered it"
        shown = {e["summary"] for e in stale["evidence"]}
        assert any("wet" in s and "Anna" in s for s in shown), shown
        advice = await world.engine.guarded_advice(pid)
        assert stale["advice"]["advice"]["action"] == advice.action.value != "water"
        assert "Anna" in {m["display_name"] for m in stale["advice"]["members"]}
        assert await care_kinds(screens, "monstera") == []  # nothing was written
        assert water in {i["occurrence_id"] for i in stale["state"]["items"]}
        # The rotation on the same screen still completes.
        rotated = await api.ok(await tap(api, rotate_item, "Done"))
        assert rotated["outcome"] == "completed" and rotated["record"]["kind"] == "care"
        # "I already watered it": the watering is recorded as care that happened.
        override = await api.ok(await tap(api, water_item, "Watered", override_stale=True))
    assert override["outcome"] == "completed"
    assert await care_kinds(screens, "monstera") == ["rotate", "water"]
    entry = next(e for e in await world.services.care.entries(pid) if e.kind is CareKind.water)
    assert (entry.occurrence_id, entry.origin.value) == (water, "task")
    assert (await world.services.tasks.get(water)).state is TaskState.done


async def test_advice_changed_offers_no_override_when_the_task_is_not_a_watering(
    screens: Screens,
) -> None:
    """A rotation is never held back, so only waterings carry the override."""
    rotate = await make_task(screens, "monstera", TaskKind.rotate)
    async with screens.session() as api:
        item = await board_item(api, rotate)
        done = await api.ok(await tap(api, item, "Done"))
    assert (done["outcome"], done["can_override"], done["can_water_too"]) == (
        "completed",
        False,
        False,
    )


async def test_already_resolved_says_who_and_when_and_offers_a_second_watering(
    screens: Screens,
) -> None:
    world, pid = screens.world, PlantId(screens.ids["monstera"])
    water = await make_task(screens, "monstera", TaskKind.water)
    async with screens.session() as api:
        item = await board_item(api, water)
        anna = await world.services.users.resolve(ANNA)
        await world.services.tasks.complete(
            anna, water, 0, CompletionInput(response=TaskResponse.watered), operation_id="tg:1"
        )
        resolved_at = (await world.services.tasks.get(water)).resolved_at
        assert resolved_at is not None
        late = await api.ok(await tap(api, item, "Watered"))
        assert late["outcome"] == "already_resolved" and late["record"] is None
        assert late["resolved_by"]["display_name"] == "Anna"
        assert late["resolved_at"] is not None and late["resolved_at"].startswith(
            resolved_at.strftime("%Y-%m-%dT%H:%M:%S")
        )
        assert late["can_water_too"] is True and late["can_override"] is False
        assert await care_kinds(screens, "monstera") == ["water"]  # still one
        also = await api.ok(
            await api.post(f"/api/plants/{pid}/care", {"kind": "water", "operation_id": op()})
        )  # "I watered it too"
    assert also["record"]["kind"] == "care"
    assert await care_kinds(screens, "monstera") == ["water", "water"]


async def test_an_already_resolved_refill_does_not_offer_a_second_watering(
    screens: Screens,
) -> None:
    world = screens.world
    refill = await make_task(screens, "pothos_reservoir", TaskKind.refill)
    async with screens.session() as api:
        item = await board_item(api, refill)
        await world.services.tasks.complete(
            await world.admin(),
            refill,
            0,
            CompletionInput(response=TaskResponse.watered),
            operation_id="tg:1",
        )
        late = await api.ok(await tap(api, item, "Watered"))
    assert late["outcome"] == "already_resolved" and late["can_water_too"] is False


async def test_an_already_resolved_by_an_admin_cancel_names_the_admin(screens: Screens) -> None:
    world = screens.world
    rotate = await make_task(screens, "monstera", TaskKind.rotate)
    async with screens.session() as api:
        item = await board_item(api, rotate)
        await world.services.tasks.cancel(await world.admin(), rotate, reason="test")
        late = await api.ok(await tap(api, item, "Done"))
    assert late["outcome"] == "already_resolved" and late["resolved_by"]["display_name"] == "Alex"
    assert late["resolved_at"] is not None


async def test_an_already_resolved_by_the_system_has_no_member(screens: Screens) -> None:
    world = screens.world
    rotate = await make_task(screens, "monstera", TaskKind.rotate)
    async with screens.session() as api:
        item = await board_item(api, rotate)
        await world.services.tasks.cancel(SYSTEM, rotate, reason="superseded")
        late = await api.ok(await tap(api, item, "Done"))
    assert late["outcome"] == "already_resolved" and late["resolved_by"] is None
    assert late["resolved_at"] is not None
    assert await care_kinds(screens, "monstera") == []


async def test_the_same_operation_sent_twice_records_one_rotation_and_no_watering(
    screens: Screens,
) -> None:
    rotate = await make_task(screens, "monstera", TaskKind.rotate)
    async with screens.session() as api:
        item = await board_item(api, rotate)
        body = answer_body(item, "Done")
        first = await api.ok(await api.post(f"/api/occurrences/{rotate}/complete", body))
        second = await api.ok(await api.post(f"/api/occurrences/{rotate}/complete", body))
    assert (first["outcome"], second["outcome"]) == ("completed", "completed")
    assert second["record"]["id"] == first["record"]["id"]
    assert await care_kinds(screens, "monstera") == ["rotate"]


async def test_a_care_or_reading_or_growth_replay_returns_the_original_record(
    screens: Screens,
) -> None:
    pid = screens.ids["monstera"]
    async with screens.session() as api:
        results = []
        for path, body in (
            (f"/api/plants/{pid}/care", {"kind": "mist", "operation_id": op()}),
            (
                f"/api/plants/{pid}/readings",
                {"check_kind": "finger_depth", "level": "moist", "operation_id": op()},
            ),
            (f"/api/plants/{pid}/growth", {"note": "a new leaf", "operation_id": op()}),
        ):
            first = await api.ok(await api.post(path, body))
            second = await api.ok(await api.post(path, body))
            results.append((first["record"]["id"], second["record"]["id"]))
    assert all(a == b for a, b in results)
    world = screens.world.services
    assert len(await world.care.entries(PlantId(pid))) == 1
    assert len(await world.care.readings(PlantId(pid))) == 1
    assert len(await world.health.growth(PlantId(pid))) == 1


# --- what each kind of task offers and records ------------------------------------------------

DONE = ["Done"]
CHECKED = ["Nothing found", "Found something"]
OFFERS: list[tuple[TaskKind, str, list[str], str | None, dict[str, str] | None]] = [
    (TaskKind.water, "monstera", ["Watered", "Not yet: moist", "Not yet: wet"], None, None),
    (TaskKind.refill, "pothos_reservoir", ["Watered", "Not yet: reservoir fine"], None, None),
    (TaskKind.check, "fern", ["Dry", "Still moist", "Wet"], None, None),
    (TaskKind.reservoir_check, "pothos_reservoir", ["Empty", "Low", "Fine"], None, None),
    (TaskKind.water_change, "tradescantia_water", DONE, None, None),
    (TaskKind.flush, "monstera", DONE, None, None),
    (TaskKind.rotate, "monstera", DONE, None, None),
    (TaskKind.clean_leaves, "monstera", DONE, None, None),
    (TaskKind.feed, "monstera", DONE, None, None),
    (TaskKind.mist, "monstera", DONE, None, None),
    (TaskKind.humidity_care, "monstera", DONE, None, None),
    (TaskKind.pest_treatment, "monstera", DONE, None, None),
    (TaskKind.isolate, "monstera", DONE, None, None),
    (TaskKind.set_traps, "monstera", DONE, None, None),
    (TaskKind.risk_fix, "monstera", ["Done", "Not now"], None, None),
    (TaskKind.seasonal_advice, "monstera", ["Done", "Not now"], None, None),
    (TaskKind.pest_check, "monstera", CHECKED, None, None),
    (TaskKind.repot_check, "monstera", CHECKED, None, None),
    (TaskKind.pest_inspection, "monstera", CHECKED, None, None),
    (TaskKind.follow_up, "monstera", ["Same", "Better", "Worse", "New growth", "Symptom gone"], None, None),
    (TaskKind.rescue_checkpoint, "monstera", ["Same", "Better", "Worse", "New growth", "Symptom gone"], None, None),
    (TaskKind.photo_request, "monstera", ["Not now"], "send_in_chat", None),
    (TaskKind.intake_question, "monstera", ["Not now"], "answer_in_chat", {"fact": "spot"}),
]  # fmt: skip


@pytest.mark.parametrize(
    ("kind", "key", "labels", "hint", "payload"), OFFERS, ids=lambda v: str(v)[:24]
)
async def test_each_kind_of_task_offers_exactly_its_own_responses_and_rejects_the_rest(
    screens: Screens,
    kind: TaskKind,
    key: str,
    labels: list[str],
    hint: str | None,
    payload: dict[str, str] | None,
) -> None:
    occurrence = await make_task(screens, key, kind, payload=payload)
    async with screens.session() as api:
        item = await board_item(api, occurrence)
        assert [o["label"] for o in item["responses"]] == labels
        assert item["hint"] == hint
        limit = await screens.world.engine.snooze_limit(OccurrenceId(occurrence))
        allowed = limit is not None and TODAY + timedelta(days=1) <= limit
        assert (item["snooze_to"] == "2026-12-02") if allowed else (item["snooze_to"] is None)
        offered = {
            (o["response"], o["check_kind"], o["level"], o["observation"])
            for o in item["responses"]
        }
        for response in TaskResponse:
            if (response.value, None, None, None) in offered:
                continue
            refused = await api.post(
                f"/api/occurrences/{occurrence}/complete",
                {
                    "seen_care_revision": item["care_state_revision"],
                    "response": response.value,
                    "operation_id": op(),
                },
            )
            reason = "not_for_kind" if response not in TASK_RESPONSES[kind] else "not_offered"
            assert refused.status_code == 422, (response, refused.text)
            assert refused.json() == {
                "error": "validation_failed",
                "field": "response",
                "reason": reason,
            }
    assert (
        await screens.world.services.tasks.get(OccurrenceId(occurrence))
    ).state is not TaskState.done
    assert await care_kinds(screens, key) == []


async def test_a_response_that_is_not_among_the_offered_options_is_422(screens: Screens) -> None:
    water = await make_task(screens, "monstera", TaskKind.water)
    follow_up = await make_task(screens, "monstera", TaskKind.follow_up)
    rotate = await make_task(screens, "monstera", TaskKind.rotate)
    base = {"seen_care_revision": 0}
    cases = [
        (
            water,
            {"response": "reading", "check_kind": "finger_depth", "level": "dry"},
        ),  # a ready answer
        (
            water,
            {"response": "reading", "check_kind": "top_2cm", "level": "still_moist"},
        ),  # wrong check
        (water, {"response": "reading", "check_kind": "finger_depth", "level": "dry_through"}),
        (water, {"response": "reading"}),
        (follow_up, {"response": "observed"}),
        (rotate, {"response": "done", "observation": "better"}),
        (rotate, {"response": "done", "level": "dry"}),
    ]
    async with screens.session() as api:
        for occurrence, extra in cases:
            refused = await api.post(
                f"/api/occurrences/{occurrence}/complete", {**base, **extra, "operation_id": op()}
            )
            assert refused.status_code == 422, extra
            assert (
                refused.json()["field"] == "response" and refused.json()["reason"] == "not_offered"
            )
        unknown = await api.post(
            f"/api/occurrences/{rotate}/complete",
            {**base, "response": "nonsense", "operation_id": op()},
        )
    assert unknown.status_code == 422 and unknown.json()["field"] == "response"
    assert await care_kinds(screens, "monstera") == []


async def test_a_bad_request_is_422_and_an_unknown_occurrence_404(screens: Screens) -> None:
    rotate = await make_task(screens, "monstera", TaskKind.rotate)
    path = f"/api/occurrences/{rotate}/complete"
    good = {"seen_care_revision": 0, "response": "done", "operation_id": op()}
    async with screens.session() as api:
        missing = await api.post("/api/occurrences/9999/complete", good)
        no_operation = await api.post(path, {"seen_care_revision": 0, "response": "done"})
        bad_operation = await api.post(path, {**good, "operation_id": "has a space"})
        extra = await api.post(path, {**good, "strength": "half"})
    assert missing.status_code == 404 and missing.json()["entity"] == "occurrence"
    assert (no_operation.status_code, no_operation.json()["field"]) == (422, "operation_id")
    assert (bad_operation.json()["field"], bad_operation.json()["reason"]) == (
        "operation_id",
        "string_pattern_mismatch",
    )
    assert (extra.json()["field"], extra.json()["reason"]) == ("strength", "extra_forbidden")


RECORDED: list[tuple[TaskKind, str, str, str | None, str | None, str | None, bool]] = [
    # kind, plant, tapped, record kind, care kind, hint, task done
    (TaskKind.water, "monstera", "Watered", "care", "water", None, True),
    (TaskKind.water, "monstera", "Not yet: moist", "reading", None, None, False),
    (TaskKind.refill, "pothos_reservoir", "Watered", "care", "refill", None, True),
    (TaskKind.check, "fern", "Dry", "reading", None, None, True),
    (TaskKind.check, "fern", "Still moist", "reading", None, None, True),
    (TaskKind.rotate, "monstera", "Done", "care", "rotate", None, True),
    (TaskKind.clean_leaves, "monstera", "Done", "care", "clean_leaves", None, True),
    (TaskKind.feed, "monstera", "Done", "care", "feed", None, True),
    (TaskKind.mist, "monstera", "Done", "care", "mist", None, True),
    (TaskKind.pest_check, "monstera", "Nothing found", "care", "pest_check", None, True),
    (TaskKind.pest_check, "monstera", "Found something", "care", "pest_check", "send_photo_in_chat", True),
    (TaskKind.repot_check, "monstera", "Found something", None, None, "send_photo_in_chat", True),
    (TaskKind.repot_check, "monstera", "Nothing found", None, None, None, True),
    (TaskKind.follow_up, "monstera", "New growth", "growth", None, None, True),
    (TaskKind.follow_up, "monstera", "Same", None, None, None, True),
    (TaskKind.rescue_checkpoint, "monstera", "Symptom gone", None, None, None, True),
    (TaskKind.photo_request, "monstera", "Not now", None, None, None, True),
    (TaskKind.risk_fix, "monstera", "Done", None, None, None, True),
    (TaskKind.seasonal_advice, "monstera", "Not now", None, None, None, True),
]  # fmt: skip


@pytest.mark.parametrize(
    ("kind", "key", "label", "record_kind", "care_kind", "hint", "done"),
    RECORDED,
    ids=lambda v: str(v)[:24],
)
async def test_each_response_records_what_the_table_says(
    screens: Screens,
    kind: TaskKind,
    key: str,
    label: str,
    record_kind: str | None,
    care_kind: str | None,
    hint: str | None,
    done: bool,
) -> None:
    occurrence = await make_task(screens, key, kind)
    async with screens.session() as api:
        item = await board_item(api, occurrence)
        body = await api.ok(await tap(api, item, label))
    assert body["outcome"] == "completed" and body["hint"] == hint
    assert (body["record"] or {}).get("kind") == record_kind
    entries = await screens.world.services.care.entries(PlantId(screens.ids[key]))
    assert sorted(e.kind.value for e in entries) == ([care_kind] if care_kind else [])
    if care_kind:
        assert entries[0].occurrence_id == occurrence and entries[0].origin.value == "task"
        assert body["record"]["id"] == entries[0].id
    task = await screens.world.services.tasks.get(OccurrenceId(occurrence))
    assert (task.state is TaskState.done) is done
    assert any(i["occurrence_id"] == occurrence for i in body["state"]["items"]) is (not done)
    assert_no_credentials(body)


async def test_a_ready_reading_on_a_check_opens_a_must_do_watering_the_screen_offers_to_answer(
    screens: Screens,
) -> None:
    check = await make_task(screens, "fern", TaskKind.check)
    async with screens.session() as api:
        item = await board_item(api, check)
        body = await api.ok(await tap(api, item, "Dry"))
    waterings = [i for i in body["state"]["items"] if i["kind"] == "water"]
    assert len(waterings) == 1 and waterings[0]["must_do"] is True
    assert waterings[0]["responses"][0]["label"] == "Watered"
    assert check not in {i["occurrence_id"] for i in body["state"]["items"]}


async def test_a_feed_completion_records_the_strength_the_advice_gives(screens: Screens) -> None:
    feed = await make_task(screens, "monstera", TaskKind.feed)
    advice = await screens.world.engine.guarded_advice(PlantId(screens.ids["monstera"]))
    async with screens.session() as api:
        await api.ok(await tap(api, await board_item(api, feed), "Done"))
    entry = (await screens.world.services.care.entries(PlantId(screens.ids["monstera"])))[0]
    assert entry.strength is not None and entry.strength.value == (
        "half" if advice.feed.value == "half" else "full"
    )


# --- the check wording by species class and growing medium ------------------------------------

WORDING = [
    ("fern", "top_2cm", ["Dry", "Still moist", "Wet"], ["Not yet: still moist", "Not yet: wet"], ["dry"]),
    ("aloe", "whole_pot", ["Dry through", "Moist below", "Wet"], ["Not yet: moist below", "Not yet: wet"], ["dry_through"]),
    ("orchid", "bark_weight", ["Light and silvery", "Still heavy or green", "Wet"], ["Not yet: still heavy or green", "Not yet: wet"], ["light_silvery"]),
    ("pothos_reservoir", "reservoir", ["Empty", "Low", "Fine"], ["Not yet: reservoir fine"], ["empty", "low"]),
]  # fmt: skip


@pytest.mark.parametrize(("key", "check_kind", "labels", "not_yet", "ready"), WORDING)
async def test_the_reading_wording_and_ready_condition_follow_species_class_and_medium(
    screens: Screens,
    key: str,
    check_kind: str,
    labels: list[str],
    not_yet: list[str],
    ready: list[str],
) -> None:
    watering = TaskKind.refill if key == "pothos_reservoir" else TaskKind.water
    checking = TaskKind.reservoir_check if key == "pothos_reservoir" else TaskKind.check
    water, check = await make_task(screens, key, watering), await make_task(screens, key, checking)
    pid = screens.ids[key]
    async with screens.session() as api:
        shown = (await api.ok(await api.get(f"/api/plants/{pid}")))["check"]
        assert shown["check_kind"] == check_kind
        assert [a["label"] for a in shown["answers"]] == labels
        assert [a["level"] for a in shown["answers"] if a["meaning"] == "ready"] == ready
        assert [o["label"] for o in (await board_item(api, check))["responses"]] == labels
        assert [o["label"] for o in (await board_item(api, water))["responses"]][1:] == not_yet
        for level in ready:  # the quick reading logs the same answers
            logged = await api.ok(
                await api.post(
                    f"/api/plants/{pid}/readings",
                    {"check_kind": check_kind, "level": level, "operation_id": op()},
                )
            )
            assert logged["meaning"] == "ready" and logged["opened_watering_id"] is not None


async def test_a_plant_in_water_culture_is_not_checked(screens: Screens) -> None:
    change = await make_task(screens, "tradescantia_water", TaskKind.water_change)
    pid = screens.ids["tradescantia_water"]
    async with screens.session() as api:
        assert (await api.ok(await api.get(f"/api/plants/{pid}")))["check"] is None
        item = await board_item(api, change)
        assert [o["label"] for o in item["responses"]] == ["Done"]
        refused = await tap(
            api, item, "Done", response="reading", check_kind="reservoir", level="low"
        )
    assert refused.status_code == 422 and refused.json()["reason"] == "not_for_kind"


# --- undo ---------------------------------------------------------------------------------------


async def test_undo_within_ten_minutes_voids_the_entry_and_reopens_the_task_with_its_window(
    screens: Screens,
) -> None:
    world = screens.world
    water = await make_task(screens, "monstera", TaskKind.water)
    before = await world.services.tasks.get(water)
    async with screens.session(tick=False) as api:
        item = await board_item(api, water)
        done = await api.ok(await tap(api, item, "Watered"))
        record = done["record"]
        assert record["undo_until"] is not None
        assert record["undo_until"].startswith("2026-12-01T05:10:00")
        world.clock.advance(timedelta(minutes=9, seconds=59))
        undone = await api.ok(
            await api.post("/api/undo", {"kind": record["kind"], "id": record["id"]})
        )
        again = await api.ok(
            await api.post("/api/undo", {"kind": record["kind"], "id": record["id"]})
        )
    assert undone["result"] == "undone"
    reopened = next(i for i in undone["state"]["items"] if i["occurrence_id"] == water)
    assert (reopened["earliest_on"], reopened["latest_on"]) == (
        before.earliest_on.isoformat(),
        before.latest_on.isoformat(),
    )
    assert await care_kinds(screens, "monstera") == []  # voided
    assert (await world.services.tasks.get(water)).state is TaskState.open
    assert again == {"result": "already_undone", "state": None}


async def test_after_ten_minutes_the_undo_is_refused_and_the_entry_stays(screens: Screens) -> None:
    world = screens.world
    async with screens.session(tick=False) as api:
        logged = await api.ok(
            await api.post(
                f"/api/plants/{screens.ids['monstera']}/care",
                {"kind": "mist", "operation_id": op()},
            )
        )
        world.clock.advance(timedelta(minutes=10, seconds=1))
        refused = await api.post("/api/undo", {"kind": "care", "id": logged["record"]["id"]})
        shown = await api.ok(await api.get(f"/api/plants/{screens.ids['monstera']}"))
    assert refused.status_code == 409
    assert refused.json() == {"error": "undo_expired", "detail": None}
    assert await care_kinds(screens, "monstera") == ["mist"]
    assert shown["recent_care"][0]["record"]["undo_until"] is None


async def test_a_reading_and_a_growth_entry_can_be_undone_too(screens: Screens) -> None:
    pid = screens.ids["monstera"]
    async with screens.session() as api:
        reading = await api.ok(
            await api.post(
                f"/api/plants/{pid}/readings",
                {"check_kind": "finger_depth", "level": "dry", "operation_id": op()},
            )
        )
        growth = await api.ok(await api.post(f"/api/plants/{pid}/growth", {"operation_id": op()}))
        voided_reading = await api.ok(
            await api.post("/api/undo", {"kind": "reading", "id": reading["record"]["id"]})
        )
        voided_growth = await api.ok(
            await api.post("/api/undo", {"kind": "growth", "id": growth["record"]["id"]})
        )
    assert (voided_reading["result"], voided_growth["result"]) == ("undone", "undone")
    # the ready reading's must-do watering goes with it
    assert not any(i["kind"] == "water" for i in voided_reading["state"]["items"])
    assert await screens.world.services.care.readings(PlantId(pid)) == ()
    assert await screens.world.services.health.growth(PlantId(pid)) == ()


async def test_only_the_member_who_recorded_it_or_the_admin_may_undo(
    screens: Screens, web: Web
) -> None:
    other = await web.helper()
    assert other.member_id is not None
    pid = screens.ids["monstera"]
    async with (
        screens.session("helper") as anna,
        screens.session(200002) as stranger_helper,
        screens.session() as admin,
    ):
        first = await anna.ok(
            await anna.post(f"/api/plants/{pid}/care", {"kind": "mist", "operation_id": op()})
        )
        second = await anna.ok(
            await anna.post(f"/api/plants/{pid}/care", {"kind": "rotate", "operation_id": op()})
        )
        refused = await stranger_helper.post(
            "/api/undo", {"kind": "care", "id": first["record"]["id"]}
        )
        by_admin = await admin.ok(
            await admin.post("/api/undo", {"kind": "care", "id": first["record"]["id"]})
        )
        by_owner = await anna.ok(
            await anna.post("/api/undo", {"kind": "care", "id": second["record"]["id"]})
        )
    assert refused.status_code == 403 and refused.json()["error"] == "permission_denied"
    assert (by_admin["result"], by_owner["result"]) == ("undone", "undone")
    assert await care_kinds(screens, "monstera") == []


async def test_undo_of_an_unknown_record_is_404_and_a_bad_kind_422(screens: Screens) -> None:
    async with screens.session() as api:
        missing = await api.post("/api/undo", {"kind": "care", "id": 9999})
        bad = await api.post("/api/undo", {"kind": "batch", "id": 1})
    assert missing.status_code == 404
    assert (bad.status_code, bad.json()["field"]) == (422, "kind")


# --- claim and snooze ---------------------------------------------------------------------------


async def test_a_claim_shows_the_name_on_every_screen_and_records_no_care(screens: Screens) -> None:
    water = await make_task(screens, "monstera", TaskKind.water)
    async with screens.session("helper") as anna, screens.session() as alex:
        claimed = await anna.ok(await anna.post(f"/api/occurrences/{water}/claim"))
        mine = next(i for i in claimed["items"] if i["occurrence_id"] == water)
        seen = await board_item(alex, water)
        taken = await alex.post(f"/api/occurrences/{water}/claim")
        released = await anna.ok(await anna.delete(f"/api/occurrences/{water}/claim"))
        alex_claims = await alex.ok(await alex.post(f"/api/occurrences/{water}/claim"))
        not_yours = await anna.delete(f"/api/occurrences/{water}/claim")
    assert (
        mine["claim"]["claimant"]["display_name"] == "Anna" and mine["claim"]["state"] == "active"
    )
    assert (mine["can_claim"], mine["can_release_claim"]) == (False, True)
    assert (
        seen["claim"]["claimant"]["display_name"] == "Anna" and seen["can_release_claim"] is False
    )
    assert taken.status_code == 409 and taken.json()["error"] == "already_claimed"
    assert next(i for i in released["items"] if i["occurrence_id"] == water)["claim"] is None
    assert next(i for i in alex_claims["items"] if i["occurrence_id"] == water)["claim"] is not None
    assert not_yours.status_code == 403 and not_yours.json()["error"] == "permission_denied"
    assert await care_kinds(screens, "monstera") == []  # a claim never records care


async def test_only_waterings_can_be_claimed(screens: Screens) -> None:
    rotate = await make_task(screens, "monstera", TaskKind.rotate)
    async with screens.session() as api:
        refused = await api.post(f"/api/occurrences/{rotate}/claim")
        item = await board_item(api, rotate)
        missing = await api.post("/api/occurrences/9999/claim")
    assert refused.status_code == 409 and refused.json()["error"] == "not_claimable"
    assert item["can_claim"] is False
    assert missing.status_code == 404


async def test_snooze_goes_to_tomorrow_where_the_engine_allows_it(screens: Screens) -> None:
    water = await make_task(screens, "monstera", TaskKind.water)
    async with screens.session() as api:
        item = await board_item(api, water)
        assert item["snooze_to"] == "2026-12-02"
        state = await api.ok(await api.post(f"/api/occurrences/{water}/snooze"))
    snoozed = next(i for i in state["items"] if i["occurrence_id"] == water)
    assert snoozed["state"] == "snoozed"
    assert (await screens.world.services.tasks.get(water)).snoozed_until == TODAY + timedelta(
        days=1
    )
    assert await care_kinds(screens, "monstera") == []


@pytest.mark.parametrize(
    ("key", "kind"),
    [("fern", TaskKind.check), ("calathea", TaskKind.water), ("monstera", TaskKind.follow_up)],
)
async def test_snooze_is_refused_where_the_engine_says_it_is_not_allowed(
    screens: Screens, key: str, kind: TaskKind
) -> None:
    occurrence = await make_task(screens, key, kind)
    async with screens.session() as api:
        item = await board_item(api, occurrence)
        refused = await api.post(f"/api/occurrences/{occurrence}/snooze")
    assert item["snooze_to"] is None
    assert refused.status_code == 409 and refused.json()["error"] == "not_allowed"


async def test_no_snooze_date_while_the_engine_has_no_limit(
    screens: Screens, monkeypatch: pytest.MonkeyPatch
) -> None:
    water = await make_task(screens, "monstera", TaskKind.water)

    async def window_not_open(_: OccurrenceId) -> None:
        return None

    monkeypatch.setattr(screens.world.engine, "snooze_limit", window_not_open)
    async with screens.session() as api:
        item = await board_item(api, water)
    assert item["snooze_to"] is None


async def test_snooze_past_the_limit_is_refused(
    screens: Screens, monkeypatch: pytest.MonkeyPatch
) -> None:
    water = await make_task(screens, "monstera", TaskKind.water)

    async def limit_is_today(_: OccurrenceId) -> date:
        return TODAY  # the engine would allow nothing beyond today

    monkeypatch.setattr(screens.world.engine, "snooze_limit", limit_is_today)
    async with screens.session() as api:
        refused = await api.post(f"/api/occurrences/{water}/snooze")
    assert refused.status_code == 409 and refused.json() == {"error": "past_limit", "detail": None}
    assert (await screens.world.services.tasks.get(water)).state is TaskState.open


# --- direct logging, readings, growth -----------------------------------------------------------


async def test_direct_care_is_always_accepted_with_its_amount_and_strength(
    screens: Screens,
) -> None:
    pid = PlantId(screens.ids["monstera"])
    async with screens.session() as api:
        water = await api.ok(
            await api.post(
                f"/api/plants/{pid}/care", {"kind": "water", "amount_ml": 400, "operation_id": op()}
            )
        )
        feed = await api.ok(
            await api.post(
                f"/api/plants/{pid}/care",
                {"kind": "feed", "strength": "half", "operation_id": op()},
            )
        )
    entries = {e.kind.value: e for e in await screens.world.services.care.entries(pid)}
    assert entries["water"].amount_ml == 400 and entries["water"].origin.value == "app"
    assert entries["feed"].strength is not None and entries["feed"].strength.value == "half"
    assert water["record"]["kind"] == "care" and feed["state"]["plant_id"] == pid
    assert (
        feed["state"]["care_state_revision"]
        == (await screens.world.services.inventory.plant(pid)).care_state_revision
    )


async def test_care_with_a_bad_amount_or_an_unknown_plant_or_kind_is_rejected(
    screens: Screens,
) -> None:
    pid = screens.ids["monstera"]
    async with screens.session() as api:
        zero = await api.post(
            f"/api/plants/{pid}/care", {"kind": "water", "amount_ml": 0, "operation_id": op()}
        )
        kind = await api.post(f"/api/plants/{pid}/care", {"kind": "dance", "operation_id": op()})
        missing = await api.post("/api/plants/9999/care", {"kind": "water", "operation_id": op()})
    assert (zero.status_code, zero.json()["field"], zero.json()["reason"]) == (
        422,
        "amount_ml",
        "greater_than",
    )
    assert (kind.status_code, kind.json()["field"]) == (422, "kind")
    assert missing.status_code == 404 and missing.json()["entity"] == "plant"
    assert await care_kinds(screens, "monstera") == []


async def test_a_reading_that_does_not_belong_to_the_check_kind_is_422_and_meter_numbers_are_not_accepted(
    screens: Screens,
) -> None:
    pid = screens.ids["monstera"]
    async with screens.session() as api:
        wrong = await api.post(
            f"/api/plants/{pid}/readings",
            {"check_kind": "finger_depth", "level": "dry_through", "operation_id": op()},
        )
        meter = await api.post(
            f"/api/plants/{pid}/readings",
            {"check_kind": "finger_depth", "level": "dry", "meter_value": 3, "operation_id": op()},
        )
    assert wrong.status_code == 422
    assert (meter.status_code, meter.json()["reason"]) == (422, "extra_forbidden")
    assert await screens.world.services.care.readings(PlantId(pid)) == ()


async def test_new_growth_has_a_note_of_at_most_two_thousand_characters(screens: Screens) -> None:
    pid = screens.ids["monstera"]
    async with screens.session() as api:
        fine = await api.ok(
            await api.post(f"/api/plants/{pid}/growth", {"note": "x" * 2000, "operation_id": op()})
        )
        long = await api.post(
            f"/api/plants/{pid}/growth", {"note": "x" * 2001, "operation_id": op()}
        )
    assert fine["record"]["kind"] == "growth"
    assert (long.status_code, long.json()["field"]) == (422, "note")


# --- alerts -------------------------------------------------------------------------------------


async def test_acknowledging_an_alert_keeps_the_first_member_and_closes_it_on_the_dashboard(
    screens: Screens,
) -> None:
    world = screens.world
    alert = await world.urgent.raise_alert(
        "frost:basil",
        UrgentAlertKind.frost,
        (PlantId(screens.ids["basil"]),),
        FrostPayload(forecast_min_c=-2.0, species_min_c=None, first_cold_hour=world.clock.now()),
    )
    async with screens.session("helper") as anna, screens.session() as alex:
        first = await anna.ok(await anna.post(f"/api/alerts/{alert.id}/acknowledge"))
        second = await alex.ok(await alex.post(f"/api/alerts/{alert.id}/acknowledge"))
        board = await alex.ok(await alex.get("/api/dashboard"))
    assert first["acknowledged_by"]["display_name"] == "Anna" and first["kind"] == "frost"
    assert second == first  # the first acknowledgement stands
    assert board["alerts"] == []


async def test_only_an_urgent_alert_can_be_acknowledged(screens: Screens) -> None:
    notice = await screens.world.notices.notice(
        "spend:2026-12",
        AdminNoticeKind.spend_threshold,
        SpendThresholdPayload(month="2026-12", threshold_usd=Decimal(5), spend_usd=Decimal(6)),
    )
    async with screens.session() as api:
        not_alert = await api.post(f"/api/alerts/{notice.id}/acknowledge")
        missing = await api.post("/api/alerts/9999/acknowledge")
    assert not_alert.status_code == 409 and not_alert.json()["error"] == "not_an_alert"
    assert missing.status_code == 404 and missing.json()["entity"] == "nudge"


# --- roles and authentication -------------------------------------------------------------------


async def test_a_helper_can_log_care_readings_and_completions_but_not_change_the_inventory(
    screens: Screens,
) -> None:
    rotate = await make_task(screens, "sansevieria", TaskKind.rotate)
    water = await make_task(screens, "monstera", TaskKind.water)
    pid = screens.ids["monstera"]
    inventory = screens.world.services.inventory
    placements = await inventory.placements(PlantId(pid))
    async with screens.session("helper") as api:
        completed = await api.ok(await tap(api, await board_item(api, rotate), "Done"))
        care = await api.ok(
            await api.post(f"/api/plants/{pid}/care", {"kind": "mist", "operation_id": op()})
        )
        reading = await api.ok(
            await api.post(
                f"/api/plants/{pid}/readings",
                {"check_kind": "finger_depth", "level": "moist", "operation_id": op()},
            )
        )
        growth = await api.ok(await api.post(f"/api/plants/{pid}/growth", {"operation_id": op()}))
        await api.ok(await api.post(f"/api/occurrences/{water}/claim"))
        await api.ok(await api.delete(f"/api/occurrences/{water}/claim"))
        await api.ok(await api.post(f"/api/occurrences/{water}/snooze"))
        moved = await api.put(
            f"/api/rooms/{screens.ids['living_room']}/placements",
            {"placements": [placement_in(pid, 2.0, 2.0, "shelf")]},
        )
    assert completed["outcome"] == "completed"
    assert {care["record"]["kind"], reading["record"]["kind"], growth["record"]["kind"]} == {
        "care",
        "reading",
        "growth",
    }
    assert moved.status_code == 403 and moved.json()["error"] == "permission_denied"
    assert await inventory.placements(PlantId(pid)) == placements  # the service refused it


ROUTES = [
    ("POST", "/api/occurrences/1/complete", {"seen_care_revision": 0, "response": "done", "operation_id": "web:x"}),
    ("POST", "/api/occurrences/1/claim", None),
    ("DELETE", "/api/occurrences/1/claim", None),
    ("POST", "/api/occurrences/1/snooze", None),
    ("POST", "/api/plants/1/care", {"kind": "water", "operation_id": "web:x"}),
    ("POST", "/api/plants/1/readings", {"check_kind": "finger_depth", "level": "dry", "operation_id": "web:x"}),
    ("POST", "/api/plants/1/growth", {"operation_id": "web:x"}),
    ("POST", "/api/undo", {"kind": "care", "id": 1}),
    ("POST", "/api/alerts/1/acknowledge", None),
    ("GET", "/api/dashboard", None),
    ("GET", "/api/plants", None),
    ("GET", "/api/plants/1", None),
    ("GET", "/api/plants/1/light/monthly", None),
    ("GET", "/api/plants/1/timeline", None),
    ("GET", "/api/rooms/1/heatmap", None),
]  # fmt: skip


@pytest.mark.parametrize(("method", "path", "body"), ROUTES, ids=lambda v: str(v)[:30])
async def test_every_screen_route_needs_a_member_and_never_takes_initdata_from_the_url(
    screens: Screens, web: Web, method: str, path: str, body: Json | None
) -> None:
    async with web.client(screens.app) as http:
        anonymous = await http.request(method, path, json=body)
        in_url = await http.request(method, f"{path}?initData={web.init_data()}", json=body)
        stranger = await http.request(method, path, json=body, headers=web.auth(999_999))
    assert anonymous.status_code == 401 and in_url.status_code == 401
    assert stranger.status_code == 403 and stranger.json() == {"error": "not_a_member"}

"""Walks through the setup, plant, chat and push-message flows of the other bot tasks, for the snapshots."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from plantnurse.domain.bot_framework import (
    IntakeQuestionParams,
    PlantParams,
    SoilWalkParams,
    TriageParams,
)
from plantnurse.domain.enums import Compass8, LazyFact, TaskKind
from plantnurse.domain.ids import PlantId
from plantnurse.domain.nudges import (
    AdminNoticeContent,
    ClaimQuestionContent,
    QuietWeekContent,
    SpendThresholdPayload,
    UrgentAlertContent,
)
from tests.bot.conftest import STRANGER_ID
from tests.bot.flows.setup.conftest import BERLIN, BERLIN_CT, compass_label, weather
from tests.bot.insights.conftest import ADMIN, HELPER, Harness
from tests.bot.nudges.conftest import Runner
from tests.bot.snapshots.scenes import Shot, Walk, walk
from tests.contracts.nudges import frost

MONSTERA = 1
FERN = 6


async def walk_setup(w: Walk) -> None:
    """Settings and its sections, members, rooms, the room setup steps and My nudges."""
    h = w.h
    await w.home()
    await w.tap("Settings", "settings")
    await w.tap("City", "settings: city")
    weather(h).arrange.geocoder([BERLIN, BERLIN_CT])
    await w.tap("Change city", "settings: city, asking")
    await w.say("Berlin", "settings: city, which one")
    await w.tap("Berlin, Connecticut, United States", "settings: city, confirm")
    await w.leave()
    await w.home()
    await w.tap("Settings")
    await w.tap("Times", "settings: times")
    await w.tap("Care round", "settings: a time")
    await w.tap("Type a time", "settings: typing a time")
    await w.say("soon", "settings: a time that does not read")
    await w.leave()
    await w.home()
    await w.tap("Settings")
    await w.tap("Care days", "settings: care days")
    await w.tap("Wed", "settings: care days, one chosen")
    await w.tap("Back")
    await w.tap("Quiet-week", "settings: quiet-week note")
    await w.tap("Back")
    await w.tap("Members", "members")
    await w.tap("Invite someone", "members: invite link made")
    await w.tap("Remove Anna", "members: remove, first question")
    await w.tap("Remove Anna", "members: remove, chats question")
    await w.leave()
    await w.home()
    await w.tap("My nudges", "my nudges")
    await w.tap("Turn off care messages", "my nudges: care messages off")
    await w.tap("Turn on care messages")
    await w.home()
    await w.tap("Rooms", "rooms")
    await w.tap("Living room", "room")
    await w.tap("Map", "room map")
    await w.home()
    await w.tap("Rooms")
    await w.tap("Add room", "room setup: name")
    await w.tap("Living room", "room setup: where")
    await w.tap("Indoor", "room setup: compass")
    await w.tap_exact(compass_label(Compass8.s), "room setup: window size")
    await w.tap("Large", "room setup: outside")
    await w.leave()
    await w.home()
    await w.tap("Rooms")
    await w.tap("Add room")
    await w.tap("Balcony")
    await w.tap("Balcony or outdoor", "room setup: balcony compass")
    await w.tap_exact(compass_label(Compass8.nw), "room setup: balcony, above")
    await w.tap("No, open above", "room setup: balcony, outside")
    await w.leave()
    await w.home()


async def walk_join(w: Walk) -> None:
    """A stranger opens an invite link and goes through the welcome tour."""
    h = w.h
    await w.home()
    await w.tap("Settings")
    await w.tap("Members")
    await w.tap("Invite someone")
    pushed = [
        m for m in h.session.messages(ADMIN) if m.from_bot and m.rows and m.rows[0][0].copy_text
    ][-1]
    link = pushed.rows[0][0].copy_text.text  # type: ignore[union-attr]
    await w.say(f"/start {link.split('start=')[1]}", "welcome tour: first step", user=STRANGER_ID)
    await w.tap("Next", "welcome tour: second step", user=STRANGER_ID)
    await w.tap("Next", "welcome tour: last step", user=STRANGER_ID)
    await w.tap("Go to Home", "welcome tour: done, Home", user=STRANGER_ID)
    await w.home()


async def walk_plants(w: Walk) -> None:
    """Add plant, the lazy questions, soil checks, care logging, triage, edit, photos, ask."""
    from tests.bot.plants.conftest import bridge_ai
    from tests.fakes.claude_client import ok
    from tests.fakes.factories_edges import diagnose_output, identify_output

    h = w.h
    bridge_ai(h)
    h.ai.arrange.script(
        "identify", ok(identify_output(0.82, 0.1, names=["Monstera deliciosa", "Pothos x"]))
    )
    await w.home()
    await w.tap("Add plant", "add plant: start")
    h.session.photo(ADMIN)
    await w.settle()
    w.shot("add plant: candidates")
    await w.tap("82%", "add plant: where")
    await w.tap("Living room", "add plant: added")
    await w.home()
    await w.tap("Add plant")
    await w.tap("Add without a photo", "add plant: name")
    await w.leave()
    await w.home()

    for fact in LazyFact:
        await w.open(
            "intake_question",
            IntakeQuestionParams(plant_id=PlantId(MONSTERA), fact=fact),
            f"question: {fact.value}",
        )
    await w.open("plant_card", PlantParams(plant_id=PlantId(MONSTERA)))  # the first open asks

    async def card() -> None:
        await w.leave()
        await w.open("plant_card", PlantParams(plant_id=PlantId(MONSTERA)))

    await card()
    await w.tap("Check soil", "check soil: question")
    await w.tap("Dry", "check soil: recorded")
    await card()
    await w.tap("Log care", "log care: choose")
    await w.tap("Feed", "log care: when")
    await w.tap("Now", "log care: logged")
    await w.tap("Log something else")
    await w.leave()
    await card()
    await w.tap("New photo", "new photo")
    h.session.photo(ADMIN)
    await w.settle()
    w.shot("new photo: added")
    await card()
    await w.tap("Photos", "photos")
    await card()
    await w.tap("Edit", "edit plant")
    await w.tap("Rename", "edit plant: rename")
    await w.say("Monty", "edit plant: renamed")
    await w.tap("Archive", "edit plant: archived")
    await w.tap("Restore")
    await w.tap("Delete for good", "edit plant: delete")
    await w.leave()
    await w.tap("Pot", "edit plant: pot")
    await w.tap("Back")
    await w.open("plant_card", PlantParams(plant_id=PlantId(MONSTERA)))
    await w.tap("Ask", "chat: header", pushed=True)
    await w.tap("Leave")
    h.ai.arrange.script("diagnose", ok(diagnose_output()))
    await w.open("triage", TriageParams(plant_id=PlantId(MONSTERA)), "triage: symptoms")
    await w.tap("Yellowing")
    await w.tap("Next", "triage: soil")
    await w.tap("Moist", "triage: ready")
    await w.tap("Diagnose now", "triage: the diagnosis card")
    await w.home()
    await w.open("triage", TriageParams(), "triage: which plant")
    await w.leave()
    await w.home()
    await w.open(
        "soil_walk",
        SoilWalkParams(),
        "soil walk",
    )
    await w.leave()
    await w.home()


async def walk_pushes(w: Walk) -> None:
    """The messages the bot sends by itself, and the action sheets they open."""
    h = w.h
    run = Runner(h)
    now = h.clock.now()
    care = [await run.item("monstera"), await run.item("fern", TaskKind.check)]
    await run.create(
        await run.care_content(
            care,
            report_month="2026-11",
            report_line="Your monthly plant report is ready — open it from Home.",
        ),
        ["alex", "anna"],
    )
    await run.release()
    w.shot("care message", HELPER, pushed=True)
    await run.create(
        QuietWeekContent(
            local_date=date(2026, 12, 1), next_care_day=date(2026, 12, 4), plant_count=3
        ),
        ["anna"],
    )
    await run.release()
    w.shot("quiet-week note", HELPER, pushed=True)
    from plantnurse.domain.nudges import EveningReminderContent

    late = await run.item("sansevieria", must_do=True)
    await run.create(
        EveningReminderContent(local_date=date(2026, 12, 1), rooms=run.rooms([late])), ["anna"]
    )
    await run.release()
    w.shot("evening reminder", HELPER, pushed=True)
    await run.create(
        UrgentAlertContent(
            key="frost:1",
            plant_ids=(run.plant("basil"),),
            payload=frost(now),
            raised_at=now,
        ),
        ["anna"],
        plant_id=run.plant("basil"),
    )
    await run.release()
    w.shot("urgent alert: frost", HELPER, pushed=True)
    claimed = await run.item("aloe")
    await run.open_claim(claimed)
    h.clock.advance(timedelta(hours=2, minutes=1))
    await run.world.services.tasks.expire_claims(h.clock.now())
    await run.emit()
    await run.create(
        ClaimQuestionContent(
            occurrence_id=claimed.occurrence_id,
            plant_id=claimed.plant_id,
            member_id=run.member("anna"),
            task_kind=TaskKind.water,
            claimed_at=now,
            expired_at=h.clock.now(),
        ),
        ["anna"],
        plant_id=claimed.plant_id,
    )
    await run.release()
    w.shot("claim question", HELPER, pushed=True)
    await run.create(
        AdminNoticeContent(
            key="spend:1",
            payload=SpendThresholdPayload(
                month="2026-12",
                threshold_usd=Decimal(10),
                spend_usd=Decimal("10.40"),
            ),
            raised_at=now,
        ),
        ["alex"],
    )
    await run.release()
    w.shot("admin notice: spend threshold", ADMIN, pushed=True)


async def walk_sheets(w: Walk) -> None:
    """The action sheet of each task kind, opened from a care message."""
    h = w.h
    run = Runner(h)
    plan = [
        ("rosemary", TaskKind.water),
        ("fern", TaskKind.check),
        ("aloe", TaskKind.rotate),
        ("pelargonium", TaskKind.pest_check),
        ("calathea", TaskKind.follow_up),
        ("pothos_reservoir", TaskKind.photo_request),
    ]
    for plant, kind in plan:
        await run.sheet(plant, kind)
        w.shot(f"action sheet: {kind.value}", HELPER, pushed=True)
    waterings = [await run.item(p) for p in ("orchid", "rosemary", "pelargonium")]
    await run.create(await run.care_content(waterings), ["anna"], key="bulk:1")
    await run.release()
    w.shot("care message: several waterings", HELPER, pushed=True)
    await w.tap(
        "Mark 3 waterings done", "care message: mark all, preview", user=HELPER, pushed=True
    )
    await w.tap("Yes, mark", "care message: mark all, done", user=HELPER, pushed=True)


async def walk_everything(h: Harness) -> list[Shot]:
    """All screens and messages, in one household: the insights task's, then the others'."""
    shots = await walk(h)
    w = Walk(h, shots)
    for part in (walk_setup, walk_join, walk_plants, walk_pushes, walk_sheets):
        await part(w)
    return shots


async def walk_fresh(w: Walk) -> None:
    """Onboarding in an empty household, step by step."""
    h = w.h
    weather(h).arrange.geocoder([BERLIN, BERLIN_CT])
    await w.say("/start", "onboarding: welcome")
    await w.tap("Let's start", "onboarding: city")
    await w.tap("Enter my city", "onboarding: city, asking")
    await w.say("Berlin", "onboarding: city, which one")
    await w.tap("Berlin, Germany", "onboarding: city, confirm")
    await w.tap("Yes, use it", "onboarding: room")
    await w.tap("Add a room", "onboarding: room, name")
    await w.tap("Living room", "onboarding: room, where")
    await w.tap("Indoor", "onboarding: room, compass")
    await w.tap_exact(compass_label(Compass8.s), "onboarding: room, window")
    await w.tap("Large", "onboarding: room, outside")
    await w.tap("Open sky", "onboarding: plant")
    await w.tap("Skip for now", "onboarding: invite")
    await w.tap("Invite someone", "onboarding: invite link made")
    await w.tap("Finish", "onboarding: done")

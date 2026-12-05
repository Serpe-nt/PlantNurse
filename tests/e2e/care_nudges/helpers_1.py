"""Helpers of the care-and-nudges scenarios B, C, D, I, J, K (T52a): scripting the AI edge, counting what the
transport recorded, answering care messages as a member, and building households beyond the canonical one.

Built on tests/e2e/harness.py (read-only). Nothing here opens a socket.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from aiogram.methods import SendMessage
from sqlalchemy import select

from plantnurse.config import DEFAULTS
from plantnurse.db.models.core import OutboxRow
from plantnurse.db.models.engine import DecisionRow, JobRunRow
from plantnurse.domain.ai import SpeciesKnowledge
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import (
    CareKind,
    CheckKind,
    DecisionAction,
    GrowingMedium,
    HeightPreset,
    NudgeKind,
    ObservationKind,
    PotSize,
    ReadingLevel,
    TaskKind,
    TaskResponse,
    WateringSensitivity,
)
from plantnurse.domain.ids import OperationId, PlantId, RoomId, SpeciesKey
from plantnurse.domain.nudges import NudgeStore
from plantnurse.domain.services import (
    CareInput,
    CompletionInput,
    NewPlant,
    PlacementInput,
    ReadingInput,
)
from tests.e2e.harness import Harness, Member
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import decision_output, species_output


def script_species(h: Harness) -> None:
    """Species profiles for any plant the seed does not know (an unknown plant asks the species route)."""
    h.ai.script("species_profile", ok(species_output()), repeat=True)


def _mentions(word: str) -> Callable[[dict[str, Any]], bool]:
    return lambda body: word in json.dumps(body).lower()


def script_species_by_name(
    h: Harness, species: dict[str, tuple[float, WateringSensitivity]]
) -> None:
    """A species profile per species, each with its own minimum temperature and watering class (the rest is
    the generic test profile): the route is matched on a word of the species named in the request."""
    for word, (minimum, sensitivity) in species.items():
        profile = species_output(watering_sensitivity=sensitivity).model_copy(
            update={"min_temperature_c": minimum}
        )
        h.ai.script(
            "species_profile",
            ok(profile),
            repeat=True,
            match=_mentions(word),
        )
    h.ai.script("species_profile", ok(species_output()), repeat=True)


CANONICAL_SPECIES: dict[str, tuple[float, WateringSensitivity]] = {
    "monstera": (10.0, WateringSensitivity.average),
    "dracaena": (10.0, WateringSensitivity.drought_tolerant),
    "goeppertia": (15.0, WateringSensitivity.moisture_loving),
    "nephrolepis": (10.0, WateringSensitivity.moisture_loving),
    "phalaenopsis": (15.0, WateringSensitivity.moisture_loving),
    "epipremnum": (10.0, WateringSensitivity.average),
    "aloe": (10.0, WateringSensitivity.drought_tolerant),
    "tradescantia": (10.0, WateringSensitivity.average),
    "ocimum": (10.0, WateringSensitivity.moisture_loving),
    "salvia": (-5.0, WateringSensitivity.drought_tolerant),
    "pelargonium": (3.0, WateringSensitivity.average),
}


async def canonical_species(h: Harness, names: list[str]) -> None:
    """The canonical household's species with the watering class the canonical data gives them (the species
    route is scripted by genus), stored so the engine sees the class: moisture-loving plants are checked
    2 cm deep, drought-tolerant ones through the whole pot."""
    script_species_by_name(h, CANONICAL_SPECIES)
    await ensure_species(h, names)


async def ensure_species(h: Harness, names: list[str]) -> None:
    """Store the species profiles (through the scripted species route) so the care package reads their
    minimum temperatures; a plant added with only a species key has no stored profile until someone asks."""
    knowledge = h.container.get(SpeciesKnowledge)
    for name in names:
        await knowledge.get_or_create(name)


def script_decisions(h: Harness, action: DecisionAction, *, review_in_days: int = 1) -> None:
    """Every daily decision is the same answer (the guards then decide what may be advised)."""
    h.ai.script(
        "daily_decision",
        ok(decision_output(action=action, review_in_days=review_in_days)),
        repeat=True,
    )


def print_traffic(h: Harness, name: str) -> None:
    """Print the traffic hash of a finished scenario (run with -s to compare runs)."""
    print("\nTRAFFIC", name, traffic_hash(h))
    dump = os.environ.get(
        "E2E_TRAFFIC_DUMP"
    )  # a directory: keep the traffic for a diff between runs
    if dump:
        Path(dump, f"{name}.json").write_text(json.dumps(h.traffic(), indent=1, default=str))


def traffic_hash(h: Harness) -> str:
    """A hash of the recorded Telegram traffic, for the run-to-run comparison (the harness gives the list)."""
    return hashlib.sha256(json.dumps(h.traffic()).encode()).hexdigest()


def sends_to(h: Harness, member: Member, since: int = 0) -> list[SendMessage]:
    """Every SendMessage call to a member's chat from call number since on."""
    return [
        c
        for c in h.session.calls[since:]
        if isinstance(c, SendMessage) and getattr(c, "chat_id", None) == member.telegram_id
    ]


async def job_runs(h: Harness, name: str, day: date) -> list[JobRunRow]:
    return await h.query(select(JobRunRow).where(JobRunRow.run_key == f"{name}:{day}"))


async def decisions_on(h: Harness, day: date) -> list[DecisionRow]:
    return await h.query(select(DecisionRow).where(DecisionRow.local_date == day))


async def nudge_kinds_on(h: Harness, day: date) -> dict[NudgeKind, int]:
    """How many nudges of each kind exist for a local date, any state."""
    out: dict[NudgeKind, int] = {}
    for n in await h.container.get(NudgeStore).nudges_on(day):
        out[n.kind] = out.get(n.kind, 0) + 1
    return out


async def outbox_events(h: Harness, event_type: str) -> list[OutboxRow]:
    return await h.query(select(OutboxRow).where(OutboxRow.event_type == event_type))


def only(items: list[Any]) -> Any:
    assert len(items) == 1, items
    return items[0]


WATERING_KINDS = {TaskKind.water, TaskKind.refill}
DAY = timedelta(days=1)


# --- a household of healthy plants past calibration ------------------------------------------------------


@dataclass(frozen=True)
class Spec:
    """One healthy soil plant: its species (known to the reviewed seed), the reading that means ready for its
    class, the days between its seeded waterings and how many days ago the last one was."""

    nickname: str
    species_key: str
    check: CheckKind
    interval: int
    last_days_ago: int


READY = {
    CheckKind.finger_depth: ReadingLevel.dry,
    CheckKind.top_2cm: ReadingLevel.dry,
    CheckKind.whole_pot: ReadingLevel.dry_through,
}
NOT_READY = {
    CheckKind.finger_depth: ReadingLevel.moist,
    CheckKind.top_2cm: ReadingLevel.still_moist,
    CheckKind.whole_pot: ReadingLevel.moist_below,
}
CLASS_SPECIES = {
    CheckKind.finger_depth: "monstera deliciosa",
    CheckKind.whole_pot: "dracaena trifasciata",
    CheckKind.top_2cm: "nephrolepis exaltata",
}


async def add_healthy_plants(
    h: Harness, specs: list[Spec], room: str = "living_room"
) -> dict[str, PlantId]:
    """Create each plant in a room of the loaded household and seed three completed cycles (so it is past
    calibration), the last watering last_days_ago before now. Every entry is recorded at its own time."""
    admin = await h.admin_actor()
    inventory, care = h.services.inventory, h.services.care
    out: dict[str, PlantId] = {}
    now = h.clock.now()
    for i, spec in enumerate(specs):
        plant = await inventory.create_plant(
            admin,
            NewPlant(
                room_id=RoomId(h.ids[room]),
                nickname=spec.nickname,
                species_key=SpeciesKey(spec.species_key),
                species_name=spec.species_key.capitalize(),
                medium=GrowingMedium.soil,
                pot_size=PotSize.medium,
            ),
        )
        await inventory.place(
            admin,
            plant.id,
            PlacementInput(
                room_id=RoomId(h.ids[room]),
                x_m=0.5 + 0.4 * (i % 10),
                y_m=0.5 + 0.8 * (i // 10),
                height_preset=HeightPreset.table,
            ),
        )
        out[spec.nickname] = plant.id
        end = now - timedelta(days=spec.last_days_ago)
        original = h.clock.now()
        try:
            for j in range(4):
                at = end - timedelta(days=spec.interval * (3 - j))
                if j > 0:
                    seen = at - timedelta(hours=1)
                    h.clock.set(seen + timedelta(minutes=1))
                    await care.record_reading(
                        admin,
                        plant.id,
                        ReadingInput(
                            check_kind=spec.check, level=READY[spec.check], happened_at=seen
                        ),
                    )
                h.clock.set(at + timedelta(minutes=1))
                await care.log_care(admin, plant.id, CareInput(kind=CareKind.water, happened_at=at))
        finally:
            h.clock.set(original)
    return out


def drop_jobs(h: Harness, *names: str) -> None:
    """Unregister jobs a scenario does not need (they cost time, not correctness). The registry has no remove."""
    registry = h.container.jobs
    for name in names:
        registry._jobs.pop(name, None)


# --- weather: overlays on the recorded Open-Meteo forecast ---------------------------------------------------

FIXTURES_1 = Path(__file__).parent / "fixtures_1"


def load_overlay(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES_1 / name).read_text())
    return data


def set_weather(h: Harness, *overlays: str) -> None:
    """Replace the forecast the fake Open-Meteo serves: the recorded one, with each overlay file applied in
    order. An overlay is {"base": {"temperature_2m": 15.0, ...}, "windows": [{"from": "2026-12-01T23:00:00Z",
    "to": "2026-12-02T08:00:00Z", "temperature_2m": 11.5}]}: base sets a series for every hour, a window sets
    it for the hours from <= time < to (UTC). The format of the response stays Open-Meteo's."""
    forecast = json.loads(
        (Path(__file__).parents[1] / "fixtures" / "weather" / "forecast.json").read_text()
    )
    hourly = forecast["hourly"]
    stamps = hourly["time"]
    for name in overlays:
        overlay = load_overlay(name)
        for series, value in overlay.get("base", {}).items():
            hourly[series] = [value] * len(stamps)
        for window in overlay.get("windows", []):
            start = int(datetime.fromisoformat(window["from"]).timestamp())
            end = int(datetime.fromisoformat(window["to"]).timestamp())
            for series, value in window.items():
                if series in ("from", "to"):
                    continue
                values = hourly[series]
                for i, stamp in enumerate(stamps):
                    if start <= stamp < end:
                        values[i] = value
    h.weather._forecast = forecast


async def new_plant(
    h: Harness, nickname: str, species_key: str | None, *, room: str = "living_room", x: float = 3.0
) -> PlantId:
    """A plant added to the household with no care on record (soil, medium and pot as for a new purchase)."""
    admin = await h.admin_actor()
    inventory = h.services.inventory
    plant = await inventory.create_plant(
        admin,
        NewPlant(
            room_id=RoomId(h.ids[room]),
            nickname=nickname,
            species_key=SpeciesKey(species_key) if species_key else None,
            species_name=species_key.capitalize() if species_key else None,
            medium=GrowingMedium.soil,
            pot_size=PotSize.medium,
        ),
    )
    await inventory.place(
        admin,
        plant.id,
        PlacementInput(
            room_id=RoomId(h.ids[room]), x_m=x, y_m=0.5, height_preset=HeightPreset.table
        ),
    )
    return plant.id


NOISE = {
    TaskKind.intake_question,
    TaskKind.risk_fix,
    TaskKind.seasonal_advice,
    TaskKind.photo_request,
}
CHORES = {
    TaskKind.rotate,
    TaskKind.clean_leaves,
    TaskKind.feed,
    TaskKind.pest_check,
    TaskKind.repot_check,
    TaskKind.mist,
    TaskKind.humidity_care,
}


async def set_aside_questions(h: Harness, *, chores: bool = False) -> int:
    """Everyone says "not now" to the quick questions and risk fixes that wait for any new household (and,
    with chores, the admin cancels the recurring chores), so a care message holds only the care items under
    test. Returns how many were set aside."""
    admin = await h.admin_actor()
    done = 0
    for occ in await h.services.tasks.open_all():
        if chores and occ.kind in CHORES:
            await h.services.tasks.cancel(admin, occ.id, reason="e2e: not under test")
            done += 1
            continue
        if occ.kind not in NOISE:
            continue
        plant = await h.services.inventory.plant(occ.plant_id)
        await h.services.tasks.complete(
            admin,
            occ.id,
            plant.care_state_revision,
            CompletionInput(response=TaskResponse.not_now),
            operation_id=OperationId(f"e2e:aside:{occ.id}"),
        )
        done += 1
    await h.settle()
    return done


async def run_day(h: Harness, day: date, hour: int = 8, minute: int = 5) -> None:
    """Move to the morning of a day, ticking each job's due time of that day once (the idle days before are
    skipped by the harness); the care message of a care day has been sent when this returns."""
    await h.advance_to(h.local(day, hour, minute), exact=False)
    await h.advance_by(timedelta(seconds=DEFAULTS.tick_seconds))


async def nudges_of(h: Harness, day: date) -> dict[str, list[Any]]:
    """The day's nudges by kind: (nudge, members it was sent to)."""
    store = h.container.get(NudgeStore)
    out: dict[str, list[Any]] = {}
    for n in await store.nudges_on(day):
        sent = [d.member_id for d in await store.deliveries(n.id) if d.sent_at is not None]
        out.setdefault(n.kind.value, []).append((n, sent))
    return out


TRIM_JOBS = (
    "foundation.backup",
    "services.photo_cleanup",
    "weather.archive",
    "light.heatmaps",
    "render.prune",
    "ai.close_idle_sessions",
    "ai.weekly_review",
    "ai.weekly_review_collect",
    "ai.spend_check",
    "ai.cache_watch",
    "care.ai_requests",
)


def trim_jobs(h: Harness, *more: str) -> None:
    """Drop the jobs a long simulation does not need (housekeeping and AI bookkeeping): they cost seconds a
    day with no bearing on care messages. The engine's evaluate, plan, release, escalate and quiet-week jobs
    stay. Set E2E_KEEP_JOBS=1 to keep every job (the long scenarios then take about twice as long)."""
    if os.environ.get("E2E_KEEP_JOBS"):
        return
    drop_jobs(h, *TRIM_JOBS, *more)


_DONE_RESPONSES: dict[TaskKind, TaskResponse] = {
    TaskKind.water: TaskResponse.watered,
    TaskKind.refill: TaskResponse.watered,
    TaskKind.pest_check: TaskResponse.nothing_found,
    TaskKind.pest_inspection: TaskResponse.nothing_found,
    TaskKind.repot_check: TaskResponse.nothing_found,
    TaskKind.intake_question: TaskResponse.not_now,
    TaskKind.photo_request: TaskResponse.not_now,
    TaskKind.follow_up: TaskResponse.observed,
    TaskKind.rescue_checkpoint: TaskResponse.observed,
}


async def answer_open(
    h: Harness,
    day: date,
    *,
    member: Member | None = None,
    reading_level: dict[CheckKind, ReadingLevel] | None = None,
    only: set[TaskKind] | None = None,
    not_ready: set[PlantId] | None = None,
) -> Counter[str]:
    """A member does everything the day's care message asks (what Tasks.due_on lists): waters, does the
    chores, answers checks with the ready level (or reading_level), says nothing found, not now. Returns the
    number of completions per task kind."""
    who = await h.actor_of(member or h.alex)
    ready = {**READY, **(reading_level or {})}
    done: Counter[str] = Counter()
    for occ in await h.services.tasks.due_on(day):
        if only is not None and occ.kind not in only:
            continue
        plant = await h.services.inventory.plant(occ.plant_id)
        if occ.kind in (TaskKind.check, TaskKind.reservoir_check):
            advice = await h.container.get(Engine).guarded_advice(occ.plant_id)
            kind = advice.check_kind or CheckKind.finger_depth
            level = ready[kind]
            if not_ready and occ.plant_id in not_ready:
                level = NOT_READY[kind]
            response = CompletionInput(response=TaskResponse.reading, check_kind=kind, level=level)
        else:
            response = CompletionInput(
                response=_DONE_RESPONSES.get(occ.kind, TaskResponse.done),
                observation=ObservationKind.same
                if occ.kind in (TaskKind.follow_up, TaskKind.rescue_checkpoint)
                else None,
            )
        result = await h.services.tasks.complete(
            who,
            occ.id,
            plant.care_state_revision,
            response,
            operation_id=OperationId(f"e2e:answer:{occ.id}:{day}"),
        )
        done[f"{occ.kind.value}:{result.outcome}"] += 1
        await (
            h.settle()
        )  # one redraw per answer: the render queue's coalescing must not depend on timing
    await h.settle()
    return done

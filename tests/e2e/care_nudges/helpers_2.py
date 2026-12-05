"""Helpers of the T52b scenarios (M, P, S, T, U, V, W): small arrangements on top of T42's harness.

Nothing here replaces the harness: it only wraps the real services and the real stores the scenarios read.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select

from plantnurse.db.models.engine import DecisionRow, NudgeRow
from plantnurse.db.models.services import CareEventRow, TaskOccurrenceRow
from plantnurse.domain.actor import SYSTEM, Actor
from plantnurse.domain.ai import SpeciesKnowledge
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import (
    CareKind,
    CheckKind,
    NudgeKind,
    ReadingLevel,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    WateringSensitivity,
)
from plantnurse.domain.ids import OccurrenceId, OperationId, PlantId
from plantnurse.domain.nudges import Nudge, NudgeStore
from plantnurse.domain.services import (
    CareInput,
    CompletionInput,
    CompletionResult,
    NewOccurrence,
    Occurrence,
    ReadingInput,
    ReadingRecorded,
    SettingsUpdate,
)
from tests.e2e.harness import Harness, HarnessError, Member
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import species_output
from tests.fakes.household import CANONICAL_HOUSEHOLD, seed_cycles
from tests.fakes.telegram import RecordedMessage

# Items that never matter to a care-day scenario: lazy-fact questions and standing-risk fixes.
NOISE = {TaskKind.intake_question, TaskKind.risk_fix}


def _mentions(word: str) -> Callable[[dict[str, Any]], bool]:
    return lambda body: word in str(body["messages"]).lower()


def script_species(h: Harness) -> None:
    """Species profiles: the canonical species get their watering class (the profile gives the class a
    plant is checked by); anything else gets the fake's generic profile."""
    for data in CANONICAL_HOUSEHOLD.plants:
        if data.species_key is None:
            continue
        key = data.species_key.lower().split()[
            0
        ]  # profiles are kept per genus unless a species row says otherwise
        sensitivity = data.sensitivity or WateringSensitivity.average
        h.ai.script(
            "species_profile",
            ok(
                species_output(watering_sensitivity=sensitivity).model_copy(
                    update={"scientific_name": data.species_name}
                )
            ),
            repeat=True,
            match=_mentions(key),
        )
    h.ai.script("species_profile", ok(species_output()), repeat=True)


@asynccontextmanager
async def world(
    factory: Callable[..., AbstractAsyncContextManager[Harness]], keys: Sequence[str], **kwargs: Any
) -> AsyncIterator[Harness]:
    """A started harness with these canonical plants, the AI scripted before they are added (species by
    class) and then unavailable, so every decision is the estimator's (source fallback)."""
    async with factory(household=list(keys), load=False, **kwargs) as h:
        ai_down(h)
        await h.load_household()
        knowledge = h.container.get(SpeciesKnowledge)
        h.ai.available()
        for data in CANONICAL_HOUSEHOLD.plants:  # the profiles a plant's class comes from
            if data.key in keys and data.species_name is not None:
                await knowledge.get_or_create(data.species_name)
        h.ai.unavailable()
        await h.settle()
        yield h


def ai_down(h: Harness) -> None:
    """Every decision comes from the estimator (source fallback): deterministic and free."""
    script_species(h)
    h.ai.unavailable()


def pid(h: Harness, key: str) -> PlantId:
    return PlantId(h.ids[key])


async def seed_healthy(
    h: Harness, key: str, *, interval: int = 7, last_days_ago: int = 7, cycles: int = 3
) -> None:
    """Past calibration: n completed cycles of the interval, the last watering that many days ago."""
    await seed_cycles(
        h.services,
        key,
        cycles,
        interval,
        h.clock.now() - timedelta(days=last_days_ago),
        clock=h.clock,
    )


async def jump_to(h: Harness, when: datetime) -> None:
    """Set the clock over a stretch in which nothing is wanted (the scheduler would only run its idle jobs,
    half a second a tick). No tick runs here: the next advance_to catches up, as after downtime. Naive
    means household-local."""
    h.clock.set((when if when.tzinfo else when.replace(tzinfo=h.local(0).tzinfo)).astimezone(UTC))


async def chore_due(
    h: Harness, key: str, day: date, kind: TaskKind = TaskKind.rotate
) -> Occurrence:
    """A chore whose latest day is that day: the day becomes a care day by that item alone."""
    return await h.services.tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=pid(h, key),
            kind=kind,
            origin=TaskOrigin.recurrence,
            due_on=day,
            earliest_on=day - timedelta(days=7),
            latest_on=day,
            idempotency_key=f"e2e2:{kind.value}:{key}:{day}",
        ),
    )


async def timeline(
    h: Harness,
    key: str,
    kind: CareKind,
    check: CheckKind | None,
    events: Sequence[tuple[float, str, ReadingLevel | None]],
    member: Member | None = None,
) -> None:
    """Write a history through the real services: events are (days ago, "water" | "read", level), each
    recorded one minute after it happened (the clock goes there and is put back), oldest first."""
    actor = await h.actor_of(member or h.alex)
    back = h.clock.now()
    try:
        for days_ago, what, level in sorted(events, key=lambda e: -e[0]):
            at = back - timedelta(days=days_ago)
            h.clock.set(at + timedelta(minutes=1))
            if what == "water":
                await h.services.care.log_care(
                    actor, pid(h, key), CareInput(kind=kind, happened_at=at)
                )
            else:
                assert check is not None and level is not None
                await h.services.care.record_reading(
                    actor, pid(h, key), ReadingInput(check_kind=check, level=level, happened_at=at)
                )
    finally:
        h.clock.set(back)
    await h.settle()


async def finish(
    h: Harness,
    member: Member,
    occurrence_id: int,
    response: TaskResponse,
    *,
    key: str,
    happened_at: datetime | None = None,
) -> CompletionResult:
    """Answer a task through Tasks.complete as the member, with the revision the plant has now."""
    occurrence = await h.services.tasks.get(OccurrenceId(occurrence_id))
    revision = (await h.services.inventory.plant(occurrence.plant_id)).care_state_revision
    result = await h.services.tasks.complete(
        await h.actor_of(member),
        occurrence.id,
        revision,
        CompletionInput(response=response, happened_at=happened_at),
        operation_id=OperationId(f"e2e2:{key}:{occurrence_id}"),
    )
    await h.settle()
    return result


async def page_with(
    h: Harness, member: Member, day: date, plant: str, contains: str
) -> RecordedMessage:
    """The page of the day's care message (for this member) that lists the plant's item with these words."""
    for page in await h.care_message_pages(member, day):
        try:
            member.item_label(plant, contains, page)
        except HarnessError:
            continue
        return page
    raise HarnessError(f"no page of {day} has an item for {plant!r} containing {contains!r}")


async def open_items(h: Harness, key: str, *kinds: TaskKind) -> list[Occurrence]:
    """The plant's open or snoozed occurrences, without the noise kinds (or only the given kinds)."""
    found = await h.services.tasks.open_for_plant(pid(h, key))
    return [o for o in found if (o.kind in kinds if kinds else o.kind not in NOISE)]


async def update_settings(h: Harness, **fields: object) -> object:
    return await h.services.household.update_settings(
        await h.admin_actor(),
        SettingsUpdate(**fields),
    )


async def read(
    h: Harness,
    member: Member,
    key: str,
    kind: CheckKind,
    level: ReadingLevel,
    *,
    happened_at: datetime | None = None,
) -> ReadingRecorded:
    """A reading through the real service, as the member (the clock decides when it is recorded)."""
    actor: Actor = await h.actor_of(member)
    out = await h.services.care.record_reading(
        actor, pid(h, key), ReadingInput(check_kind=kind, level=level, happened_at=happened_at)
    )
    await h.settle()
    return out


async def water(
    h: Harness, member: Member, key: str, *, happened_at: datetime | None = None
) -> None:
    actor = await h.actor_of(member)
    await h.services.care.log_care(
        actor, pid(h, key), CareInput(kind=CareKind.water, happened_at=happened_at)
    )
    await h.settle()


async def nudges(h: Harness, kind: NudgeKind, day: date) -> list[Nudge]:
    return list(await h.container.get(NudgeStore).nudges_on(day, kind))


async def sent_on(h: Harness, kind: NudgeKind, day: date) -> dict[int, datetime]:
    """Telegram chat id to the time the member's copy of that day's nudge was sent."""
    store = h.container.get(NudgeStore)
    out: dict[int, datetime] = {}
    for nudge in await nudges(h, kind, day):
        for d in await store.deliveries(nudge.id):
            if d.sent_at is not None:
                member = next(m for m in h.members if h.ids[m.key] == d.member_id)
                out[member.telegram_id] = d.sent_at
    return out


async def advice_action(h: Harness, key: str) -> str:
    return str((await h.container.get(Engine).guarded_advice(pid(h, key))).action.value)


def _cell(value: object) -> object:
    if isinstance(value, datetime | date):
        return value.isoformat()
    return (
        getattr(value, "value", value) if not isinstance(value, int | float | str | None) else value
    )


async def table_dump(h: Harness) -> list[Any]:
    """Every row of the tables a care scenario changes, as plain values. Row ids are left out and the
    rows sorted: two plants evaluated in one tick may take their ids in either order."""
    out: list[str] = []
    for model in (CareEventRow, DecisionRow, TaskOccurrenceRow, NudgeRow):
        for row in await h.query(select(model)):
            cells = {c.name: _cell(getattr(row, c.name)) for c in model.__table__.columns}
            cells.pop("id", None)
            text = json.dumps([model.__tablename__, cells], sort_keys=True, default=str)
            out.append(
                re.sub(r"(risk(?:_fix)?:)\d+", r"\1#", text)
            )  # risk ids follow the plants' order
    return sorted(out)


async def traffic_hash(h: Harness) -> str:
    """The recorded traffic and the key tables, hashed (a test that sends nothing still has a state)."""
    dump = [h.traffic(), await table_dump(h)]
    return hashlib.sha256(json.dumps(dump, sort_keys=True, default=str).encode()).hexdigest()


async def show_traffic(h: Harness, name: str) -> None:
    """One line per test; the three-runs check compares these."""
    print(f"TRAFFIC {name} {await traffic_hash(h)}")


__all__ = [
    "NOISE",
    "advice_action",
    "ai_down",
    "chore_due",
    "finish",
    "jump_to",
    "nudges",
    "open_items",
    "page_with",
    "pid",
    "read",
    "script_species",
    "seed_healthy",
    "sent_on",
    "show_traffic",
    "table_dump",
    "timeline",
    "traffic_hash",
    "update_settings",
    "water",
    "world",
]

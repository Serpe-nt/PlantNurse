"""P7c: room_patterns reads each source once per call and gives the result it always gave (care-advisor.md 2.3)."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any, cast, get_args

from plantnurse.care import constants as k
from plantnurse.care.wording import PATTERN_LEAD, PATTERN_TEXT
from plantnurse.domain.care_advisor import RoomPattern, RoomPatternCause
from plantnurse.domain.enums import (
    Compass8,
    ObstructionPreset,
    PlantStatus,
    RoomKind,
    StandingRiskKind,
    WindowSizePreset,
)
from plantnurse.domain.errors import NotAvailable
from plantnurse.domain.ids import PlantId, RoomId
from tests.care.conftest import CareWorld
from tests.care.stubs import LightScript
from tests.care.test_health_h1a import sign

K = StandingRiskKind
BAD = (PlantStatus.stressed, PlantStatus.critical)


async def reference_patterns(
    w: CareWorld, room_id: RoomId | None = None
) -> tuple[RoomPattern, ...]:
    """The computation as it was before P7c: per room a plant listing, per plant its own clock reads, per room a risk read."""
    d, s = w.advisor.d, w.advisor.store
    rooms = sorted(await d.inventory.rooms(), key=lambda r: r.id)
    if room_id is not None:
        rooms = [r for r in rooms if r.id == room_id]
    found: list[RoomPattern] = []
    for room in rooms:
        if room.kind is RoomKind.outdoor or room.outdoor is not None:
            continue
        plants = [
            p
            for p in await d.inventory.plants_in_room(room.id)
            if p.archived_at is None and not p.outdoor
        ]
        signed: dict[PlantId, datetime] = {}
        for plant in plants:
            zone, today = await d.zone(), await d.today()
            first = today - timedelta(days=k.PATTERN_WINDOW_DAYS - 1)
            since = datetime.combine(first, time.min, zone)
            signs = [
                x.observed_at
                for x in await d.health.symptoms(plant.id, since=since, include_closed=True)
            ]
            signs += [
                h.happened_at
                for h in await d.health.status_history(plant.id, since=since)
                if h.new_status in BAD
            ]
            signs = [at for at in signs if first <= at.astimezone(zone).date() <= today]
            if signs:
                signed[plant.id] = min(signs)
        if len(signed) < k.PATTERN_MIN_PLANTS:
            continue
        risks = [r for r in await s.open_risks_all() if r.plant_id in set(signed)]
        counts = {c: sum(r.kind.value == c for r in risks) for c in k.PATTERN_CAUSES}
        best = max(counts.values())
        cause: RoomPatternCause
        if best > 0:
            cause = cast(RoomPatternCause, next(c for c in k.PATTERN_CAUSES if counts[c] == best))
        else:
            cause = "unknown"
            if d.weather is not None:
                try:
                    if (await d.weather.heating_season()).on:
                        cause = "dry_heated_air"
                except NotAvailable:
                    pass
        found.append(
            RoomPattern(
                room_id=room.id,
                plant_ids=tuple(sorted(signed)),
                since=await d.local(min(signed.values())),
                cause=cause,
                text=f"{PATTERN_LEAD} {PATTERN_TEXT[cause]}",
            )
        )
    return tuple(found)


async def new_room(w: CareWorld, n: int) -> RoomId:
    room = await w.inventory.quick_room(
        w.admin,
        f"Room {n}",
        Compass8.s,
        window=WindowSizePreset.medium,
        obstruction=ObstructionPreset.open_sky,
    )
    return room.id


async def seeded_household(w: CareWorld) -> list[RoomId]:
    """Five indoor rooms and a balcony: every cause, a lone sign, an archived sign, a window edge, a status change."""
    assert set(k.PATTERN_CAUSES) <= set(get_args(RoomPatternCause))
    w.weather.heating = True
    rooms = [await new_room(w, n) for n in range(5)]
    balcony = await w.room(outdoor=True)
    plants: dict[int, list[PlantId]] = {n: [] for n in range(5)}
    for n, count in enumerate((3, 3, 2, 1, 4)):
        for _ in range(count):
            plants[n].append(await w.plant(room_id=rooms[n], near_radiator=n == 0))
    for p in plants[0]:  # radiator room: signs, radiator risk
        await sign(w, p, days_ago=2)
        await w.advisor.evaluate_risks(p)
    for p in plants[1]:  # dark room: two of three signed, one 13 and one 14 days ago
        w.light.scripts[p] = LightScript(dli=0.4)
        await w.advisor.evaluate_risks(p)
    await sign(w, plants[1][0], days_ago=13)
    await sign(w, plants[1][1], days_ago=14)  # outside the window: a lone sign
    await w.set_status(plants[2][0], PlantStatus.stressed)  # a status change is a sign
    await sign(w, plants[2][1], days_ago=1)
    await sign(w, plants[3][0])  # alone in its room
    for p in plants[4]:
        await sign(w, p, days_ago=1)
    await w.inventory.archive(w.admin, plants[4][3])  # an archived plant's sign never counts
    await w.inventory.archive(w.admin, plants[4][2])
    await sign(w, await w.plant(room_id=balcony, outdoor=True))
    await sign(w, await w.plant(room_id=balcony, outdoor=True))
    return rooms


async def test_the_result_equals_the_reference_computation_on_a_seeded_household(
    world: CareWorld,
) -> None:
    w = world
    rooms = await seeded_household(w)
    expected = await reference_patterns(w)
    assert {p.cause for p in expected} >= {
        "radiator",
        "dry_heated_air",
    }  # the household is not trivial
    assert len(expected) >= 3
    assert await w.advisor.room_patterns() == expected
    for room in [*rooms, RoomId(max(rooms) + 1)]:  # one room at a time, the balcony included
        assert await w.advisor.room_patterns(room) == await reference_patterns(w, room)
    w.weather.heating = None  # the fallback cause reads the weather: unavailable counts as off
    assert await w.advisor.room_patterns() == await reference_patterns(w)
    w.advance(days=1)  # the window moves with the day
    assert await w.advisor.room_patterns() == await reference_patterns(w)


class Counter:
    """Counts the calls of the named async methods on an object, keeping the object's behaviour."""

    def __init__(self, obj: Any, *names: str) -> None:
        self.calls = dict.fromkeys(names, 0)
        for name in names:
            original = getattr(obj, name)

            async def counted(*a: Any, _n: str = name, _f: Any = original, **kw: Any) -> Any:
                self.calls[_n] += 1
                return await _f(*a, **kw)

            setattr(obj, name, counted)


async def test_each_shared_source_is_read_once_per_call(world: CareWorld) -> None:
    w = world
    await seeded_household(w)
    d = w.advisor.d
    inventory = Counter(d.inventory, "plants", "plants_in_room", "rooms")
    household = Counter(d.household, "time_zone")
    risks = Counter(w.advisor.store, "open_risks_all")
    weather = Counter(d.weather, "heating_season")
    await w.advisor.room_patterns()
    assert inventory.calls == {"plants": 1, "plants_in_room": 0, "rooms": 1}
    assert household.calls["time_zone"] <= 2  # the zone once; the local day once
    assert risks.calls["open_risks_all"] == 1
    assert weather.calls["heating_season"] <= 1


async def test_a_household_without_two_plants_in_a_room_reads_nothing_per_plant(
    world: CareWorld,
) -> None:
    w = world
    for n in range(3):  # three rooms, one plant each, all with signs: no pattern is possible
        room = await new_room(w, n)
        await sign(w, await w.plant(room_id=room))
    health = Counter(w.advisor.d.health, "symptoms", "status_history")
    risks = Counter(w.advisor.store, "open_risks_all")
    assert await w.advisor.room_patterns() == ()
    assert health.calls == {"symptoms": 0, "status_history": 0}
    assert risks.calls["open_risks_all"] == 0


async def test_a_room_stops_reading_plants_once_a_pattern_is_out_of_reach(
    world: CareWorld,
) -> None:
    w = world
    room = await new_room(w, 0)
    plants = [await w.plant(room_id=room) for _ in range(4)]
    await sign(w, plants[2])  # only the third of four has a sign
    await sign(w, plants[3])
    health = Counter(w.advisor.d.health, "symptoms")
    expected = await reference_patterns(w)
    health.calls["symptoms"] = 0
    assert await w.advisor.room_patterns() == expected
    assert health.calls["symptoms"] == 4  # two signs among four plants can still make one
    await w.inventory.archive(w.admin, plants[3])
    health.calls["symptoms"] = 0
    assert await w.advisor.room_patterns() == ()
    assert health.calls["symptoms"] == 2  # [none, none] of three: the third could not make two

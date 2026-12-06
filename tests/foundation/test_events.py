from __future__ import annotations

import asyncio
import dataclasses
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, text

from plantnurse import events as events_module
from plantnurse.app import App, build_app
from plantnurse.clock import ManualClock
from plantnurse.config import DEFAULTS, Settings
from plantnurse.container import Container
from plantnurse.db.migrate import upgrade_to_head
from plantnurse.db.models.core import OutboxDeliveryRow
from plantnurse.events import Event, emit, event_class

from .conftest import START


class PingEvent(Event):
    event_type = "test_ping"
    n: int


class PongEvent(Event):
    event_type = "test_pong"


def test_event_registry_rebuilds_by_type_and_refuses_clashes() -> None:
    assert event_class("test_ping") is PingEvent
    with pytest.raises(LookupError):
        event_class("test_nothing")
    with pytest.raises(ValueError, match="already registered"):

        class Clash(Event):
            event_type = "test_ping"


def test_event_is_frozen_and_needs_an_aware_time() -> None:
    event = PingEvent(n=1, occurred_at=START)
    with pytest.raises(ValueError):
        PingEvent(n=1, occurred_at=START.replace(tzinfo=None))
    with pytest.raises(ValueError):
        event.n = 2  # type: ignore[misc]


async def start(settings: Settings, clock: ManualClock) -> App:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    upgrade_to_head(settings, clock)
    return build_app(settings, clock, None, None, packages=[])


@pytest.fixture
async def app(settings: Settings, clock: ManualClock) -> AsyncIterator[App]:
    built = await start(settings, clock)
    yield built
    await built.container.db.close()


async def put(c: Container, n: int, clock: ManualClock) -> None:
    async with c.db.transaction() as session:
        await emit(session, PingEvent(n=n, occurred_at=clock.now()))


async def test_rolled_back_event_is_never_delivered(app: App, clock: ManualClock) -> None:
    seen: list[int] = []

    async def handler(event: PingEvent) -> None:
        seen.append(event.n)

    app.container.events.subscribe(PingEvent, "t.sub", handler)
    with pytest.raises(RuntimeError):
        async with app.container.db.transaction() as session:
            await emit(session, PingEvent(n=1, occurred_at=clock.now()))
            raise RuntimeError("rollback")
    await app.drain_events()
    assert seen == []
    async with app.container.db.session() as session:
        assert (await session.execute(text("SELECT count(*) FROM outbox"))).scalar_one() == 0


async def test_event_survives_a_restart_and_is_replayed(
    settings: Settings, clock: ManualClock
) -> None:
    first = await start(settings, clock)
    await put(first.container, 7, clock)  # committed; the dispatcher never ran
    await first.container.db.close()

    second = build_app(settings, clock, None, None, packages=[])
    seen: list[tuple[int, int | None]] = []

    async def handler(event: PingEvent) -> None:
        seen.append((event.n, event.event_id))

    second.container.events.subscribe(PingEvent, "t.sub", handler)
    await second.prepare()  # replays the outbox
    assert seen == [(7, 1)]
    await second.drain_events()
    assert len(seen) == 1
    await second.container.db.close()


async def test_failing_subscriber_retries_while_the_healthy_one_gets_one_delivery(
    app: App, clock: ManualClock
) -> None:
    healthy: list[int] = []
    attempts: list[int] = []

    async def good(event: PingEvent) -> None:
        healthy.append(event.n)

    async def flaky(event: PingEvent) -> None:
        attempts.append(event.n)
        if len(attempts) <= 2:
            raise RuntimeError("not yet")

    bus = app.container.events
    bus.subscribe(PingEvent, "t.good", good)
    bus.subscribe(PingEvent, "t.flaky", flaky)
    await put(app.container, 1, clock)
    await app.drain_events()
    assert (healthy, len(attempts)) == ([1], 1)
    await app.drain_events()  # still inside the 1 s backoff
    assert len(attempts) == 1
    clock.advance(timedelta(seconds=1))
    await app.drain_events()
    assert len(attempts) == 2
    clock.advance(timedelta(seconds=4))  # second backoff is 5 s
    await app.drain_events()
    assert len(attempts) == 2
    clock.advance(timedelta(seconds=1))
    await app.drain_events()
    assert (healthy, len(attempts)) == ([1], 3)
    async with app.container.db.session() as session:
        cols = (OutboxDeliveryRow.subscriber, OutboxDeliveryRow.state, OutboxDeliveryRow.attempts)
        rows = {r[0]: (r[1], r[2]) for r in (await session.execute(select(*cols))).all()}
    assert rows == {"t.good": ("done", 1), "t.flaky": ("done", 3)}


async def test_always_failing_handler_is_marked_failed_after_five_attempts(
    app: App, clock: ManualClock, caplog: pytest.LogCaptureFixture
) -> None:
    other: list[int] = []
    calls = 0

    async def broken(event: PingEvent) -> None:
        nonlocal calls
        calls += 1
        raise RuntimeError("text that must not be stored")

    async def fine(event: PingEvent) -> None:
        other.append(event.n)

    app.container.events.subscribe(PingEvent, "t.broken", broken)
    app.container.events.subscribe(PingEvent, "t.fine", fine)
    await put(app.container, 1, clock)
    for _ in range(8):
        await app.drain_events()
        clock.advance(timedelta(minutes=3))
    assert calls == 5
    await put(app.container, 2, clock)
    await app.drain_events()
    assert other == [1, 2]  # later events still reach the other subscriber
    async with app.container.db.session() as session:
        cols = (
            OutboxDeliveryRow.outbox_id,
            OutboxDeliveryRow.state,
            OutboxDeliveryRow.attempts,
            OutboxDeliveryRow.last_error,
        )
        stmt = select(*cols).where(OutboxDeliveryRow.subscriber == "t.broken").order_by(cols[0])
        rows = (await session.execute(stmt)).all()
    assert tuple(rows[0]) == (1, "failed", 5, "RuntimeError")
    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert any(
        getattr(r, "subscriber", None) == "t.broken" and getattr(r, "event_id", None) == 1
        for r in errors
    )


async def test_idempotent_subscriber_reaches_the_same_state_on_a_repeat(
    app: App, clock: ManualClock
) -> None:
    seen: set[int] = set()

    async def handler(event: PingEvent) -> None:
        assert event.event_id is not None
        seen.add(event.event_id)  # keyed by the event ID

    app.container.events.subscribe(PingEvent, "t.idem", handler)
    await put(app.container, 1, clock)
    await app.drain_events()
    stored = event_class("test_ping").model_validate({"n": 1, "occurred_at": START, "event_id": 1})
    await handler(PingEvent.model_validate(stored.model_dump()))  # the same event delivered again
    assert seen == {1}


async def test_subscriber_names_are_unique_and_unsubscribed_types_are_ignored(
    app: App, clock: ManualClock
) -> None:
    async def noop(event: PingEvent) -> None: ...

    app.container.events.subscribe(PingEvent, "t.one", noop)
    with pytest.raises(ValueError, match=r"t\.one"):
        app.container.events.subscribe(PingEvent, "t.one", noop)
    async with app.container.db.transaction() as session:
        await emit(session, PongEvent(occurred_at=clock.now()))
    await app.drain_events()
    async with app.container.db.session() as session:
        assert (
            await session.execute(text("SELECT count(*) FROM outbox_deliveries"))
        ).scalar_one() == 0


async def test_commit_wakes_the_dispatcher_once_started(app: App, clock: ManualClock) -> None:
    seen: list[int] = []

    async def handler(event: PingEvent) -> None:
        seen.append(event.n)

    app.container.events.subscribe(PingEvent, "t.wake", handler)
    app.container.events.enable_wake(True)
    await put(app.container, 3, clock)
    await app.container.events.close()  # waits for the background dispatch
    assert seen == [3]


async def test_a_new_subscriber_sees_only_events_emitted_after_it_first_existed(
    settings: Settings, clock: ManualClock
) -> None:
    old: list[int] = []
    new: list[int] = []

    async def old_handler(event: PingEvent) -> None:
        old.append(event.n)

    async def new_handler(event: PingEvent) -> None:
        new.append(event.n)

    first = await start(settings, clock)
    first.container.events.subscribe(PingEvent, "t.old", old_handler)
    await first.prepare()  # t.old is seen here, before any event
    await put(first.container, 1, clock)
    await put(first.container, 2, clock)  # committed; the dispatcher never ran
    await first.container.db.close()

    second = build_app(settings, clock, None, None, packages=[])
    second.container.events.subscribe(PingEvent, "t.old", old_handler)
    second.container.events.subscribe(PingEvent, "t.new", new_handler)
    await second.prepare()
    assert (old, new) == ([1, 2], [])
    await put(second.container, 3, clock)
    await second.drain_events()
    assert (old, new) == ([1, 2, 3], [3])

    async with second.container.db.session() as session:
        floor = await second.container.state_for("foundation").get(session, "subscriber_from:t.new")
    assert floor == {"outbox_id": 2}  # the top ID when t.new was first seen
    await second.container.db.close()

    third = build_app(settings, clock, None, None, packages=[])  # a restart keeps the floor
    third.container.events.subscribe(PingEvent, "t.new", new_handler)
    await third.prepare()
    await third.drain_events()
    assert new == [3]
    await third.container.db.close()


async def floor_of(c: Container, name: str) -> object:
    async with c.db.session() as session:
        return await c.state_for("foundation").get(session, f"subscriber_from:{name}")


async def forget_floors(c: Container, *names: str) -> None:
    async with c.db.transaction() as session:
        for name in names:
            await session.execute(
                text("DELETE FROM package_state WHERE package = 'foundation' AND key = :k"),
                {"k": f"subscriber_from:{name}"},
            )


def recorder(into: list[int]) -> Callable[[PingEvent], Awaitable[None]]:
    async def handler(event: PingEvent) -> None:
        into.append(event.n)

    return handler


async def test_prepare_records_a_new_subscriber_before_a_startup_hook_emits(
    settings: Settings, clock: ManualClock
) -> None:
    old: list[int] = []
    new: list[int] = []
    first = await start(settings, clock)
    first.container.events.subscribe(PingEvent, "t.old", recorder(old))
    await first.prepare()
    await put(first.container, 1, clock)
    await first.container.db.close()

    second = build_app(settings, clock, None, None, packages=[])
    second.container.events.subscribe(PingEvent, "t.old", recorder(old))
    second.container.events.subscribe(PingEvent, "t.new", recorder(new))

    async def hook() -> None:
        await put(second.container, 2, clock)

    second.container.on_startup(hook)
    await second.prepare()
    # t.new existed before the hook emitted, so it gets that event but not the older one
    assert (old, new) == ([1, 2], [2])
    assert await floor_of(second.container, "t.new") == {"outbox_id": 1}
    await second.container.db.close()


async def test_a_subscriber_with_delivery_rows_but_no_floor_starts_from_zero(
    settings: Settings, clock: ManualClock
) -> None:
    a: list[int] = []
    first = await start(settings, clock)
    first.container.events.subscribe(PingEvent, "t.a", recorder(a))
    first.container.events.subscribe(PingEvent, "t.other", recorder([]))
    await first.prepare()
    await put(first.container, 1, clock)
    await first.drain_events()
    await put(first.container, 2, clock)  # committed; never scheduled
    await forget_floors(first.container, "t.a")  # t.other keeps its key, so floors exist
    await first.container.db.close()

    second = build_app(settings, clock, None, None, packages=[])
    second.container.events.subscribe(PingEvent, "t.a", recorder(a))
    second.container.events.subscribe(PingEvent, "t.other", recorder([]))
    await second.prepare()
    assert a == [1, 2]  # event 1 was done once; event 2 is not lost to a floor at the top ID
    assert await floor_of(second.container, "t.a") == {"outbox_id": 0}
    await second.container.db.close()


async def test_a_legacy_database_without_floors_gives_every_subscriber_floor_zero(
    settings: Settings, clock: ManualClock
) -> None:
    a: list[int] = []
    b: list[int] = []
    first = await start(settings, clock)
    first.container.events.subscribe(PingEvent, "t.a", recorder(a))
    first.container.events.subscribe(PingEvent, "t.b", recorder(b))
    await first.prepare()
    await put(first.container, 1, clock)
    await first.drain_events()
    await put(first.container, 2, clock)
    await forget_floors(
        first.container, "t.a", "t.b"
    )  # the database as it was before floors existed
    await first.container.db.close()

    second = build_app(settings, clock, None, None, packages=[])
    second.container.events.subscribe(PingEvent, "t.a", recorder(a))
    second.container.events.subscribe(PingEvent, "t.b", recorder(b))
    await second.prepare()
    assert (a, b) == ([1, 2], [1, 2])
    assert await floor_of(second.container, "t.a") == {"outbox_id": 0}
    assert await floor_of(second.container, "t.b") == {"outbox_id": 0}
    await second.container.db.close()


async def test_a_subscriber_added_after_the_floors_were_recorded_gets_every_later_event(
    app: App, clock: ManualClock
) -> None:
    early: list[int] = []
    late: list[int] = []
    app.container.events.subscribe(PingEvent, "t.early", recorder(early))
    await put(app.container, 1, clock)
    await app.drain_events()  # floors are recorded and event 1 is scheduled
    app.container.events.subscribe(PingEvent, "t.late", recorder(late))  # at run time
    await put(app.container, 2, clock)
    await app.drain_events()  # the first drain that sees t.late runs after event 2 exists
    assert (early, late) == ([1, 2], [2])
    assert await floor_of(app.container, "t.late") == {"outbox_id": 1}


async def test_a_fresh_database_gives_floor_zero_even_when_events_come_before_the_first_drain(
    app: App, clock: ManualClock
) -> None:
    seen: list[int] = []
    await put(app.container, 1, clock)
    app.container.events.subscribe(PingEvent, "t.first", recorder(seen))
    await app.drain_events()
    assert seen == [1]
    assert await floor_of(app.container, "t.first") == {"outbox_id": 0}


async def test_a_handler_over_the_hang_guard_is_a_failed_attempt_and_others_still_get_the_event(
    app: App, clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        events_module,
        "DEFAULTS",
        dataclasses.replace(DEFAULTS, outbox_handler_timeout=timedelta(milliseconds=50)),
    )
    seen: list[int] = []

    async def hangs(event: PingEvent) -> None:
        await asyncio.Event().wait()

    async def fine(event: PingEvent) -> None:
        seen.append(event.n)

    app.container.events.subscribe(PingEvent, "t.hangs", hangs)
    app.container.events.subscribe(PingEvent, "t.fine", fine)
    await put(app.container, 1, clock)
    await asyncio.wait_for(app.drain_events(), timeout=5)
    assert seen == [1]
    async with app.container.db.session() as session:
        cols = (
            OutboxDeliveryRow.subscriber,
            OutboxDeliveryRow.state,
            OutboxDeliveryRow.attempts,
            OutboxDeliveryRow.last_error,
            OutboxDeliveryRow.next_attempt_at,
        )
        rows = {r[0]: tuple(r[1:]) for r in (await session.execute(select(*cols))).all()}
    assert rows["t.fine"][:2] == ("done", 1)
    assert rows["t.hangs"] == ("pending", 1, "TimeoutError", clock.now() + timedelta(seconds=1))


def test_tests_path_is_importable() -> None:
    assert Path(__file__).exists()

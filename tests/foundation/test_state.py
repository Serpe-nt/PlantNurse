from __future__ import annotations

import json
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text

from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Container
from plantnurse.state import canonical_dumps

from .conftest import START


@pytest.fixture
async def container(settings: Settings, clock: ManualClock) -> AsyncIterator[Container]:
    from plantnurse.app import build_app
    from plantnurse.db.migrate import upgrade_to_head

    settings.data_dir.mkdir(parents=True)
    upgrade_to_head(settings, clock)
    app = build_app(settings, clock, None, None, packages=[])
    yield app.container
    await app.container.db.close()


async def test_set_get_roundtrip_and_sorted_keys(container: Container) -> None:
    handle = container.state_for("engine")
    async with container.db.transaction() as session:
        await handle.set(session, "k", {"b": 1, "a": [True, None, 1.5, "é"]})
    async with container.db.session() as session:
        assert await handle.get(session, "k") == {"a": [True, None, 1.5, "é"], "b": 1}
        assert await handle.get(session, "missing") is None
        stored = (await session.execute(text("SELECT value FROM package_state"))).scalar_one()
    assert stored == '{"a":[true,null,1.5,"é"],"b":1}'
    assert json.loads(stored)["b"] == 1


async def test_rolled_back_write_is_absent(container: Container) -> None:
    handle = container.state_for("engine")
    with pytest.raises(RuntimeError):
        async with container.db.transaction() as session:
            await handle.set(session, "k", 1)
            raise RuntimeError("boom")
    async with container.db.session() as session:
        assert await handle.get(session, "k") is None


async def test_handles_are_isolated_per_package(container: Container) -> None:
    bot, engine = container.state_for("bot"), container.state_for("engine")
    assert container.state_for("bot") is bot
    async with container.db.transaction() as session:
        await bot.set(session, "secret", "x")
        await bot.set(session, "p:1", 1)
        await bot.set(session, "p:2", 2)
        await bot.set(session, "q:1", 3)
    async with container.db.session() as session:
        assert await engine.get(session, "secret") is None
    assert await engine.list() == {}
    assert await bot.list("p:") == {"p:1": 1, "p:2": 2}
    assert list((await bot.list()).keys()) == ["p:1", "p:2", "q:1", "secret"]


async def test_sixty_five_kb_is_refused(container: Container) -> None:
    handle = container.state_for("engine")
    async with container.db.transaction() as session:
        await handle.set(session, "ok", "x" * 60_000)
        with pytest.raises(ValueError, match="64 KB"):
            await handle.set(session, "big", "x" * 65 * 1024)


async def test_increment_set_if_absent_delete(container: Container) -> None:
    handle = container.state_for("foundation")
    async with container.db.transaction() as session:
        assert await handle.increment(session, "n") == 1
        assert await handle.increment(session, "n", 4) == 5
        assert await handle.set_if_absent(session, "once", {"a": 1}) is True
        assert await handle.set_if_absent(session, "once", {"a": 2}) is False
        await handle.delete(session, "n")
    async with container.db.session() as session:
        assert await handle.get(session, "n") is None
        assert await handle.get(session, "once") == {"a": 1}


def test_canonical_dumps() -> None:
    assert (
        canonical_dumps({"b": [1, {"d": 1, "c": 2}], "a": -0.0})
        == '{"a":0.0,"b":[1,{"c":2,"d":1}]}'
    )
    assert canonical_dumps(0.1) == "0.1"
    with pytest.raises(ValueError):
        canonical_dumps(float("nan"))
    with pytest.raises(TypeError):
        canonical_dumps({1: 2})
    assert START.year == 2026

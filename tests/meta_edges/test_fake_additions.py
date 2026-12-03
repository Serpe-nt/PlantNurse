"""Fake additions: error kinds, chat diagnostics, batch order, pending updates, plant ids."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import get_args

import pytest

from plantnurse.clock import ManualClock
from plantnurse.domain.ai import AiErrorKind
from plantnurse.domain.enums import HeightSource, LightClass, SunTolerance, Wall
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.light_weather import RoomFrame, WindowFrame
from tests.fakes.claude_client import FakeClaudeClient, ok
from tests.fakes.light_weather import FakeLight
from tests.fakes.telegram import RecordingSession

ROUTE_BODY = {
    "model": "claude-sonnet-5-5",
    "max_tokens": 100,
    "system": [{"type": "text", "text": "A"}, {"type": "text", "text": "# route: chat\nR"}],
    "messages": [{"role": "user", "content": "hi"}],
}
NOW = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)


def test_ai_error_kind_has_transport_and_malformed_response() -> None:
    kinds = set(get_args(AiErrorKind))
    assert {"transport", "malformed_response"} <= kinds
    assert len(kinds) == 8


async def test_ok_diagnostics_reach_the_message() -> None:
    client = FakeClaudeClient()
    client.script(
        "chat",
        ok(
            "a",
            diagnostics={
                "cache_miss_reason": {"type": "messages_changed", "cache_missed_input_tokens": 12}
            },
        ),
    )
    client.script("chat", ok("b"))
    first = await client.beta.messages.create(**ROUTE_BODY)
    second = await client.beta.messages.create(**ROUTE_BODY)
    assert first.diagnostics is not None
    assert first.diagnostics.cache_miss_reason is not None
    assert first.diagnostics.cache_miss_reason.type == "messages_changed"
    assert second.diagnostics is None


async def test_ok_diagnostics_survive_a_stream() -> None:
    client = FakeClaudeClient()
    client.script("chat", ok("a", diagnostics={"cache_miss_reason": None}))
    async with client.beta.messages.stream(**ROUTE_BODY) as stream:
        final = await stream.get_final_message()
    assert final.diagnostics is not None


async def _batch(client: FakeClaudeClient) -> str:
    for cid in ("a", "b", "c"):
        client.script_batch(cid, ok(cid.upper()))
    params = {**ROUTE_BODY}
    batch = await client.messages.batches.create(
        requests=[{"custom_id": c, "params": params} for c in ("a", "b", "c")]
    )
    return str(batch.id)


async def _ids(client: FakeClaudeClient, batch_id: str) -> list[str]:
    return [i.custom_id async for i in await client.messages.batches.results(batch_id)]


async def test_finish_batch_order_and_default() -> None:
    client = FakeClaudeClient()
    batch_id = await _batch(client)
    client.finish_batch(batch_id, order=["c", "a", "b"])
    assert await _ids(client, batch_id) == ["c", "a", "b"]
    other = await _batch(client)
    client.finish_batch(other)
    assert await _ids(client, other) == ["a", "b", "c"]


@pytest.mark.parametrize(
    "order", [["a", "b"], ["a", "b", "z"], ["a", "a", "b"], ["a", "b", "c", "c"]]
)
async def test_finish_batch_order_must_name_exactly_the_batch(order: list[str]) -> None:
    client = FakeClaudeClient()
    batch_id = await _batch(client)
    with pytest.raises(ValueError):
        client.finish_batch(batch_id, order=order)
    assert (await client.messages.batches.retrieve(batch_id)).processing_status == "in_progress"


def test_pending_updates_counts_unserved() -> None:
    session = RecordingSession(ManualClock(NOW))
    assert session.pending_updates() == 0
    session.text(5, "one")
    session.text(5, "two")
    assert session.pending_updates() == 2


async def test_pending_updates_drops_as_get_updates_serves() -> None:
    from aiogram import Bot

    session = RecordingSession(ManualClock(NOW))
    bot = Bot("1:TEST", session=session)
    session.text(5, "one")
    session.text(5, "two")
    assert len(await bot.get_updates(limit=1)) == 1
    assert session.pending_updates() == 1
    await bot.get_updates()
    assert session.pending_updates() == 0


async def test_light_plant_takes_a_given_id_and_refuses_a_taken_one() -> None:
    light = FakeLight(ManualClock(NOW))
    arrange = light.arrange
    room = await arrange.room(
        RoomFrame(width_m=3.0, depth_m=4.0, height_m=2.5, rotation_deg=0.0),
        [WindowFrame(wall=Wall.A, offset_m=1.0, width_m=1.2, height_m=1.4, sill_m=0.9)],
    )
    assert await arrange.plant(room, 1.5, 2.0, 0.6, plant_id=PlantId(101)) == 101
    with pytest.raises(ValueError, match="taken"):
        await arrange.plant(room, 1.5, 2.0, 0.6, plant_id=PlantId(101))
    # an auto ID never reuses the given one
    auto = await arrange.plant(room, 1.0, 1.0, 0.6)
    assert auto != 101
    assert await arrange.plant(room, 1.0, 1.0, 0.6, plant_id=PlantId(7)) == 7


_FRAME = RoomFrame(width_m=3.0, depth_m=4.0, height_m=2.5, rotation_deg=0.0)
_WINDOW = WindowFrame(wall=Wall.A, offset_m=1.0, width_m=1.2, height_m=1.4, sill_m=0.9)


async def test_light_room_takes_a_given_id_and_refuses_a_taken_one() -> None:
    arrange = FakeLight(ManualClock(NOW)).arrange
    assert await arrange.room(_FRAME, [_WINDOW], room_id=RoomId(50)) == 50
    with pytest.raises(ValueError, match="taken"):
        await arrange.room(_FRAME, [_WINDOW], room_id=RoomId(50))


async def test_light_room_auto_ids_skip_a_given_id() -> None:
    light = FakeLight(ManualClock(NOW))
    arrange = light.arrange
    first = await arrange.room(_FRAME, [_WINDOW])
    taken = RoomId(first + 3)  # where the auto counter is headed (a window takes the next id)
    await arrange.room(_FRAME, [_WINDOW], room_id=taken)
    autos = [await arrange.room(_FRAME, [_WINDOW]) for _ in range(4)]
    assert taken not in autos and len({first, taken, *autos}) == 6


async def test_light_plant_height_source_reaches_the_profile_and_the_verdict() -> None:
    light = FakeLight(ManualClock(NOW))
    arrange = light.arrange
    await arrange.set_location(52.0, 5.0, 10.0, "Europe/Amsterdam")
    await arrange.weather_ready()
    room = await arrange.room(_FRAME, [_WINDOW])
    plain = await arrange.plant(room, 1.5, 2.0, 0.6)
    entered = await arrange.plant(room, 1.5, 2.0, 0.6, height_source=HeightSource.entered)
    preset = await arrange.plant(room, 1.5, 2.0, 0.6, height_source=HeightSource.preset)
    for plant_id, source in (
        (plain, HeightSource.default),
        (entered, HeightSource.entered),
        (preset, HeightSource.preset),
    ):
        assert (await light.monthly_profile(plant_id)).height_source is source
        verdict = await light.light_verdict(
            plant_id, LightClass.bright_indirect, SunTolerance.medium
        )
        assert verdict.height_source is source

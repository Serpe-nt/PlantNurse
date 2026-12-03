"""Flow storage on fsm_state (section 11): state and screen record survive a restart."""

from __future__ import annotations

from plantnurse.bot.storage import SqliteStorage, clear_chat
from plantnurse.domain.ids import MemberId
from tests.bot.conftest import ADMIN, Harness


def fresh_storage(h: Harness) -> SqliteStorage:
    """A second storage object on the same database: what a restarted process would build."""
    return SqliteStorage(h.app.container.db, h.clock, h.app.container.bot.id)


async def test_state_data_and_the_screen_record_survive_a_restart(harness: Harness) -> None:
    h = harness
    h.session.text(ADMIN, "/start")
    await h.pump()
    storage = h.app.container.dispatcher.fsm.storage
    assert isinstance(storage, SqliteStorage)
    key = storage.key(ADMIN, "default")
    await storage.set_state(key, "tflow:waiting")
    await storage.set_data(key, {"plant": 7})
    again = fresh_storage(h)
    assert await again.get_state(key) == "tflow:waiting"
    assert await again.get_data(key) == {"plant": 7}
    record = await again.read_record(ADMIN, "nav")
    assert record is not None and record["message_id"] == h.screen(ADMIN).message_id
    out = await again.read_record(ADMIN, "out")
    assert out is not None and out["latest_message_id"] == h.screen(ADMIN).message_id


async def test_clear_chat_removes_flow_and_screen_but_keeps_the_out_record(
    harness: Harness,
) -> None:
    h = harness
    h.session.text(ADMIN, "/start")
    await h.pump()
    storage = fresh_storage(h)
    await storage.set_state(storage.key(ADMIN, "default"), "tflow:waiting")
    member = await h.world.services.users.member_by_telegram_id(ADMIN)
    assert member is not None
    await clear_chat(h.app.container, ADMIN, MemberId(member.id))
    assert await storage.get_state(storage.key(ADMIN, "default")) is None
    assert await storage.read_record(ADMIN, "nav") is None
    assert await storage.read_record(ADMIN, "out") is not None

"""Urgent alerts: Acknowledge, shared "seen by", and the MessageMap record (brief criteria 2 and 20)."""

from __future__ import annotations

from plantnurse.domain.enums import DeliveryState
from tests.bot.nudges.conftest import ADMIN, HELPER, Runner
from tests.bot.nudges.test_delivery import alert


async def test_an_alert_is_mapped_acknowledged_by_one_and_seen_in_every_copy(
    runner: Runner,
) -> None:
    nudge = await alert(runner, ["alex", "anna"])
    await runner.release()
    assert await runner.state_of(nudge, "alex") is DeliveryState.sent
    for page in await runner.world.nudges.pages(nudge.id):
        assert await runner.world.services.message_map.lookup(
            page.chat_id, page.message_id
        ) == runner.plant("basil")
    assert any("Acknowledge" in label for label in runner.labels(HELPER))
    await runner.tap(HELPER, "Acknowledge")
    for uid in (ADMIN, HELPER):
        assert "Seen by Anna" in runner.text(uid)
        assert not any("Acknowledge" in label for label in runner.labels(uid))

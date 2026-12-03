from __future__ import annotations

from tests.bot.conftest import ADMIN, Harness


async def test_start_opens_home(harness: Harness) -> None:
    harness.session.text(ADMIN, "/start")
    await harness.pump()
    screen = harness.screen(ADMIN)
    print(screen.text)
    print([[b.text for b in r] for r in screen.rows])
    assert "PlantNurse" in screen.text

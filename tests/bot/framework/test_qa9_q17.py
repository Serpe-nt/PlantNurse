"""QA round 9, TG-6: the Ukrainian chrome row must fit three buttons side by side without truncation."""

from __future__ import annotations

from typing import Any

from tests.bot.conftest import ADMIN, Harness
from tests.bot.framework.test_navigation import PKG
from tests.bot.framework.test_ukrainian_framework import start, to_ukrainian

# Telegram Desktop cut "Додати росл..." from a three-button row; the longest word that fit was 8 letters.
MAX_LABEL_LETTERS = 8


async def test_the_ukrainian_chrome_row_labels_are_short_enough_not_to_truncate(
    make_harness: Any,
) -> None:
    h: Harness = await make_harness(subpackages=PKG)
    await to_ukrainian(h, ADMIN)
    await start(h, ADMIN)
    labels = [b.text.removeprefix("🔒 ").split(" ", 1)[1] for b in h.buttons(ADMIN)][-3:]
    assert labels == ["Головна", "Сьогодні", "Додати"]
    assert all(len(label) <= MAX_LABEL_LETTERS for label in labels)

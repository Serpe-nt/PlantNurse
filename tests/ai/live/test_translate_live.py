"""Live check of the translate route (not run by default; --run-live). Expected cost in the docstring."""

from __future__ import annotations

import re

import pytest

from plantnurse.ai.gateway import Gateway
from plantnurse.ai.translations import SqlTranslations
from plantnurse.clock import ManualClock
from plantnurse.container import Database
from plantnurse.domain.enums import Language, Route
from tests.ai.conftest import call_rows

pytestmark = pytest.mark.live
CYRILLIC = re.compile("[А-Яа-яІіЇїЄєҐґ]")


async def test_a_small_batch_comes_back_translated_and_passes_every_check(
    live_gateway: Gateway, live_db: Database, manual_clock: ManualClock
) -> None:
    """One batch of four texts (a plain one, tags, a placeholder, an emoji with a name) on claude-haiku-5-5
    at low effort: every item passes the per-item checks at the first try, none is marked failed, and the
    ledger row names the Haiku model with a known cost. Expected cost: under $0.01 (about 3,500 input tokens
    at $0.10 and 300 output tokens at $0.50 per million)."""
    translations = SqlTranslations(db=live_db, gateway=live_gateway, clock=manual_clock)
    sources = (
        "Water the plant when the top 2 cm of soil are dry.",
        "Mist the <b>leaves</b> twice a week.",
        "Look for {count} signs of root rot.",
        "Done for Monty 🌱",
    )
    await translations.request(Language.uk, sources)
    report = await translations.run_job()
    assert report.calls == 1 and report.failed == 0 and not report.stopped
    shown = await translations.show(Language.uk, sources)
    assert all(
        CYRILLIC.search(text) and text != source
        for text, source in zip(shown, sources, strict=True)
    )
    assert "Monty" in shown[3] and "{count}" in shown[2] and "<b>" in shown[1]
    (row,) = await call_rows(live_db)
    assert row.route is Route.translate and row.served_model == "claude-haiku-5-5"
    assert not row.cost_unknown and row.cost_micros > 0

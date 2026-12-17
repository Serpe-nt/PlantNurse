"""G. Cost accounting: the ledger equals the scripted usage; quiet plants cost nothing; one spend notice."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select

from plantnurse.bot.chat.callbacks import AskCb
from plantnurse.db.models.core import OutboxRow
from plantnurse.domain.ai import GuardCheckOutput, LedgerQueries, MonthRef
from plantnurse.domain.enums import CheckKind, DecisionAction, ReadingLevel
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import ReadingInput, SettingsUpdate
from tests.e2e.harness import Harness
from tests.e2e.system.helpers_1 import report_traffic, requests_of
from tests.fakes.claude_client import Usage, ok
from tests.fakes.factories_edges import (
    decision_output,
    identify_output,
    species_output,
    summarise_output,
)

USAGE = {  # scripted per route: every call of a route reports exactly this
    "daily_decision": Usage(input_tokens=1000, output_tokens=300),
    "identify": Usage(input_tokens=3000, output_tokens=400),
    "chat": Usage(
        input_tokens=800, output_tokens=600, cache_write_1h_tokens=2500, cache_read_tokens=4000
    ),
    "guard_check": Usage(input_tokens=500, output_tokens=40),
    "summarise": Usage(
        input_tokens=900, output_tokens=120
    ),  # the chat session ends while time passes
    "species_profile": Usage(
        input_tokens=100, output_tokens=100
    ),  # one per species, then stored; small: the spend stays under the threshold until step 4
}
MONTH = MonthRef(year=2026, month=12, time_zone="Europe/Berlin")
THRESHOLD = Decimal("0.04")


def spend_events(rows: list[OutboxRow]) -> list[OutboxRow]:
    return [r for r in rows if r.event_type == "spend_threshold_crossed"]


async def test_the_ledger_equals_the_scripted_usage(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    async with e2e_factory(
        load=False
    ) as h:  # scripted before the plants exist: their first evaluations
        alex, anna = h.alex, h.anna
        ledger = h.container.get(LedgerQueries)
        h.ai.script(
            "daily_decision",
            ok(
                decision_output(action=DecisionAction.check_first, review_in_days=5),
                USAGE["daily_decision"],
            ),
            repeat=True,
        )
        h.ai.script(
            "identify",
            ok(identify_output(0.8, 0.1, names=["Fern", "Fig"]), USAGE["identify"]),
            repeat=True,
        )
        h.ai.script("chat", ok("Noted.", USAGE["chat"]), repeat=True)
        h.ai.script("summarise", ok(summarise_output(), USAGE["summarise"]), repeat=True)
        h.ai.script("species_profile", ok(species_output(), USAGE["species_profile"]), repeat=True)
        h.ai.script(
            "guard_check",
            ok(
                GuardCheckOutput(contradicts_water_hold=False, contradicts_feed_hold=False),
                USAGE["guard_check"],
            ),
            repeat=True,
        )

        await h.load_household(only=["monstera", "fern"])
        await h.services.household.update_settings(
            await h.admin_actor(), SettingsUpdate(spend_soft_threshold_usd=THRESHOLD)
        )

        # 1. One decision per plant when they are added; the pipelines (light, heating season) settle on
        # the first day and change their input once. A day with nothing new after that makes no call.
        assert h.ai.calls("daily_decision") == 2
        await h.advance_to(h.local(1, 7, 0))  # the second morning
        settled = h.ai.calls("daily_decision")
        await h.advance_to(h.local(1, 7, 0))  # the third morning
        assert h.ai.calls("daily_decision") == settled, "no new input, a review date ahead: no call"

        # 2. New input for the fern only: exactly one more call, about the fern.
        fern = PlantId(h.ids["fern"])
        await h.services.care.record_reading(
            await h.actor_of(anna),
            fern,
            ReadingInput(check_kind=CheckKind.top_2cm, level=ReadingLevel.still_moist),
        )
        await h.advance_by(timedelta(minutes=45))  # past the re-evaluation window
        decisions = requests_of(h, "daily_decision")
        assert len(decisions) == settled + 1  # one call, and it is about the fern
        assert "Fern" in str(decisions[-1].body["messages"]) and "Monstera" not in str(
            decisions[-1].body["messages"]
        )

        # Each species is generated once and stored: the hourly ai.retry_profiles sweep then finds nothing
        # missing, so it makes no call (it would make one probe per hour only while the API is down).
        assert h.ai.calls("species_profile") == 2, "one profile per species, no hourly re-asking"

        # 3. Spend still under the threshold: no event and no notice yet.
        rows = await h.query(select(OutboxRow))
        assert spend_events(rows) == []
        # 4. A photo (identify) and chat turns (chat) cross it, once.
        await alex.send_photo()
        await alex.tap(alex.screen(), "Cancel")
        await alex.tap_data(alex.screen(), AskCb(plant_id=fern).pack())
        for text in ("first question", "second question", "third question"):
            await alex.send_text(text)
        await h.advance_by(timedelta(hours=2))  # the hourly spend check too
        await h.settle()

        # 5. Ledger totals per route and model equal the scripted usage.
        calls = Counter(r.route for r in h.claude.requests)
        assert set(calls) == set(USAGE), calls
        spend = await ledger.spend_by_route_model(MONTH)
        by_route = {(s.route.value, s.served_model): s.totals for s in spend}
        assert set(by_route) == {(route, "claude-sonnet-5-5") for route in USAGE}
        for route, usage in USAGE.items():
            totals = by_route[(route, "claude-sonnet-5-5")]
            n = calls[route]
            assert totals.calls == n
            assert totals.input_tokens == n * usage.input_tokens
            assert totals.output_tokens == n * usage.output_tokens
            assert totals.cache_write_5m_tokens == n * usage.cache_write_5m_tokens
            assert totals.cache_write_1h_tokens == n * usage.cache_write_1h_tokens
            assert totals.cache_read_tokens == n * usage.cache_read_tokens
            assert totals.cost_unknown_calls == 0
        client_totals = h.claude.usage_totals()["claude-sonnet-5-5"]
        assert (
            client_totals.calls == len(h.claude.requests) == sum(t.calls for t in by_route.values())
        )
        assert client_totals.input_tokens == sum(t.input_tokens for t in by_route.values())
        assert client_totals.output_tokens == sum(t.output_tokens for t in by_route.values())
        assert client_totals.cache_read_tokens == sum(
            t.cache_read_tokens for t in by_route.values()
        )
        cost = sum(t.cost_micros for t in by_route.values())
        month = await ledger.month_to_date_spend("Europe/Berlin")
        assert month.cost_micros == cost > int(THRESHOLD * 1_000_000)

        # 6. One event, one admin notice.
        rows = await h.query(select(OutboxRow))
        assert len(spend_events(rows)) == 1
        notices = [m for m in alex.received() if "Spend notice" in m.text]
        assert len(notices) == 1 and "$0.04 threshold" in notices[0].text
        assert not [m for m in anna.received() if "Spend notice" in m.text]
        h.assert_private_only()
        report_traffic(h)

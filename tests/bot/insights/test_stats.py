"""Stats (admin): figures straight from the ledger, the nudge store and the art library."""

from __future__ import annotations

from datetime import timedelta

from plantnurse.bot.insights.stats import Period, StatsParams
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.enums import (
    NudgeKind,
    Route,
    RouterStage,
    TaskKind,
)
from plantnurse.domain.nudges import NewNudge
from tests.bot.insights.conftest import ADMIN, HELPER, Harness, labels, open_screen, press, say
from tests.bot.insights.scenes import record_call
from tests.bot.nudges.conftest import Runner

PELARGONIUM = 12


async def fixture_ledger(h: Harness) -> None:
    for _ in range(25):  # 25 chat calls, each: 700 input + 300 cache reads of 1,000 prompt tokens
        await record_call(h, Route.chat, input_tokens=700, cache_read=300, plant_id=PELARGONIUM)
    for _ in range(4):
        await record_call(h, Route.daily_decision, input_tokens=1000, cache_read=0, plant_id=1)
    now = h.clock.now()
    for stage in (RouterStage.reply_mapped, RouterStage.reply_mapped, RouterStage.model):
        await h.ai.arrange.record_router_stage(stage, now)
    await record_call(h, Route.chat, at=now - timedelta(days=15), input_tokens=500, cache_read=0)


async def test_the_figures_equal_the_ledger_exactly(ih: Harness) -> None:
    await fixture_ledger(ih)
    await open_screen(ih, ADMIN, "is", StatsParams())
    text = ih.screen(ADMIN).text
    month = ih.clock.now().strftime("%B %Y")
    assert month in text
    assert "29 calls" in text  # this month only: the old call is last month's
    assert (
        "Tokens: 21500 in, 2900 out, 7500 read from cache" in text
    )  # 25 x 700 + 4 x 1000, and so on
    assert "chat: 30.0% of 25 calls" in text  # the cache-read share of input
    assert "daily decision: 0.0% of 4 calls" in text
    assert "reply mapped: 2" in text and "model: 1" in text and "lexical: 0" in text
    expected_cost = await ih.ai.ledger.spend_by_route_model(await month_ref(ih))
    chat_cost = next(s.totals.cost_micros for s in expected_cost if s.route is Route.chat)
    assert f"${chat_cost / 1_000_000:.2f}" in text
    assert "Pelargonium: " in text  # cost per plant by name


async def month_ref(h: Harness):  # type: ignore[no-untyped-def]
    from plantnurse.bot.insights.stats import month_ref as ref

    today = h.clock.now().astimezone(__import__("zoneinfo").ZoneInfo("Europe/Berlin")).date()
    return ref(today, Period.this, "Europe/Berlin")


async def test_a_route_flagged_by_the_ledger_shows_a_plain_warning_line(ih: Harness) -> None:
    await fixture_ledger(ih)
    await open_screen(ih, ADMIN, "is", StatsParams())
    text = ih.screen(ADMIN).text
    assert (
        "⚠️ chat: only 30.0% of input was read from cache over 25 calls; expected at least 60.0%."
        in text
    )
    assert "daily decision: only" not in text  # 4 calls: below the ledger's flag


async def test_last_month_has_its_own_page(ih: Harness) -> None:
    await fixture_ledger(ih)
    await open_screen(ih, ADMIN, "is", StatsParams())
    await ih.tap_and_pump(ADMIN, "Last month")
    text = ih.screen(ADMIN).text
    assert "1 call" in text and "1 calls" not in text and "Care days per week" not in text


async def test_the_care_day_chart_counts_match_the_nudge_store(ih: Harness) -> None:
    run = Runner(ih)
    item = await run.item("fern", TaskKind.water)
    content = await run.care_content([item])
    store = ih.world.nudges
    today = ih.world.services.store.today()
    monday = today - timedelta(days=today.weekday())
    for n, offset in enumerate((0, 1, 2, -7, -14, -15)):
        day = monday + timedelta(days=offset) if offset >= 0 else today + timedelta(days=offset)
        nudge = await store.create(
            NewNudge(
                kind=NudgeKind.care_message,
                local_date=day,
                idempotency_key=f"stats:{n}",
                plant_id=None,
                content=content.model_copy(update={"local_date": day}),
                release_at=ih.clock.now(),
                recipients=(),
            )
        )
        await store.release(nudge.id)
    weeks = await store.care_days_per_week(today, 8)
    await open_screen(ih, ADMIN, "is", StatsParams())
    lines = [line for line in ih.screen(ADMIN).text.split("\n") if line.endswith(tuple("01234567"))]
    shown = [int(line.rsplit(" ", 1)[1]) for line in lines if "█" in line or line.endswith(" 0")]
    assert shown[-8:] == [w.care_days for w in weeks]
    assert sum(w.care_days for w in weeks) == 6


async def test_pictures_generated_are_shown_against_the_cap(ih: Harness) -> None:
    await open_screen(ih, ADMIN, "is", StatsParams())
    assert "Pictures generated: 0 of 500 allowed" in ih.screen(ADMIN).text


async def test_a_helper_cannot_reach_stats_not_even_by_a_crafted_callback(ih: Harness) -> None:
    await say(ih, HELPER, "/home")
    assert not any("Stats" in x for x in labels(ih, HELPER))
    await press(ih, HELPER, pack_screen("is", StatsParams()))
    text = ih.screen(HELPER).text
    assert "Only the household admin" in text and "Stats" not in text.split("\n")[1:2]
    assert "Cost" not in text

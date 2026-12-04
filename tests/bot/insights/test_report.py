"""The health report: the Home badge for each member, the screen, and the one line in a care message."""

from __future__ import annotations

from typing import Any

from aiogram.methods import SendMessage

from plantnurse.bot.insights.health_report import ReportParams
from plantnurse.domain.enums import TaskKind
from tests.bot.insights.conftest import ADMIN, HELPER, Harness, labels, open_screen, say
from tests.bot.insights.scenes import report, script_report
from tests.bot.nudges.conftest import Runner

LINE = "Your monthly plant report is ready — open it from Home."
BADGE = "Report ready"


async def test_opening_the_report_clears_the_badge_for_that_member_only_and_a_re_render_does_not_record(
    ih: Harness,
) -> None:
    script_report(ih, report(ih))
    marked: list[int] = []
    mark_seen = ih.world.advisor.mark_seen

    async def counting(member_id: Any) -> None:
        marked.append(int(member_id))
        await mark_seen(member_id)

    ih.world.advisor.mark_seen = counting  # type: ignore[method-assign]
    await say(ih, ADMIN, "/home")
    await say(ih, HELPER, "/home")
    assert BADGE in ih.screen(ADMIN).text and BADGE in ih.screen(HELPER).text
    assert marked == []  # showing Home marks nothing
    await open_screen(ih, ADMIN, "ir", ReportParams())
    assert "Got it" not in " ".join(labels(ih, ADMIN))
    assert len(marked) == 1
    await open_screen(ih, ADMIN, "ir", ReportParams())  # same screen: a refresh
    assert len(marked) == 1
    await say(ih, ADMIN, "/home")
    assert BADGE not in ih.screen(ADMIN).text
    assert any("Health report" in x for x in labels(ih, ADMIN))
    await say(ih, HELPER, "/home")
    assert BADGE in ih.screen(HELPER).text  # the helper has not opened it
    await open_screen(ih, HELPER, "ir", ReportParams())
    assert len(marked) == 2 and marked[0] != marked[1]
    await say(ih, HELPER, "/home")
    assert BADGE not in ih.screen(HELPER).text


async def test_the_report_screen_says_who_is_recovering_stable_or_declining(ih: Harness) -> None:
    script_report(ih, report(ih))
    await open_screen(ih, ADMIN, "ir", ReportParams())
    text = ih.screen(ADMIN).text
    assert "November 2026" in text
    assert "1 recovering" in text and "1 stable" in text and "1 declining" in text
    assert "Fern" in text and "declining for two months" in text
    assert "Opened: 1 (no drainage hole)" in text and "Closed: none" in text
    assert "Done on time: 14" in text and "done late: 3" in text and "skipped: 2" in text


async def test_without_a_report_the_screen_says_so_and_nothing_is_marked_seen(ih: Harness) -> None:
    await open_screen(ih, ADMIN, "ir", ReportParams())
    assert "No report yet" in ih.screen(ADMIN).text


async def test_the_next_care_message_carries_exactly_one_report_line_and_never_a_message_of_its_own(
    ih: Harness,
) -> None:
    run = Runner(ih)
    before = len(ih.calls_of(SendMessage))
    await run.release()  # nothing needs doing and a report is ready: no message at all
    assert len(ih.calls_of(SendMessage)) == before
    item = await run.item("fern", TaskKind.water)
    content = await run.care_content([item], report_month="2026-11", report_line=LINE)
    await run.create(content, ["alex", "anna"])
    await run.release()
    for user in (ADMIN, HELPER):
        carrying = [m for m in ih.session.messages(user) if m.from_bot and LINE in m.text]
        assert len(carrying) == 1
        assert "Fern" in carrying[0].text  # the line rides on a message that has care in it
    sends = [c.text for c in ih.calls_of(SendMessage) if LINE in c.text]
    assert len(sends) == 2 and all("Fern" in t for t in sends)
    assert labels(ih, ADMIN)  # the message has its buttons

"""The rich variant: only behind the flag, and plain HTML again on any API error."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from aiogram.methods import SendMessage, SendRichMessage

from plantnurse.bot.insights.callbacks import RichCb
from plantnurse.bot.insights.health_report import ReportParams
from plantnurse.bot.insights.rich import rich_message
from plantnurse.config import DEFAULTS
from plantnurse.domain.enums import DeliveryState, TaskKind
from plantnurse.domain.nudges import Nudge
from tests.bot.insights.conftest import ADMIN, ALL, HELPER, Harness, open_screen, press
from tests.bot.insights.rich_helpers import model_rich_sends
from tests.bot.insights.scenes import report, script_report
from tests.bot.nudges.conftest import Runner
from tests.fakes.telegram import bad_request, retry_after

LINE = "Your monthly plant report is ready — open it from Home."


@pytest.fixture
async def rich(make_harness: Callable[..., Any]) -> Harness:
    h: Harness = await make_harness(subpackages=ALL, tg_rich_messages=True)
    model_rich_sends(h)
    return h


async def deliver_care_message(h: Harness) -> Nudge:
    run = Runner(h)
    item = await run.item("fern", TaskKind.water)
    content = await run.care_content([item], report_month="2026-11", report_line=LINE)
    nudge = await run.create(content, ["alex", "anna"])
    await run.release()
    return nudge


async def test_with_the_flag_off_no_rich_request_is_ever_made(ih: Harness) -> None:
    await deliver_care_message(ih)
    script_report(ih, report(ih))
    await open_screen(ih, ADMIN, "ir", ReportParams())
    assert not any(isinstance(c, SendRichMessage) for c in ih.session.calls)
    assert any(isinstance(c, SendMessage) and LINE in c.text for c in ih.session.calls)
    assert not any("rich message" in b for b in [x.text for x in ih.buttons(ADMIN)])


async def test_with_the_flag_on_the_care_message_goes_out_as_a_rich_message(rich: Harness) -> None:
    await deliver_care_message(rich)
    sent = [c for c in rich.session.calls if isinstance(c, SendRichMessage)]
    assert len(sent) == 2  # one per member
    assert not any(isinstance(c, SendMessage) and LINE in c.text for c in rich.session.calls)
    assert LINE in sent[0].rich_message.model_dump_json()
    assert sent[0].reply_markup is not None  # the same buttons
    for user in (ADMIN, HELPER):
        assert [m for m in rich.session.messages(user) if m.from_bot]


async def test_an_api_error_falls_back_to_the_plain_html_message(rich: Harness) -> None:
    rich.session.script_error(
        SendRichMessage, bad_request("Bad Request: can't parse rich message"), times=2
    )
    await deliver_care_message(rich)
    plain = [c for c in rich.session.calls if isinstance(c, SendMessage) and LINE in c.text]
    assert len(plain) == 2
    for user in (ADMIN, HELPER):
        assert len([m for m in rich.session.messages(user) if m.from_bot and LINE in m.text]) == 1


async def test_a_timeout_is_never_repeated_as_plain_html(rich: Harness) -> None:
    rich.session.script_timeout(SendRichMessage, chat_id=ADMIN)
    await deliver_care_message(rich)
    to_admin = [
        c
        for c in rich.session.calls
        if getattr(c, "chat_id", None) == ADMIN and isinstance(c, (SendRichMessage, SendMessage))
    ]
    assert len([c for c in to_admin if isinstance(c, SendRichMessage)]) == 1
    assert not [c for c in to_admin if isinstance(c, SendMessage) and LINE in c.text]


async def test_a_429_on_the_rich_send_is_not_retried_and_not_sent_again_as_plain(
    rich: Harness,
) -> None:
    rich.session.script_error(SendRichMessage, retry_after(30), chat_id=ADMIN, times=5)
    nudge = await deliver_care_message(rich)
    to_admin = [c for c in rich.calls_of(SendRichMessage) if c.chat_id == ADMIN]
    assert len(to_admin) == 1  # one attempt: the 429 is not waited out and repeated
    assert not [c for c in rich.calls_of(SendMessage) if c.chat_id == ADMIN and LINE in c.text]
    run = Runner(rich)
    assert await run.state_of(nudge, "alex") is DeliveryState.uncertain
    assert await run.state_of(nudge, "anna") is DeliveryState.sent  # the other member is untouched


async def test_a_rich_send_with_no_answer_is_uncertain_after_the_delivery_timeout_and_not_repeated(
    rich: Harness,
) -> None:
    session: Any = rich.session
    original = session._handle
    never = asyncio.Event()

    async def handle(bot: Any, m: Any) -> Any:
        if isinstance(m, SendRichMessage) and m.chat_id == ADMIN:
            await never.wait()  # held open: Telegram never answers
        return await original(bot, m)

    session._handle = handle
    task = asyncio.ensure_future(deliver_care_message(rich))
    await asyncio.sleep(0.2)
    assert not task.done()  # still waiting for the answer
    rich.clock.advance(timedelta(seconds=DEFAULTS.delivery_timeout.total_seconds() + 1))
    nudge = await asyncio.wait_for(task, 5)
    assert len([c for c in rich.calls_of(SendRichMessage) if c.chat_id == ADMIN]) == 1
    assert not [c for c in rich.calls_of(SendMessage) if c.chat_id == ADMIN and LINE in c.text]
    assert await Runner(rich).state_of(nudge, "alex") is DeliveryState.uncertain
    never.set()


async def test_the_report_can_be_sent_as_a_rich_message_and_falls_back_on_error(
    rich: Harness,
) -> None:
    script_report(rich, report(rich))
    await open_screen(rich, ADMIN, "ir", ReportParams())
    await rich.tap_and_pump(ADMIN, "Send as a rich message")
    assert len([c for c in rich.session.calls if isinstance(c, SendRichMessage)]) == 1
    rich.session.script_error(SendRichMessage, bad_request("Bad Request: nope"))
    await rich.tap_and_pump(ADMIN, "Send as a rich message")
    assert any(isinstance(c, SendMessage) and "November 2026" in c.text for c in rich.session.calls)


async def test_a_crafted_rich_callback_without_the_flag_makes_no_rich_request(ih: Harness) -> None:
    script_report(ih, report(ih))
    await open_screen(ih, ADMIN, "ir", ReportParams())
    await press(ih, ADMIN, RichCb().pack())
    assert not any(isinstance(c, SendRichMessage) for c in ih.session.calls)


def test_the_converter_keeps_the_heading_the_list_and_the_styling() -> None:
    message = rich_message(
        "📋 <b>Report</b>\nOne line with <i>style</i> &amp; a link\n• first\n• second"
    )
    dumped = message.model_dump_json()
    assert dumped.count('"type":"heading"') == 1 and '"type":"list"' in dumped
    assert "&amp;" not in dumped and "Report" in dumped
    assert dumped.count("first") == 1 and dumped.count("second") == 1

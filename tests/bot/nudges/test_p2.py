"""P2: only page 1 of a care message makes a sound; later pages go out silently (nudges.md sink rule 3)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import SendMessage, SendRichMessage

from plantnurse.domain.nudges import EveningReminderContent
from tests.bot.nudges.conftest import ADMIN, HELPER, Harness, Runner
from tests.bot.nudges.test_delivery import alert
from tests.bot.nudges.test_paging import long_items
from tests.fakes.telegram import bad_request

SENDS = (SendMessage, SendRichMessage)


def sends_to(h: Harness, uid: int) -> list[Any]:
    """The send requests that went to this chat, in order."""
    return [c for c in h.session.calls if isinstance(c, SENDS) and c.chat_id == uid]


def silent(call: Any) -> bool:
    return bool(call.disable_notification)


@pytest.fixture
async def rich_runner(make_harness: Callable[..., Any]) -> Runner:
    h: Harness = await make_harness(subpackages=["plants", "nudges"], tg_rich_messages=True)
    return Runner(h)


async def many_pages(runner: Runner) -> None:
    items = await long_items(runner)
    await runner.create(await runner.care_content(items), ["anna"])


async def test_pages_after_the_first_are_silent_and_the_first_is_not(runner: Runner) -> None:
    await many_pages(runner)
    await runner.release()
    calls = sends_to(runner.h, HELPER)
    assert len(calls) > 2
    assert not silent(calls[0])
    assert all(silent(c) for c in calls[1:])


async def test_rich_pages_after_the_first_are_silent_too(rich_runner: Runner) -> None:
    await many_pages(rich_runner)
    await rich_runner.release()
    calls = sends_to(rich_runner.h, HELPER)
    assert len(calls) > 2 and all(isinstance(c, SendRichMessage) for c in calls)
    assert not silent(calls[0])
    assert all(silent(c) for c in calls[1:])


async def test_a_rich_page_the_api_refuses_falls_back_to_a_plain_page_that_is_still_silent(
    rich_runner: Runner,
) -> None:
    await many_pages(rich_runner)
    session = rich_runner.h.session
    real = session.make_request
    refused = {"n": 0}

    async def refuse_page_two(bot: Any, method: Any, timeout: Any = None) -> Any:
        if isinstance(method, SendRichMessage) and method.chat_id == HELPER:
            refused["n"] += 1
            if refused["n"] == 2:
                session.calls.append(method)
                raise bad_request("Bad Request: rich")
        return await real(bot, method, timeout)

    session.make_request = refuse_page_two  # type: ignore[method-assign]
    await rich_runner.release()
    plain = [c for c in sends_to(rich_runner.h, HELPER) if isinstance(c, SendMessage)]
    assert len(plain) == 1 and silent(plain[0])


async def retry_after_failure(runner: Runner, fail_at: int) -> list[Any]:
    """Send a many-page message whose send number fail_at never arrives, then retry; return the sends."""
    await many_pages(runner)
    session = runner.h.session
    real = session.make_request
    count = {"n": 0}

    async def flaky(bot: Any, method: Any, timeout: Any = None) -> Any:
        if isinstance(method, SENDS) and method.chat_id == HELPER:
            count["n"] += 1
            if count["n"] == fail_at:
                session.calls.append(method)
                raise TelegramNetworkError(method=method, message="Request timeout error")
        return await real(bot, method, timeout)

    session.make_request = flaky  # type: ignore[method-assign]
    await runner.release()
    runner.h.clock.advance(timedelta(minutes=5))
    await runner.release()
    return sends_to(runner.h, HELPER)


async def test_a_retry_sends_its_new_pages_silently_after_page_one(runner: Runner) -> None:
    calls = await retry_after_failure(runner, fail_at=2)  # page 1 arrived, page 2 did not
    assert not silent(calls[0])
    assert all(silent(c) for c in calls[1:])  # the lost attempt and every page of the retry


async def test_a_retry_that_has_to_send_page_one_again_makes_a_sound_once(runner: Runner) -> None:
    calls = await retry_after_failure(runner, fail_at=1)  # nothing arrived
    loud = [c for c in calls if not silent(c)]
    assert len(loud) == 2  # the lost first attempt and the page 1 of the retry
    assert all(silent(c) for c in calls[2:])


async def test_an_urgent_alert_and_a_screen_send_still_notify(runner: Runner) -> None:
    await alert(runner, ["anna"])
    await runner.release()
    runner.h.session.text(ADMIN, "/start")
    await runner.h.pump()
    for uid in (HELPER, ADMIN):
        calls = sends_to(runner.h, uid)
        assert calls and not any(silent(c) for c in calls)


async def test_a_multi_page_evening_reminder_is_silent_after_page_one(runner: Runner) -> None:
    items = await long_items(runner)
    now = runner.h.clock.now()
    await runner.create(
        EveningReminderContent(local_date=now.date(), rooms=runner.rooms(items)), ["anna"]
    )
    await runner.release()
    calls = sends_to(runner.h, HELPER)
    assert len(calls) > 2
    assert not silent(calls[0])
    assert all(silent(c) for c in calls[1:])

"""QA round 7: forged ids spelled the way int() reads them, and a stranger's error log."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any

import pytest
from aiogram.types import CallbackQuery, Update, User

from plantnurse.bot.middlewares.errors import ErrorBoundary
from plantnurse.bot.middlewares.stale import forged
from plantnurse.domain.actor import STRANGER, member_actor
from plantnurse.domain.enums import Role
from plantnurse.domain.ids import MAX_ID, MemberId

HUGE = "9007199254740993"  # MAX_ID + 1


@pytest.mark.parametrize(
    "data",
    [
        f"pwt:+1:+{HUGE}:0",
        "pwt:+1:+99999999999999999999:0",
        "pwt:1:9_007_199_254_740_993:0",
        f"pwt:1: {HUGE}:0",
        f"pwt:1:-{HUGE}:0",
        f"pwt:1:{HUGE}:0",
    ],
)
def test_every_spelling_of_a_huge_id_is_stale(data: str) -> None:
    assert forged(data)


@pytest.mark.parametrize(
    "data", ["pwt:1:2:0", f"pab:{MAX_ID}", "pab:+5", "x:1_0", "pab:²", "pab:abc", "pab:"]
)
def test_ids_in_range_and_words_are_not_forged(data: str) -> None:
    assert not forged(data)


async def boom(event: Any, data: dict[str, Any]) -> None:
    raise ValueError("boom")


def failing_callback() -> Update:
    return Update(
        update_id=77,
        callback_query=CallbackQuery(
            id="cb1",
            from_user=User(id=4242, is_bot=False, first_name="Eve"),
            chat_instance="ci",
            data="ZQPREFIX7:12",
            message=None,
            inline_message_id="x",
        ),
    )


async def failed_record(actor: Any, caplog: pytest.LogCaptureFixture) -> logging.LogRecord:
    rt = SimpleNamespace(inflight=0, take_turn=lambda uid: None)
    caplog.set_level(logging.ERROR)
    await ErrorBoundary(rt)(boom, failing_callback(), {"actor": actor, "answered": True})  # type: ignore[arg-type]
    (record,) = [r for r in caplog.records if r.getMessage() == "update failed"]
    return record


async def test_a_strangers_failed_callback_logs_no_prefix(caplog: pytest.LogCaptureFixture) -> None:
    record = await failed_record(STRANGER, caplog)
    assert "callback_prefix" not in record.__dict__
    assert record.__dict__["update_type"] == "callback_query"


async def test_a_members_failed_callback_still_logs_the_prefix(
    caplog: pytest.LogCaptureFixture,
) -> None:
    record = await failed_record(member_actor(MemberId(1), Role.helper), caplog)
    assert record.__dict__["callback_prefix"] == "ZQPREFIX7"

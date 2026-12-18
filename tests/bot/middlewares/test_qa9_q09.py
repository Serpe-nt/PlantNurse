"""QA round 9 (TG-2): a tap on a button whose item is gone is an expected outcome, not an error."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any

import pytest
from aiogram.types import CallbackQuery, Update, User

from plantnurse.bot.middlewares.errors import ErrorBoundary
from plantnurse.domain.actor import member_actor
from plantnurse.domain.enums import Role
from plantnurse.domain.errors import NotFound
from plantnurse.domain.ids import MemberId


def callback() -> Update:
    return Update(
        update_id=91,
        callback_query=CallbackQuery(
            id="cb9",
            from_user=User(id=4242, is_bot=False, first_name="Eve"),
            chat_instance="ci",
            data="piq:12",
            message=None,
            inline_message_id="x",
        ),
    )


async def run(exc: Exception, caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    async def raising(event: Any, data: dict[str, Any]) -> None:
        raise exc

    async def bot(method: Any) -> None:  # the callback answer
        return None

    rt = SimpleNamespace(inflight=0, take_turn=lambda uid: None, container=SimpleNamespace(bot=bot))
    caplog.set_level(logging.DEBUG)
    actor = member_actor(MemberId(1), Role.helper)
    await ErrorBoundary(rt)(raising, callback(), {"actor": actor, "answered": True})  # type: ignore[arg-type]
    return [r for r in caplog.records if r.name == "plantnurse.bot.middlewares.errors"]


async def test_a_gone_item_is_logged_below_error_with_its_prefix(
    caplog: pytest.LogCaptureFixture,
) -> None:
    records = await run(NotFound("plant", 12), caplog)
    assert [r for r in records if r.levelno >= logging.ERROR] == []
    (record,) = [r for r in records if r.getMessage() == "update failed"]
    assert record.levelno == logging.WARNING
    assert record.__dict__["error_type"] == "NotFound"
    assert record.__dict__["callback_prefix"] == "piq"


async def test_a_real_failure_is_still_an_error(caplog: pytest.LogCaptureFixture) -> None:
    records = await run(ValueError("boom"), caplog)
    (record,) = [r for r in records if r.getMessage() == "update failed"]
    assert record.levelno == logging.ERROR

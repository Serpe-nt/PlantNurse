"""The answer middleware: the handler's exception wins, and a cancel leaves no answer task behind."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from aiogram.types import CallbackQuery, Update, User

from plantnurse.bot.middlewares.answer import AnswerCallback


def update() -> Update:
    user = User(id=1, is_bot=False, first_name="x")
    return Update(
        update_id=1, callback_query=CallbackQuery(id="q1", from_user=user, chat_instance="c")
    )


def middleware(bot: Any) -> AnswerCallback:
    rt = SimpleNamespace(container=SimpleNamespace(bot=bot))
    return AnswerCallback(rt)  # type: ignore[arg-type]


def answer_tasks() -> list[asyncio.Task[Any]]:
    return [
        t
        for t in asyncio.all_tasks()
        if getattr(t.get_coro(), "__qualname__", "") == "AnswerCallback._answer" and not t.done()
    ]


async def test_the_handlers_exception_wins_over_the_answers() -> None:
    async def bot(_method: Any) -> None:
        await asyncio.sleep(0)
        raise RuntimeError("answer failed")

    async def handler(_event: Any, _data: dict[str, Any]) -> None:
        await asyncio.sleep(0.05)  # the answer has failed by now
        raise ValueError("handler failed")

    with pytest.raises(ValueError, match="handler failed"):
        await asyncio.wait_for(middleware(bot)(handler, update(), {}), 5)


async def test_a_failing_answer_does_not_fail_a_handler_that_worked() -> None:
    async def bot(_method: Any) -> None:
        raise RuntimeError("answer failed")

    async def handler(_event: Any, data: dict[str, Any]) -> str:
        assert data["answered"] is True
        return "done"

    assert await asyncio.wait_for(middleware(bot)(handler, update(), {}), 5) == "done"


async def test_a_cancel_before_the_handler_starts_leaves_no_answer_task() -> None:
    gate = asyncio.Event()

    async def bot(_method: Any) -> None:
        await gate.wait()  # an answer that never returns

    async def handler(_event: Any, _data: dict[str, Any]) -> None:
        raise AssertionError("the handler must not start")

    task = asyncio.ensure_future(middleware(bot)(handler, update(), {}))
    await asyncio.sleep(0)  # the middleware is now inside its sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 5)
    await asyncio.sleep(0.05)
    assert answer_tasks() == []


async def test_a_cancel_while_the_handler_runs_cancels_the_answer_too() -> None:
    gate = asyncio.Event()

    async def bot(_method: Any) -> None:
        await gate.wait()

    async def handler(_event: Any, _data: dict[str, Any]) -> None:
        await asyncio.sleep(10)

    task = asyncio.ensure_future(middleware(bot)(handler, update(), {}))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 5)
    assert answer_tasks() == []

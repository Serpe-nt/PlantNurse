"""F. Stranger: a non-member causes no AI call, no database change and one polite refusal."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from plantnurse.bot.ui.constants import STRANGER_REFUSAL
from tests.e2e.harness import Harness
from tests.e2e.system.helpers_1 import STRANGER_ID, report_traffic, stranger, table_counts


async def test_a_stranger_changes_nothing_and_is_refused_once(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    async with e2e_factory(household=["monstera", "fern"]) as h:
        eve = stranger(h)
        await h.settle()
        before = await table_counts(h)
        calls_before = len(h.claude.requests)
        marker = len(h.session.calls)

        await eve.send_text("hello, is this the plant bot?")
        await eve.send_photo("my monstera")
        await eve.send_album(3)
        await eve.send_text("/start")
        mine = h.session.messages(STRANGER_ID)
        await eve.tap_data(mine[0], "cgo:home")  # a callback on her own message
        await eve.send_text("/today")

        replies = [m for m in eve.received()]
        assert [m.text for m in replies] == [STRANGER_REFUSAL] and not replies[0].rows
        assert len(h.claude.requests) == calls_before  # zero AI calls, of any route
        assert await table_counts(h) == before  # zero database changes, table by table
        sends = [c for c in h.session.calls[marker:] if getattr(c, "chat_id", None) == STRANGER_ID]
        assert len(sends) == 1  # one refusal, no chat action or other call to her
        assert not any(c for c in h.session.calls if type(c).__name__ == "GetFile")  # no download
        h.assert_private_only()
        report_traffic(h)

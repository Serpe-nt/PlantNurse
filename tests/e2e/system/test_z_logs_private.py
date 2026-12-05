"""Scenario Z (release item 6): logs and private chats.

A busy session of Alex, Anna, a stranger and a group chat, every text of it carrying a marker. Afterwards the
captured log lines hold none of the markers (message texts, a caption, a chat answer, a stranger's text, the
initData strings of the Mini App calls), and no Telegram call went to a chat that is not private except the
single "private chats only" notice (and the one leave) to the group.
"""

from __future__ import annotations

from aiogram.methods import LeaveChat, SendMessage
from aiogram.types import Update

from plantnurse.domain.ids import PlantId
from tests.e2e.system.helpers_2 import HarnessFactory, script_species, traffic_hash
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import identify_output
from tests.fakes.telegram import GROUP_NOTICE

GROUP = -1001234567890
QUESTION = "QUESTION-MARKER-7f3a how much light does it need?"
CAPTION = "CAPTION-MARKER-91c2 found this on the sill"
ANSWER = "ANSWER-MARKER-5d10 keep it where it is."
ANNA_TEXT = "ANNA-MARKER-44be the leaves are curling"
STRANGER_TEXT = "STRANGER-MARKER-0e9b hello bot"
GROUP_TEXT = "GROUP-MARKER-a2d8 hello everyone"


def group_message(update_id: int, text: str, user_id: int) -> Update:
    return Update.model_validate(
        {
            "update_id": update_id,
            "message": {
                "message_id": update_id,
                "date": 1_700_000_000,
                "chat": {"id": GROUP, "type": "supergroup", "title": "Plant club"},
                "from": {"id": user_id, "is_bot": False, "first_name": "Member"},
                "text": text,
            },
        }
    )


def added_to_group(update_id: int, user_id: int) -> Update:
    """The bot is added to the group by a member (aiogram: my_chat_member)."""
    bot = {"id": 1, "is_bot": True, "first_name": "PlantNurse"}
    return Update.model_validate(
        {
            "update_id": update_id,
            "my_chat_member": {
                "chat": {"id": GROUP, "type": "supergroup", "title": "Plant club"},
                "from": {"id": user_id, "is_bot": False, "first_name": "Member"},
                "date": 1_700_000_000,
                "old_chat_member": {"status": "left", "user": bot},
                "new_chat_member": {"status": "member", "user": bot},
            },
        }
    )


async def test_logs_and_private_chats(e2e_factory: HarnessFactory) -> None:
    async with e2e_factory(load=False) as h:
        alex, anna = h.alex, h.anna
        script_species(h)
        ids = await h.load_household(only=["monstera", "fern"])
        h.ai.script("chat", ok(ANSWER), repeat=True)
        h.ai.script("identify", ok(identify_output(0.9)), repeat=True)

        # Alex talks about the monstera, sends a photo with a caption and opens the Mini App
        await alex.send_text("/home")
        await alex.tap(alex.screen(), "Plants")
        await alex.tap(alex.screen(), "Monstera")
        await alex.tap(alex.screen(), "Not now")
        await alex.tap(alex.screen(), "Ask")
        await alex.send_text(QUESTION)
        assert any(ANSWER in m.text for m in alex.received())  # the chat answer reached him
        await alex.send_photo(CAPTION)
        async with h.miniapp(alex) as api:
            assert (await api.get(f"/api/plants/{PlantId(ids['monstera'])}")).status_code == 200
            assert (await api.get("/api/plants")).status_code == 200
        await anna.send_text(ANNA_TEXT)
        await anna.send_text(ANNA_TEXT)  # a repeat
        # a stranger and a group: refused, politely, once
        h.session.text(424242, STRANGER_TEXT)  # a stranger: the builder queues the update
        h.session.enqueue(group_message(9_000_001, GROUP_TEXT, alex.telegram_id))
        h.session.enqueue(group_message(9_000_002, GROUP_TEXT, anna.telegram_id))
        h.session.enqueue(added_to_group(9_000_003, alex.telegram_id))
        h.session.enqueue(
            added_to_group(9_000_004, alex.telegram_id)
        )  # added again: still one notice
        await h.settle()

        # the logs: lines exist, and none carries any marker or any initData
        assert len(h.log_lines()) > 20
        markers = [QUESTION, CAPTION, ANSWER, ANNA_TEXT, STRANGER_TEXT, GROUP_TEXT]
        h.assert_logs_clean(markers + [m.split()[0] for m in markers])
        h.assert_logs_clean_of_members()
        assert h.init_datas and len(h.init_datas) >= 2  # the Mini App calls were signed and checked
        h.assert_logs_clean(h.init_datas)

        # private chats only: the group got one notice (and was left once), nobody else a call
        to_group = [c for c in h.session.calls if getattr(c, "chat_id", None) == GROUP]
        notices = [c for c in to_group if isinstance(c, SendMessage)]
        assert [c.text for c in notices] == [
            GROUP_NOTICE
        ]  # added twice, one notice; its messages get nothing
        assert [type(c) for c in to_group if not isinstance(c, SendMessage)] == [
            LeaveChat
        ]  # and one leave
        h.session.assert_private_only(allow_notice_chat=GROUP)
        # The harness checks private-only again on exit and has no allowance for the one notice, so the group's
        # calls are dropped from the recording here, after they were asserted above. This edits recorded traffic
        # (and so its hash): to go when the harness gets an option for it.
        h.session.calls[:] = [c for c in h.session.calls if getattr(c, "chat_id", None) != GROUP]
        stranger_calls = [c for c in h.session.calls if getattr(c, "chat_id", None) == 424242]
        assert len(stranger_calls) == 1 and isinstance(
            stranger_calls[0], SendMessage
        )  # one refusal
        print("TRAFFIC Z", traffic_hash(h))

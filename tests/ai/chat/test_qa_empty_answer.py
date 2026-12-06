"""QA A1 bug 3: an answer made only of unsupported tags is nothing to show or replay. The turn is unavailable
(Chat rule 10: the user message stays for audit with replay = False, no answer is stored) and the session
carries on."""

from __future__ import annotations

from typing import Any

from plantnurse.domain.ai import TurnUnavailable
from plantnurse.domain.enums import ChatRole
from tests.ai.chat.conftest import HELPER, Rig, is_prefix
from tests.fakes.claude_client import ok


def blocks(body: dict[str, Any]) -> list[dict[str, Any]]:
    return [b for m in body["messages"] if isinstance(m["content"], list) for b in m["content"]]


async def test_an_answer_of_only_unsupported_tags_is_unavailable_and_the_next_turn_works(
    rig: Rig,
) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("Fine."))
    rig.fake.script("chat", ok("<br><div></div> <p> </p>"))
    rig.fake.script("chat", ok("Fine again."))
    await rig.final(HELPER, plant, "first")
    before = len(await rig.messages())
    events = await rig.say(HELPER, plant, "the empty one")
    assert isinstance(events[-1], TurnUnavailable) and events[-1].reason == "unavailable"
    (row,) = (await rig.messages())[before:]  # the user message only, kept for audit
    assert (row.role, row.text, row.replay, row.refused) == (
        ChatRole.user,
        "the empty one",
        False,
        False,
    )
    final = await rig.final(HELPER, plant, "third")
    assert final.text == "Fine again."
    r1, _r2, r3 = rig.requests("chat")
    assert "the empty one" not in str(r3)
    assert all(
        b.get("text", "x").strip() for b in blocks(r3) if b["type"] == "text"
    )  # no empty block
    assert is_prefix(r1, r3)


async def test_an_empty_first_turn_leaves_the_session_to_start_again(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("<br>"))
    rig.fake.script("chat", ok("Hello."))
    events = await rig.say(HELPER, plant, "first try")
    assert isinstance(events[-1], TurnUnavailable)
    assert (await rig.final(HELPER, plant, "second try")).text == "Hello."


async def test_a_list_and_breaks_arrive_with_their_line_breaks(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("Water:<br>one<br>two<ul><li>Light</li><li>Soil</li></ul>"))
    final = await rig.final(HELPER, plant, "tips")
    assert final.text == "Water:\none\ntwo\n• Light\n• Soil"

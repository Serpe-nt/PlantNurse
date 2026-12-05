"""R7: a volatile value that reaches the dossier ends a chat turn as TurnUnavailable, never as an exception:
no request, no ai_calls row, no session left behind."""

from __future__ import annotations

import pytest

from plantnurse.domain.ai import TurnUnavailable
from tests.ai.chat.conftest import HELPER, Rig
from tests.ai.conftest import call_rows
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import summarise_output


@pytest.fixture
def dated_dossier(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("plantnurse.ai.dossier.fit", lambda inputs: "Watered on 2026-12-03.")


@pytest.mark.usefixtures("dated_dossier")
async def test_a_dated_dossier_makes_the_turn_unavailable_and_leaves_no_session(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    events = await rig.say(HELPER, plant, "How is it?")
    assert [type(e) for e in events] == [TurnUnavailable]
    assert events[0].reason == "unavailable"  # type: ignore[union-attr]
    assert rig.fake.requests == [] and await call_rows(rig.db) == []
    assert await rig.messages() == []
    conv = await rig.conversations.get_or_create(HELPER.member_id, plant)  # type: ignore[arg-type]
    assert conv.live is None  # the next message starts a fresh session


async def test_the_next_turn_starts_fresh_once_the_dossier_is_sound(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    plant = await rig.plant("Fern")
    with monkeypatch.context() as m:
        m.setattr("plantnurse.ai.dossier.fit", lambda inputs: "Watered on 2026-12-03.")
        assert isinstance((await rig.say(HELPER, plant))[-1], TurnUnavailable)
    rig.fake.script("chat", ok("Hello."))
    assert (await rig.final(HELPER, plant)).text == "Hello."


async def test_a_dated_dossier_on_a_later_turn_is_unavailable_and_ends_the_session(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("chat", ok("Hello."))
    await rig.final(HELPER, plant, "first")
    await rig.services.notes.add(rig.admin, plant, "a new note", source="card")  # inputs change
    monkeypatch.setattr("plantnurse.ai.dossier.fit", lambda inputs: "Watered on 2026-12-03.")
    rig.fake.script("summarise", ok(summarise_output(summary="They said hello.")))
    events = await rig.say(HELPER, plant, "second")
    assert [type(e) for e in events] == [TurnUnavailable]
    assert len(rig.requests("chat")) == 1  # no chat request for the second turn
    conv = await rig.conversations.get_or_create(HELPER.member_id, plant)  # type: ignore[arg-type]
    assert conv.live is None  # the session ended and was summarised
    assert [m.text for m in await rig.messages() if m.role.value == "user"] == ["first"]

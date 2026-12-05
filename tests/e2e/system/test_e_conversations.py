"""E. Conversations and routing (A1, A4): the six routing stages and the chat request invariants."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import timedelta

import pytest
from aiogram.methods import SendMessage
from sqlalchemy import select

from plantnurse.bot.chat.callbacks import AskCb, LeaveCb
from plantnurse.bot.chat.constants import OUTAGE_LINE
from plantnurse.db.models.ai import AiCallRow, ConversationRow
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.ai import GuardCheckOutput, LedgerQueries, MonthRef, RouterOutput
from plantnurse.domain.enums import CareKind, DecisionAction, RouterStage, TaskKind, TaskOrigin
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import CareInput, MessageMap, NewOccurrence
from tests.e2e.harness import ALEX_ID, Harness
from tests.e2e.system.helpers_1 import (
    active_plant_of,
    assert_chat_session,
    report_traffic,
    requests_of,
    state_value,
    with_changed_dossier,
)
from tests.fakes.claude_client import RecordedRequest, fallback, ok, refusal
from tests.fakes.factories_edges import decision_output, diagnosis_content, summarise_output
from tests.fakes.telegram import RecordedMessage

MONTH = MonthRef(year=2026, month=12, time_zone="Europe/Berlin")
KEEP = GuardCheckOutput(contradicts_water_hold=False, contradicts_feed_hold=False)


def quiet_background(h: Harness, *, guard: bool = True) -> None:
    """The engine's own calls are not under test here: answer them, so nothing is left unscripted."""
    check = decision_output(action=DecisionAction.check_first, review_in_days=3)
    h.ai.script("daily_decision", ok(check), repeat=True)
    if guard:
        h.ai.script("guard_check", ok(KEEP), repeat=True)


def alex_saw(h: Harness, text: str) -> bool:
    return any(text in m.text for m in h.alex.received())


def asked(h: Harness, route: str) -> str:
    """The member's message in the newest request of that chat route."""
    body = requests_of(h, route)[-1].body["messages"]
    return str([m for m in body if m["role"] == "user"][-1]["content"][-1]["text"])


async def test_every_routing_stage(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    async with e2e_factory(load=False) as h:
        alex = h.alex
        quiet_background(h)
        h.ai.script("chat", ok("Here is what I think."), repeat=True)
        h.ai.script("general_chat", ok("In general: check first."), repeat=True)
        await h.load_household(only=["monstera", "calathea", "fern"])
        monstera, fern = (PlantId(h.ids[k]) for k in ("monstera", "fern"))
        expected: Counter[int] = Counter()

        async def say(text: str, stage: RouterStage) -> None:
            expected[stage.value] += 1
            await alex.send_text(text)

        def answers(about: str | None = None) -> list[RecordedMessage]:
            found = [
                m
                for m in alex.received()
                if m.text.endswith(("Here is what I think.", "In general: check first."))
            ]
            return [m for m in found if about is None or m.text.startswith(f"About {about}:")]

        # Stage 3, lexical: a name in the text, no active plant. The answer names the plant.
        await say("How is the Fern doing?", RouterStage.lexical)
        fern_answer = answers("Fern")[-1]
        assert "Fern" in asked(h, "chat") and await active_plant_of(h, "alex") is None
        # the answer is about one plant for its whole life, so it is mapped to that plant
        assert await h.container.get(MessageMap).lookup(ALEX_ID, fern_answer.message_id) == fern

        # Stage 2, the active plant: tapping Ask makes the monstera active; the text names nobody.
        await alex.tap_data(alex.screen(), AskCb(plant_id=monstera).pack())
        assert await active_plant_of(h, "alex") == monstera
        await say("Does it need more light?", RouterStage.active_plant)
        assert not answers("Monstera")  # the active plant is not named

        # Stage 1, a reply to a message mapped to the fern: the fern, for this message only.
        await alex.reply_to(fern_answer, "and what about its watering?")
        expected[RouterStage.reply_mapped.value] += 1
        assert "its watering" in asked(h, "chat")
        assert "Fern" in str(requests_of(h, "chat")[-1].body["messages"][0])  # the fern's dossier
        assert answers("Fern")[-1].message_id > fern_answer.message_id  # the answer names the plant
        assert await active_plant_of(h, "alex") == monstera  # the active plant did not change

        # Stage 4, lexical pick: two plants match "living room"; no active plant.
        header = next(m for m in alex.received() if m.text.startswith("Talking about Monstera"))
        await alex.tap_data(header, LeaveCb(plant_id=monstera).pack())
        assert await active_plant_of(h, "alex") is None
        calls_before = len(requests_of(h, "chat"))
        await say("the living room plants look dry", RouterStage.pick)
        pick = alex.screen()
        assert pick.text == "Which plant is this about?"
        assert [
            b.text
            for b in alex.buttons(pick)
            if b.callback_data and b.text != "Not about one plant"
        ] == [
            "Monstera",
            "Calathea",
        ]
        assert len(requests_of(h, "chat")) == calls_before  # nothing answered before the pick
        await alex.tap(pick, "Calathea")
        assert "living room plants" in asked(h, "chat") and answers("Calathea")

        # Stage 5, the model: no name, no active plant, no reply. The router route sees the roster only.
        h.ai.script("router", ok(RouterOutput(choice="plant", plant_number=3)))
        await say("the tall leafy thing looks sad", RouterStage.model)
        roster = str(requests_of(h, "router")[-1].body["messages"][0]["content"][0]["text"])
        assert "3. Fern" in roster and "tall leafy" not in roster.split("Message:")[0]
        assert answers("Fern")[-1].message_id > fern_answer.message_id and len(answers("Fern")) == 3

        # Stage 6, general: the router says it is not about a plant: general_chat, nothing mapped.
        h.ai.script("router", ok(RouterOutput(choice="general", plant_number=None)))
        await say("any tips for the dark months?", RouterStage.general)
        assert h.ai.calls("general_chat") == 1 and "dark months" in asked(h, "general_chat")
        general = alex.received()[-1]
        assert general.text == "In general: check first."
        assert await h.container.get(MessageMap).lookup(ALEX_ID, general.message_id) is None

        # Care messages are never mapped; a reply to one that names no plant gets the question with the
        # plants that message showed.
        for plant in (monstera, fern):
            await h.services.tasks.create(
                SYSTEM,
                NewOccurrence(
                    plant_id=plant,
                    kind=TaskKind.rotate,
                    origin=TaskOrigin.recurrence,
                    due_on=h.local(0).date(),
                    earliest_on=h.local(-7).date(),
                    latest_on=h.local(0).date(),
                    idempotency_key=f"e2e:rotate:{plant}",
                ),
            )
        await h.advance_to(h.local(0, 8, 0))
        page = (await h.care_message_pages(alex))[0]
        assert await h.container.get(MessageMap).lookup(ALEX_ID, page.message_id) is None
        await alex.reply_to(page, "what should I do about this?")
        expected[RouterStage.pick.value] += 1
        shown = alex.screen()
        assert shown.text == "Which plant is this about?"
        on_page = list(
            dict.fromkeys(re.findall(r"^\d+\. .*?<b>(.+?)</b>", page.text, re.MULTILINE))
        )
        assert {"Monstera", "Fern"} <= set(on_page)
        assert [
            b.text
            for b in alex.buttons(shown)
            if b.callback_data and b.text != "Not about one plant"
        ] == on_page  # exactly the plants that care message showed, in its order
        # the navigation screen shows no plant: a reply to it naming none is asked of the whole roster
        await alex.send_text("/home")
        home = alex.screen()
        assert await h.container.get(MessageMap).lookup(ALEX_ID, home.message_id) is None
        await alex.reply_to(home, "hmm, what now?")
        expected[RouterStage.pick.value] += 1
        whole = [b.text for b in alex.buttons(alex.screen()) if b.callback_data]
        assert (
            set(whole[:3]) == {"Monstera", "Calathea", "Fern"} and "Not about one plant" in whole
        )  # the roster

        # The stage counts: kept in package_state (owned by ai) and equal to what was exercised.
        stored = await state_value(h, "ai", "router_stages:2026-12")
        assert {int(k): v for k, v in stored.items()} == dict(expected)
        counts = await h.container.get(LedgerQueries).router_stage_counts(MONTH)
        assert {c.stage.value: c.count for c in counts if c.count} == dict(expected)
        assert set(expected) == {s.value for s in RouterStage}  # all six stages were exercised
        h.assert_private_only()
        h.assert_logs_clean_of_members()
        report_traffic(h)


async def sessions(h: Harness) -> list[list[RecordedRequest]]:
    """The recorded chat requests grouped by session (the ledger names each call's session), refused
    calls left out: a refused turn never enters a later request, so it is not part of the prefix chain."""
    rows = [r for r in await h.query(select(AiCallRow).order_by(AiCallRow.id)) if r.route == "chat"]
    requests = requests_of(h, "chat")
    assert len(rows) == len(requests)
    grouped: dict[str, list[RecordedRequest]] = {}
    for row, request in zip(rows, requests, strict=True):
        if row.stop_reason != "refusal":
            grouped.setdefault(str(row.session_id), []).append(request)
    return list(grouped.values())


async def test_chat_requests_hold_their_invariants(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    async with e2e_factory(load=False) as h:
        alex, anna = h.alex, h.anna
        quiet_background(h, guard=False)
        h.ai.script(
            "summarise", ok(summarise_output(summary="They talked about light.")), repeat=True
        )
        await h.load_household(only=["monstera"])
        monstera = PlantId(h.ids["monstera"])
        answers: list[str] = []

        def judge(text: str, *, guard: bool | None = None) -> None:
            verdict = GuardCheckOutput(
                contradicts_water_hold=bool(guard), contradicts_feed_hold=False
            )
            h.ai.script(  # the check is told which answer it judges: it is scripted by that answer
                "guard_check", ok(verdict), repeat=True, match=lambda body: text in json.dumps(body)
            )

        def script(text: str, *, guard: bool | None = None) -> None:
            answers.append(text)
            h.ai.script("chat", ok(text))
            judge(text, guard=guard)

        async def turn(question: str, answer: str, *, guard: bool | None = None) -> RecordedMessage:
            script(answer, guard=guard)
            await alex.send_text(question)
            return alex.received()[-1]

        await alex.send_text("/home")
        await alex.tap_data(alex.screen(), AskCb(plant_id=monstera).pack())
        # 1-2. Two turns of one session.
        await turn("How much light does it need?", "Bright, indirect light suits it.")
        await turn("And what about humidity?", "Average room humidity is fine.")
        first_two = (await sessions(h))[0]
        assert len(first_two) == 2
        assert_chat_session(first_two)
        # the snapshot stored at session start is exactly what went on the wire
        (conversation,) = await h.query(select(ConversationRow))
        live = conversation.session["live"]
        wire = first_two[-1].body
        assert (
            live["a"]["text"] == wire["system"][0]["text"]
            and live["r"]["text"] == wire["system"][1]["text"]
        )
        assert live["b"] == wire["messages"][0]["content"][0]["text"]
        assert live["g"] == wire["messages"][1]["content"]
        assert "Today:" in live["g"] and "Guarded advice" in live["g"]

        # 3. A diagnosis lands mid-session: a system message after the newest user message, nothing
        # earlier changed.
        await h.services.health.record_diagnosis(
            SYSTEM, monstera, diagnosis_content(), analysis_id=None
        )
        await h.settle()
        await turn("Anything new on it?", "The diagnosis says light is the cause.")
        third = requests_of(h, "chat")[-1].body["messages"]
        assert third[-1]["role"] == "system" and third[-1]["content"].startswith("Update:")
        assert third[-2]["role"] == "user" and "Anything new on it?" in str(third[-2]["content"])
        assert third[:-2] == requests_of(h, "chat")[-2].body["messages"] + [
            {"role": "assistant", "content": [{"type": "text", "text": answers[1]}]}
        ]

        # 4. A watering (care state change) is another note; a plain answer advising to water during the
        # resulting hold is checked and gets the correction line.
        await h.services.care.log_care(
            await h.actor_of(anna),
            monstera,
            CareInput(kind=CareKind.water, happened_at=h.clock.now()),
        )
        await h.settle()
        guards = h.ai.calls("guard_check")
        advising = await turn("Should I water it again?", "Yes, water it again now.", guard=True)
        assert h.ai.calls("guard_check") == guards + 1
        assert advising.text.endswith("Note: the soil check says not to water yet.")
        assert "advises" not in advising.text
        assert requests_of(h, "chat")[-1].body["messages"][-1]["role"] == "system"
        # an answer that agrees with the hold is checked too, and left alone
        agreeing = await turn("OK, when then?", "Wait and check the soil first.", guard=False)
        assert h.ai.calls("guard_check") == guards + 2
        assert agreeing.text == "Wait and check the soil first."

        # 5. A refusal mid-stream: the partial draft is discarded and never replayed.
        partial = "Sure, give it plenty of water right now"
        h.ai.script("chat", refusal(partial_text=partial))
        calls_before = len(h.session.calls)
        await alex.send_text("What about a lot of water?")
        shown = [
            getattr(c, "text", None) or ""
            for c in h.session.calls[calls_before:]
            if isinstance(c, SendMessage)
        ]
        assert (
            all(partial not in text for text in shown)
            and "I can't help with that one" in alex.screen().text
        )
        assert not any(partial in m.text for m in h.session.messages(ALEX_ID))
        await turn("Never mind. Fine, thanks.", "You are welcome.")
        later = requests_of(h, "chat")[-1].body
        assert (
            partial not in str(later)
            and "plenty of water" not in str(later)
            and "a lot of water" not in str(later)
        )

        # 6. A turn served by a fallback model ends the session; the next message starts a new one.
        summaries = h.ai.calls("summarise")
        answers.append("Served by the fallback.")
        judge("Served by the fallback.")
        h.ai.script("chat", fallback("claude-sonnet-5", ok("Served by the fallback.")))
        await alex.send_text("One more question on its light")
        (conversation,) = await h.query(select(ConversationRow))
        assert not conversation.session  # no live session is left: it ended with that turn
        assert h.ai.calls("summarise") == summaries + 1  # and was folded into the summary
        assert alex.received()[-1].text == "Served by the fallback."
        await turn("And now the next question", "A fresh session answers.")
        fresh = requests_of(h, "chat")[-1].body["messages"]
        assert (
            len(fresh) == 2 and len(fresh[0]["content"]) == 3
        )  # B, S (the new summary), the question
        assert "They talked about light." in fresh[0]["content"][1]["text"]

        # 7. Thirty idle minutes end a session: summarise runs, the next turn starts over.
        summaries = h.ai.calls("summarise")
        # the job runs every ten minutes (its slots), so a session is closed within forty minutes of silence
        await h.advance_by(timedelta(minutes=41))
        assert h.ai.calls("summarise") == summaries + 1
        await turn("Back again after a while", "Welcome back.")
        assert len(requests_of(h, "chat")[-1].body["messages"]) == 2

        # 8. The invariants hold on every session that was recorded.
        groups = await sessions(h)
        assert len(groups) == 3  # the first session (it ends with the fallback turn), then two more
        for group in groups:
            assert_chat_session(group)
        assert (
            sum(len(g) for g in groups) == h.ai.calls("chat") - 1
        )  # the refused call is the one left out
        h.assert_logs_clean([*answers, partial])
        h.assert_logs_clean_of_members()
        h.assert_private_only()

        # 9. The check itself is not blind: a timestamp in the dossier, or a dossier that moves, fails it.
        with pytest.raises(AssertionError, match="date or a time"):
            assert_chat_session(
                with_changed_dossier(first_two, " Last watered 2026-12-01 at 08:30.")
            )
        moved = with_changed_dossier(first_two[1:], " Moved to the bedroom.")
        with pytest.raises(AssertionError, match="dossier text moved"):
            assert_chat_session([first_two[0], *moved])
        report_traffic(h)


def patch_dossier(monkeypatch: pytest.MonkeyPatch) -> None:
    """The dossier builder is changed for one test (a date and a time appended), the way a regression would."""
    import plantnurse.ai.dossier as dossier

    real = dossier.render
    monkeypatch.setattr(
        dossier, "render", lambda *a, **k: real(*a, **k) + "\nLast checked 2026-12-01 08:30."
    )


async def test_a_timestamp_in_the_dossier_never_reaches_the_wire(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The volatile-value demonstration, run against the real code: the system must not send it."""
    patch_dossier(monkeypatch)
    async with e2e_factory(load=False) as h:
        quiet_background(h, guard=False)
        h.ai.script("chat", ok("This answer must never be asked for."), repeat=True)
        await h.load_household(only=["monstera"])
        await h.alex.send_text("How is the Monstera doing?")
        assert requests_of(h, "chat") == []  # the date guard refused the request before it left
        assert alex_saw(h, OUTAGE_LINE)  # and the member is told the assistant is unavailable
        assert not [r for r in await h.query(select(AiCallRow)) if r.route == "chat"]  # no row
        # and a request that did carry it would fail the invariants check
        monkeypatch.undo()
        monstera = PlantId(h.ids["monstera"])
        await h.alex.send_text("/home")
        await h.alex.tap_data(h.alex.screen(), AskCb(plant_id=monstera).pack())
        await h.alex.send_text("Is it fine now?")
        (good,) = [g for g in await sessions(h)]
        assert_chat_session(good)
        with pytest.raises(AssertionError, match="date or a time"):
            assert_chat_session(with_changed_dossier(good, "\nLast checked 2026-12-01 08:30."))

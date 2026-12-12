"""L. Albums and throttle (T7): one plant from a six-photo album, queued texts, throttled taps."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from plantnurse.bot.chat.callbacks import AskCb
from plantnurse.domain.ai import GuardCheckOutput
from plantnurse.domain.enums import PhotoSource
from plantnurse.domain.ids import PlantId
from tests.e2e.harness import ALEX_ID, TAP_GAP, Harness
from tests.e2e.system.helpers_1 import report_traffic, requests_of
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import identify_output
from tests.fakes.telegram import RecordedMessage

QUESTIONS = (
    "first question about the plant",
    "second question about it",
    "third and last question",
)


def asked(body: dict[str, object]) -> str:
    """The member's message of the newest user turn of a chat request."""
    messages = body["messages"]
    assert isinstance(messages, list)
    last = [m for m in messages if m["role"] == "user"][-1]["content"][-1]["text"]
    assert isinstance(last, str)
    return last


async def test_albums_and_throttle(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    async with e2e_factory(household=["monstera", "fern"]) as h:
        alex = h.alex
        inventory, photos = h.services.inventory, h.services.photos
        plants_before = len(await inventory.plants())

        # 1. A six-photo album, one part delivered twice: one plant, one identify call, six photos.
        h.ai.script(
            "identify", ok(identify_output(0.82, 0.1, names=["Monstera deliciosa", "Pothos x"]))
        )
        parts = h.session.album(ALEX_ID, 6)
        h.session.enqueue(parts[2])  # Telegram redelivers one update
        await h.settle(together=True)
        assert "You sent 6 photos" in alex.screen().text and h.ai.calls("identify") == 0
        for number in (1, 2, 3):
            await alex.tap(alex.screen(), f"📷 {number}")
        await alex.tap(alex.screen(), "Identify with 3")
        assert "Is it one of these" in alex.screen().text
        assert h.ai.calls("identify") == 1
        await alex.tap(alex.screen(), "82%")
        await alex.tap(alex.screen(), "Living room")
        plants = await inventory.plants()
        assert len(plants) == plants_before + 1  # one plant
        new = max(plants, key=lambda p: int(p.id))
        attachments = await photos.attachments(new.id, limit=20)
        assert len(attachments) == 6  # six photo attachments, the repeated part counted once
        assert {a.source for a in attachments} == {PhotoSource.identification}
        assert h.ai.calls("identify") == 1
        assert len(requests_of(h, "identify")) == 1
        await alex.tap(alex.screen(), "Finish later")  # this walk does not care about facts
        await alex.tap(alex.screen(), "Done")

        # 2. Three texts within one second: all handled, in order.
        h.ai.script("chat", ok("Noted."), repeat=True)
        h.ai.script(
            "guard_check",
            ok(GuardCheckOutput(contradicts_water_hold=False, contradicts_feed_hold=False)),
            repeat=True,
        )
        await alex.tap_data(alex.screen(), AskCb(plant_id=PlantId(h.ids["monstera"])).pack())
        before = len(requests_of(h, "chat"))
        for text in QUESTIONS:
            h.session.text(ALEX_ID, text)
        await h.settle(together=True)
        chats = requests_of(h, "chat")[before:]
        assert [q in asked(r.body) for q, r in zip(QUESTIONS, chats, strict=True)] == [True] * 3
        answers = [m for m in alex.received() if m.text.startswith("Noted.")]
        assert len(answers) == 3 and [m.message_id for m in answers] == sorted(
            m.message_id for m in answers
        )
        alex.sent_texts.extend(QUESTIONS)

        # 3. Three taps within one second on one button: the first acts, the others are answered and ignored.
        data = AskCb(plant_id=PlantId(h.ids["fern"])).pack()

        def headers() -> list[RecordedMessage]:
            return [m for m in alex.received() if m.text.startswith("Talking about")]

        shown = len(headers())
        screen = alex.screen()
        h.clock.advance(
            TAP_GAP
        )  # past the throttle of the last tap; the three below share one instant
        taps = [h.session.callback(ALEX_ID, screen.message_id, data) for _ in range(3)]
        await h.settle(together=True)
        assert len(headers()) == shown + 1  # one header: only the first tap acted
        for update in taps:
            assert update.callback_query is not None
            assert (
                len(h.session.callback_answers(update.callback_query.id)) >= 1
            )  # every tap answered
        h.assert_private_only()
        h.assert_logs_clean_of_members()
        report_traffic(h)

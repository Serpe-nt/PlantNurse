"""QA round 3: the lapse rule on the real engine, services and bot (care-rules.md 7.11).

Thirty days of care messages from before the upgrade are in the store; then about 8 days run with every chore,
setup question and risk item ignored and the waterings done. Nothing lapses on the first planning, every care
message reaches both members in pages Telegram accepts, no message asks more than two cadence questions, each
question is shown before it counts as asked, and an answer through the bot changes the engine, the plant card
and the next message.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import timedelta

from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.bot.ui.text import rendered_length
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.bot_framework import PlantParams
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import (
    CheckKind,
    ChoreCadence,
    DeliveryState,
    NudgeKind,
    NudgeState,
    ReadingLevel,
    TaskKind,
    TaskOrigin,
    TaskResponse,
)
from plantnurse.domain.ids import OccurrenceId, OperationId, PlantId
from plantnurse.domain.nudges import (
    CadenceQuestion,
    CareItem,
    CareMessageContent,
    DeliverySent,
    NewNudge,
    NudgeStore,
    PageSent,
    RoomGroup,
)
from plantnurse.domain.services import CompletionInput, NewOccurrence
from plantnurse.engine.care_windows.cadence import Cadences
from tests.e2e.care_nudges.helpers_1 import run_day, trim_jobs
from tests.e2e.care_nudges.helpers_2 import world
from tests.e2e.harness import Harness

DAY = timedelta(days=1)
KEYS = ("monstera", "sansevieria", "calathea", "fern", "aloe")
WALK_DAYS = 8
SEED_DAYS = 30
OLD_ROTATE = KEYS
READY = {
    CheckKind.finger_depth: ReadingLevel.dry,
    CheckKind.top_2cm: ReadingLevel.dry,
    CheckKind.whole_pot: ReadingLevel.dry_through,
    CheckKind.bark_weight: ReadingLevel.light_silvery,
    CheckKind.reservoir: ReadingLevel.empty,
}
WATERINGS = (TaskKind.water, TaskKind.refill, TaskKind.check, TaskKind.reservoir_check)
PAGE_UNITS, PAGE_BUTTONS = 4096, 100


async def do_waterings(h: Harness, day: object) -> None:
    """The household waters what is asked (checks answered ready, then the waterings they open)."""
    who = await h.actor_of(h.alex)
    for _ in range(3):
        for occ in await h.services.tasks.due_on(day):  # type: ignore[arg-type]
            if occ.kind not in WATERINGS:
                continue
            plant = await h.services.inventory.plant(occ.plant_id)
            if occ.kind in (TaskKind.check, TaskKind.reservoir_check):
                advice = await h.container.get(Engine).guarded_advice(occ.plant_id)
                kind = advice.check_kind or CheckKind.finger_depth
                response = CompletionInput(
                    response=TaskResponse.reading, check_kind=kind, level=READY[kind]
                )
            else:
                response = CompletionInput(response=TaskResponse.watered)
            await h.services.tasks.complete(
                who,
                occ.id,
                plant.care_state_revision,
                response,
                operation_id=OperationId(f"qa3:{occ.id}:{day}"),
            )
    h.clock.advance(timedelta(seconds=30))  # past the render queue's coalescing window
    await h.settle()


async def seed_old_messages(h: Harness, start: object) -> list[OccurrenceId]:
    """Five rotate chores long overdue, and 30 released, delivered care messages before today that list
    every open item: what the store holds on the day the lapse rule is deployed."""
    old: list[OccurrenceId] = []
    for key in OLD_ROTATE:
        plant = PlantId(h.ids[key])
        occ = await h.services.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=plant,
                kind=TaskKind.rotate,
                origin=TaskOrigin.recurrence,
                due_on=start - 25 * DAY,  # type: ignore[operator]
                earliest_on=start - 26 * DAY,  # type: ignore[operator]
                latest_on=start - 24 * DAY,  # type: ignore[operator]
                idempotency_key=f"qa3:old-rotate:{key}",
            ),
        )
        old.append(occ.id)
    items = tuple(
        CareItem(
            occurrence_id=o.id,
            plant_id=o.plant_id,
            room_id=None,
            kind=o.kind,
            origin=o.origin,
            must_do=True,
            alert=False,
            care_state_revision=0,
        )
        for o in await h.services.tasks.open_all()
    )
    store = h.container.get(NudgeStore)
    members = (h.alex, h.anna)
    for k in range(1, SEED_DAYS + 1):
        day = start - k * DAY  # type: ignore[operator]
        nudge = await store.create(
            NewNudge(
                kind=NudgeKind.care_message,
                local_date=day,
                idempotency_key=f"qa3-seed-{k}",
                plant_id=None,
                content=CareMessageContent(
                    local_date=day, weather=None, rooms=(RoomGroup(room_id=None, items=items),)
                ),
                release_at=h.clock.now(),
                recipients=tuple(h.ids[m.key] for m in members),
            )
        )
        await store.release(nudge.id)
        for delivery in await store.deliveries(nudge.id):
            member = next(m for m in members if h.ids[m.key] == delivery.member_id)
            await store.begin_attempt(delivery.id)
            page = PageSent(
                page_no=1,
                chat_id=member.telegram_id,
                message_id=900_000 + k * 10 + (1 if member is h.anna else 0),
                occurrence_ids=tuple(i.occurrence_id for i in items),
            )
            await store.record_outcome(delivery.id, DeliverySent(pages=(page,)))
    return old


async def test_the_lapse_rule_after_an_upgrade_with_a_month_of_old_messages(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    async with world(e2e_factory, KEYS) as h:
        await walk(h)


async def walk(h: Harness) -> None:
    trim_jobs(h, "care.monthly_report", "weather.sync", "light.yesterday", "care.daily")
    store = h.container.get(NudgeStore)
    cadences = Cadences(h.container)
    engine = h.container.get(Engine)
    start = h.clock.now().astimezone(h.local(0).tzinfo).date()
    old = await seed_old_messages(h, start)
    assert await cadences.lapse_since() is None  # no planning has applied the rule yet
    before = {o: (await h.services.tasks.get(o)).due_on for o in old}

    ever_pending: set[tuple[PlantId, TaskKind]] = set()
    shown: set[tuple[PlantId, TaskKind]] = set()
    answered: list[CadenceQuestion] = []
    answer_day = start
    messages = 0
    counts: list[int] = []
    for n in range(1, WALK_DAYS + 1):
        day = start + n * DAY
        await run_day(h, day)
        if n == 1:  # the first planning lapses nothing and asks nothing
            assert await cadences.lapse_since() is not None
            assert await cadences.pending() == {}
            assert {o: (await h.services.tasks.get(o)).due_on for o in old} == before
        for nudge in await store.nudges_on(day, NudgeKind.care_message):
            if nudge.state is not NudgeState.released:
                continue
            messages += 1
            assert isinstance(nudge.content, CareMessageContent)
            deliveries = await store.deliveries(nudge.id)
            assert sorted(d.member_id for d in deliveries) == sorted([h.ids["alex"], h.ids["anna"]])
            assert all(d.state is DeliveryState.sent for d in deliveries), day
            questions = nudge.content.cadence_questions
            assert len(questions) <= 2, (day, len(questions))
            assert n > 1 or questions == ()
            counts.append(len(questions))
            shown |= {(q.plant_id, q.kind) for q in questions}
            for member in (h.alex, h.anna):
                for page in await h.care_message_pages(member, day):
                    assert rendered_length(page.text) <= PAGE_UNITS, day
                    assert sum(len(r) for r in page.rows) <= PAGE_BUTTONS, day
            if (
                len(questions) == 2 and not answered
            ):  # answer through the bot, on the page that shows them
                answered, answer_day = list(questions), day
                for page in await h.care_message_pages(h.alex, day):
                    if any(b.text == "Q1 Half as often" for b in h.alex.buttons(page)):
                        await h.alex.tap(page, "Q1 Half as often")
                        await h.alex.tap(page, "Q2 Stop for this plant")
                        break
                else:
                    raise AssertionError("no page shows the questions")
        ever_pending |= set(await cadences.pending())
        await do_waterings(h, day)
        if answered and day > answer_day:  # later messages leave the stopped chore out
            stopped = answered[1]
            for nudge in await store.nudges_on(day, NudgeKind.care_message):
                if isinstance(nudge.content, CareMessageContent):
                    listed = {
                        (i.plant_id, i.kind)
                        for g in (*nudge.content.trouble, *nudge.content.rooms)
                        for i in g.items
                    }
                    assert (stopped.plant_id, stopped.kind) not in listed, day
    assert messages >= 4  # the walk really sent care messages
    assert ever_pending, "nothing ever lapsed"
    assert answered, "no care message carried two questions"
    # a question is marked asked only after a delivered message carried it
    for pair in ever_pending:
        if await cadences.asked(*pair):
            assert pair in shown, pair
    # none is left behind: what is not shown is still waiting, and little is
    left = ever_pending - shown
    assert left == (set(await cadences.pending()) - shown)
    # questions wait their turn, two a message, none skipped: once they start every message carries two
    # (or fewer only when the queue is empty)
    first_asked = next(i for i, c in enumerate(counts) if c)
    assert all(c == 2 for c in counts[first_asked:] if left), counts
    h.assert_private_only()

    # the engine and the plant card took the answers
    half, stop = answered
    assert (await engine.chore_cadences(half.plant_id))[half.kind] is ChoreCadence.half
    assert (await engine.chore_cadences(stop.plant_id))[stop.kind] is ChoreCadence.stopped
    assert stop.kind not in {o.kind for o in await h.services.tasks.open_for_plant(stop.plant_id)}
    for q, word in ((half, "half as often"), (stop, "stopped")):
        async with (
            h.container.db.transaction() as session
        ):  # the card's first-open question is not under test
            await h.container.state_for("bot").set_if_absent(
                session, f"card_opened:{int(q.plant_id)}", {}
            )
        await h.alex.send_text("/start")
        await h.alex.tap_data(h.alex.screen(), pack_screen("cc", PlantParams(plant_id=q.plant_id)))
        text = h.alex.text_of(h.alex.screen())
        assert "Chores changed" in text and f"{q.kind.value.replace('_', ' ')} {word}" in text

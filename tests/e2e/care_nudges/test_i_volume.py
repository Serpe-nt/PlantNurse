"""Scenario I: message volume (C8, C12; release item 10), T52a.

The care engine messages a member at most once a day and only when something reached its latest day. These
tests count messages in the database and on the recorded transport.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date, timedelta

from aiogram.methods import SendMessage

from plantnurse.config import DEFAULTS
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    AdminNoticeKind,
    CheckKind,
    DecisionAction,
    NudgeKind,
    NudgeState,
    PlantStatus,
    ReadingLevel,
    ReadingMeaning,
    StatusSource,
    TaskKind,
    TaskOrigin,
)
from plantnurse.domain.ids import MemberId, PlantId
from plantnurse.domain.nudges import (
    AdminNoticeContent,
    CareMessageContent,
    NoRecipientPayload,
    Nudge,
    NudgeStore,
    OverdueTroublePayload,
    QuietWeekContent,
    UrgentAlertContent,
)
from plantnurse.domain.services import NewOccurrence, ReadingInput
from tests.e2e.care_nudges.helpers_1 import (
    Spec,
    add_healthy_plants,
    answer_open,
    canonical_species,
    new_plant,
    print_traffic,
    run_day,
    script_decisions,
    set_aside_questions,
    trim_jobs,
)
from tests.e2e.harness import Harness

Factory = Callable[..., AbstractAsyncContextManager[Harness]]
DAY1, DAY2, DAY3, DAY4 = (date(2026, 12, d) for d in (1, 2, 3, 4))


async def test_i_wet_critical_plant_is_not_asked_again_the_next_day(e2e_factory: Factory) -> None:
    async with e2e_factory(load=False) as h:
        await canonical_species(h, ["Goeppertia"])
        script_decisions(h, DecisionAction.check_first, review_in_days=1)
        ids = await h.load_household(only=["calathea"])
        calathea = PlantId(ids["calathea"])
        tasks = h.services.tasks
        await h.advance_to(h.local(DAY2, 8, 5))
        first = [o for o in await tasks.open_for_plant(calathea) if o.kind is TaskKind.check]
        assert (
            len(first) == 1 and first[0].due_on == DAY2
        )  # its first check, due the day after it was added
        page = (await h.care_message_pages(h.alex, DAY2))[0]
        await h.alex.tap_item(page, "Calathea", "check the soil")
        await h.alex.tap(page, "Wet")
        readings = await h.services.care.readings(calathea)
        assert len(readings) == 1 and readings[0].meaning is ReadingMeaning.veto
        assert readings[0].check_kind is CheckKind.top_2cm and readings[0].level is ReadingLevel.wet
        # the next check comes from the drying forecast: not tomorrow, never sooner than the day after
        later = [o for o in await tasks.open_for_plant(calathea) if o.kind is TaskKind.check]
        assert len(later) == 1 and later[0].id != first[0].id
        assert DAY2 + timedelta(days=2) <= later[0].due_on <= DAY2 + timedelta(days=4), later[0]
        # tomorrow's care message (if any) does not ask for it, and the Today screen lists no check for it
        await h.advance_to(h.local(DAY3, 8, 5))
        asked = [
            o
            for o in await tasks.due_on(DAY3)
            if o.plant_id == calathea and o.kind is TaskKind.check
        ]
        assert asked == []
        for member in (h.alex, h.anna):
            text = "\n".join(p.text for p in await h.care_message_pages(member, DAY3))
            assert "Calathea</b> (critical) - check the soil" not in text
        today = await h.alex.today()
        assert "Check the soil · <b>Calathea</b>" not in today
        print_traffic(h, "test_i_wet_critical_plant_is_not_asked_again_the_next_day")


async def test_i_no_recipient_for_48_hours_notifies_the_admin_once(e2e_factory: Factory) -> None:
    async with e2e_factory(load=False) as h:
        script_decisions(h, DecisionAction.water, review_in_days=1)
        ids = await h.load_household(only=["monstera"])
        monstera = PlantId(ids["monstera"])
        store = h.container.get(NudgeStore)
        users = h.services.users
        for member in (h.alex, h.anna):  # both pause their care messages (and Alex his alerts too)
            who = await h.actor_of(member)
            await users.set_switches(who, MemberId(h.ids[member.key]), care_messages=False)
        await users.set_switches(
            await h.actor_of(h.alex), MemberId(ids["alex"]), urgent_alerts=False
        )
        # a dry reading opens a must-do watering for today: nobody is left to tell
        await h.services.care.record_reading(
            await h.actor_of(h.alex),
            monstera,
            ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.dry),
        )
        await h.settle()
        assert [
            o.kind for o in await h.services.tasks.open_for_plant(monstera) if o.is_must_do(DAY1)
        ] == [TaskKind.water]
        await h.advance_to(h.local(DAY2, 20, 0))
        assert await store.nudges_on(DAY2, NudgeKind.admin_notice) == ()
        assert await store.nudges_on(DAY1, NudgeKind.admin_notice) == ()
        await h.advance_to(h.local(DAY3, 7, 30))  # 48 hours from the pause have passed
        notices = [n for d in (DAY3,) for n in await store.nudges_on(d, NudgeKind.admin_notice)]
        assert len(notices) == 1 and notices[0].state is NudgeState.released
        content = notices[0].content
        assert isinstance(content, AdminNoticeContent) and isinstance(
            content.payload, NoRecipientPayload
        )
        assert content.payload.plant_id == monstera and content.payload.task_kind is TaskKind.water
        deliveries = await store.deliveries(notices[0].id)
        assert [d.member_id for d in deliveries] == [
            ids["alex"]
        ]  # the admin, whatever his own pause
        assert deliveries[0].sent_at is not None and deliveries[0].sent_at >= h.local(DAY3, 6, 0)
        assert len(h.alex.received()) == 1 and h.anna.received() == []
        assert (
            notices[0].kind is NudgeKind.admin_notice
            and AdminNoticeKind.no_recipient == content.payload.kind
        )
        # and once: another day later there is no second notice, and no care message went to anyone
        await h.advance_to(h.local(DAY4, 9, 0))
        all_notices = [
            n
            for d in (DAY1, DAY2, DAY3, DAY4)
            for n in await store.nudges_on(d, NudgeKind.admin_notice)
        ]
        assert len(all_notices) == 1
        for d in (DAY1, DAY2, DAY3, DAY4):
            for n in await store.nudges_on(d, NudgeKind.care_message):
                assert [x for x in await store.deliveries(n.id) if x.sent_at is not None] == []
        assert len(h.alex.received()) == 1 and h.anna.received() == []
        h.assert_private_only()
        print_traffic(h, "test_i_no_recipient_for_48_hours_notifies_the_admin_once")


async def quiet_household(h: Harness, *, extra: tuple[str, ...] = ()) -> dict[str, PlantId]:
    """Two healthy drought-tolerant plants watered yesterday on a 30-day rhythm (nothing is due for weeks);
    the first day's chores, questions and risk fixes are set aside, so the household is really silent."""
    h.ai.unavailable()  # the estimator decides; no AI calls are needed to be quiet
    await h.load_household(only=list(extra))
    plants = await add_healthy_plants(
        h,
        [
            Spec("Quiet A", "dracaena trifasciata", CheckKind.whole_pot, 30, 1),
            Spec("Quiet B", "dracaena trifasciata", CheckKind.whole_pot, 30, 1),
        ],
    )
    await h.advance_to(h.local(DAY1, 7, 0))
    await set_aside_questions(h, chores=True)
    return plants


async def test_i_seven_silent_days_produce_one_quiet_week_note(e2e_factory: Factory) -> None:
    async with e2e_factory(load=False) as h:
        await quiet_household(h)
        store = h.container.get(NudgeStore)
        for offset in range(
            0, 8
        ):  # days 1 to 8: nothing reaches its latest day, nobody is messaged
            day = DAY1 + timedelta(days=offset)
            await run_day(h, day)
            assert await store.nudges_on(day) == (), day
        assert h.alex.received() == [] and h.anna.received() == []
        day9 = DAY1 + timedelta(
            days=8
        )  # the eighth day after the last message (the members joined on day 1)
        await run_day(h, day9)
        notes = await store.nudges_on(day9, NudgeKind.quiet_week_note)
        assert len(notes) == 2  # one note per member, nothing else
        assert [n.kind for n in await store.nudges_on(day9)] == [NudgeKind.quiet_week_note] * 2
        for note, member in zip(sorted(notes, key=lambda n: n.id), (h.alex, h.anna), strict=True):
            assert [d.member_id for d in await store.deliveries(note.id) if d.sent_at] == [
                h.ids[member.key]
            ]
            assert note.state is NudgeState.released and isinstance(note.content, QuietWeekContent)
            assert note.release_at >= h.local(day9, 8, 0)
            assert len(member.received()) == 1 and "All good" in member.received()[0].text
        # the note is itself a message: it ends the stretch, so the next day has none
        await run_day(h, day9 + timedelta(days=1))
        assert await store.nudges_on(day9 + timedelta(days=1)) == ()
        h.assert_private_only()
        print_traffic(h, "test_i_seven_silent_days_produce_one_quiet_week_note")


async def test_i_an_overdue_item_stops_the_quiet_week_note(e2e_factory: Factory) -> None:
    async with e2e_factory(load=False) as h:
        plants = await quiet_household(h, extra=("calathea",))
        store = h.container.get(NudgeStore)
        calathea = PlantId(h.ids["calathea"])
        day9 = DAY1 + timedelta(days=8)
        await h.advance_to(
            h.local(day9, 7, 30), exact=False
        )  # the stretch qualifies on this morning
        before = {m.name: len(m.received()) for m in h.members}
        await h.services.tasks.create(  # a follow-up of the critical plant, two days past its latest day
            SYSTEM,
            NewOccurrence(
                plant_id=calathea,
                kind=TaskKind.follow_up,
                origin=TaskOrigin.diagnosis_follow_up,
                due_on=day9 - timedelta(days=3),
                earliest_on=day9 - timedelta(days=3),
                latest_on=day9 - timedelta(days=2),
                idempotency_key="e2e:i:overdue-follow-up",
            ),
        )
        await run_day(h, day9)
        # no quiet-week note, to anyone, at any time: the overdue item gets the care message instead
        assert await store.nudges_on(day9, NudgeKind.quiet_week_note) == ()
        (care,) = await store.nudges_on(day9, NudgeKind.care_message)
        assert len([d for d in await store.deliveries(care.id) if d.sent_at]) == 2
        for member in (h.alex, h.anna):
            assert "Calathea" in "\n".join(p.text for p in await h.care_message_pages(member, day9))
        # and the critical plant's item, two days past its original latest day, is escalated once
        alerts = [
            n for n in await store.nudges_on(day9, NudgeKind.urgent_alert) if n.plant_id == calathea
        ]
        kinds = sorted(
            n.content.payload.task_kind.value
            for n in alerts
            if isinstance(n.content, UrgentAlertContent)
            and isinstance(n.content.payload, OverdueTroublePayload)
        )
        assert kinds == [
            "check",
            "follow_up",
        ]  # the follow-up, and its own first check left open since day 2
        assert len({n.idempotency_key for n in alerts}) == 2  # once per occurrence
        # still open at 19:00: the evening reminder carries it (the care message was sent 11 hours before)
        await h.advance_to(h.local(day9, 19, 5))
        (reminder,) = await store.nudges_on(day9, NudgeKind.evening_reminder)
        assert reminder.state is NudgeState.released
        assert len([d for d in await store.deliveries(reminder.id) if d.sent_at]) == 2
        for member in (h.alex, h.anna):
            assert "Calathea" in member.received()[-1].text
        assert await store.nudges_on(day9, NudgeKind.quiet_week_note) == ()
        assert len(plants) == 2 and before["Alex"] <= len(h.alex.received())
        h.assert_private_only()
        print_traffic(h, "test_i_an_overdue_item_stops_the_quiet_week_note")


MONTH_DAYS = 30
# Jobs the two long scenarios drop (trim_jobs also drops housekeeping and AI bookkeeping, see helpers_1.TRIM_JOBS).
# Each costs seconds a simulated day and none feeds a care-message decision of an indoor, estimator-decided
# household whose plants are all in one room:
#   care.monthly_report  writes a monthly summary; not a care message and not a nudge of the kinds counted.
#   weather.sync         no outdoor plant: nothing is inferred from weather; the header shows a forecast only.
#   light.yesterday      the sun model's daily light record; no care rule reads it here.
#   care.risks           standing-risk detection (adds risk_fix chores with windows of a week; they are
#                        chores, never a day's only must-do item in this household).
#   care.daily           the daily care-state upkeep checks; the evaluation and plan jobs still run.
#   engine.first_chores  seeds each plant's first recurring chores (rotate, clean, ...) with wide windows.
# What the tests prove (the number of care days, a message only when an item reached its latest day, the
# per-day caps, the soil-walk link) comes from engine.evaluate, plan and release, which all run. The
# reviewer restored every dropped job and the month still passed (465 s); E2E_KEEP_JOBS=1 does the same.
MONTH_JOBS_OFF = (
    "care.monthly_report",
    "weather.sync",
    "light.yesterday",
    "care.risks",
    "care.daily",
    "engine.first_chores",
)


async def test_i_healthy_month_has_three_to_ten_care_days(e2e_factory: Factory) -> None:
    """Twenty healthy plants past calibration (average, drought-tolerant and moisture-loving), the estimator
    deciding (the AI is down), a month of mornings: a care message on the days something reached its latest
    day, and on no other day. The members do what each care message asks, the same morning.
    Dropped jobs: MONTH_JOBS_OFF (see its note above), none of which decides a care message here."""
    async with e2e_factory(load=False) as h:
        h.ai.unavailable()
        await h.load_household(only=[])
        specs = (
            [
                Spec(f"Avg{i:02d}", "monstera deliciosa", CheckKind.finger_depth, 7, 1)
                for i in range(8)
            ]
            + [
                Spec(f"Dry{i:02d}", "dracaena trifasciata", CheckKind.whole_pot, 14, 1)
                for i in range(6)
            ]
            + [
                Spec(f"Wet{i:02d}", "nephrolepis exaltata", CheckKind.top_2cm, 6, 1)
                for i in range(6)
            ]
        )
        await add_healthy_plants(h, specs)
        trim_jobs(h, *MONTH_JOBS_OFF)
        await h.advance_to(h.local(DAY1, 7, 0))
        store = h.container.get(NudgeStore)
        care_days: list[date] = []
        sends_seen = 0
        for offset in range(MONTH_DAYS):
            day = DAY1 + timedelta(days=offset)
            await run_day(h, day)
            reached = [o for o in await h.services.tasks.open_all() if o.latest_on <= day]
            messages = await store.nudges_on(day, NudgeKind.care_message)
            sent = [m for m in messages if m.state is NudgeState.released]
            calls = [c for c in h.session.calls[sends_seen:] if isinstance(c, SendMessage)]
            sends_seen = len(h.session.calls)
            if not reached:  # nothing reached its latest day: no message of any kind, to anyone
                assert messages == () and calls == [], day
                continue
            assert len(sent) == 1, day  # one care message a day, however many items
            care_days.append(day)
            deliveries = [d for d in await store.deliveries(sent[0].id) if d.sent_at is not None]
            assert sorted(d.member_id for d in deliveries) == sorted([h.ids["alex"], h.ids["anna"]])
            assert isinstance(sent[0].content, CareMessageContent)
            items = [i for g in (*sent[0].content.trouble, *sent[0].content.rooms) for i in g.items]
            assert any(i.must_do for i in items), day  # an item reached its latest day
            per_chat = Counter(getattr(c, "chat_id", None) for c in calls)
            assert set(per_chat) == {h.alex.telegram_id, h.anna.telegram_id}
            assert (
                per_chat[h.alex.telegram_id] == per_chat[h.anna.telegram_id]
            )  # the same pages for both
            await answer_open(h, day)
            await answer_open(h, day, only={TaskKind.water})  # what a ready reading just opened
        assert 3 <= len(care_days) <= 10, care_days
        assert [
            m for m in h.alex.received() if "Plant round" in m.text and "All good" in m.text
        ] == []
        h.assert_private_only()
        print_traffic(h, "test_i_healthy_month_has_three_to_ten_care_days")


ONBOARD_DAYS = 21
ONBOARD_JOBS_OFF = MONTH_JOBS_OFF  # the same jobs, for the same reasons (see above)


async def test_i_onboarding_thirty_plants_with_five_critical(e2e_factory: Factory) -> None:
    """Thirty new plants at once, five of them critical, the estimator deciding: the first 21 mornings.
    Dropped jobs: MONTH_JOBS_OFF (see its note). Here engine.first_chores is the one to weigh: it adds
    chores, not checks, and the counted things (calibration checks per day, care messages per member per
    day, the soil-walk link for the first checks) come from the evaluation and the planner, which run."""
    async with e2e_factory(load=False) as h:
        h.ai.unavailable()
        await h.load_household(only=[])
        admin = await h.admin_actor()
        plants: list[PlantId] = []
        for i in range(30):
            plants.append(
                await new_plant(h, f"Onboard {i:02d}", "monstera deliciosa", x=0.3 + 0.15 * i)
            )
        critical = set(plants[:5])
        for plant in critical:
            await h.services.health.set_status(
                admin,
                plant,
                PlantStatus.critical,
                reason="e2e onboarding",
                source=StatusSource.admin,
            )
        trim_jobs(h, *ONBOARD_JOBS_OFF)
        store = h.container.get(NudgeStore)
        tasks = h.services.tasks
        urgent: list[tuple[date, str, int | None]] = []
        most_calibration = 0
        first_message: Nudge | None = None
        first_texts: list[str] = []
        for offset in range(ONBOARD_DAYS):
            day = DAY1 + timedelta(days=offset)
            await run_day(h, day)
            nudges = await store.nudges_on(day)
            care = [n for n in nudges if n.kind is NudgeKind.care_message]
            assert len(care) <= 1, day
            for n in care:  # at most one care message per member per day
                sent = [d.member_id for d in await store.deliveries(n.id) if d.sent_at is not None]
                assert len(sent) == len(set(sent)), day
                if first_message is None:
                    first_message = n
                    for member in (h.alex, h.anna):  # as it was sent, before anyone answers
                        first_texts.append(
                            "\n".join(p.text for p in await h.care_message_pages(member, day))
                        )
            for n in nudges:
                if n.kind is NudgeKind.urgent_alert and isinstance(n.content, UrgentAlertContent):
                    urgent.append((day, n.content.payload.kind.value, n.plant_id))
            asked = [
                o
                for o in await tasks.open_all()
                if o.origin is TaskOrigin.calibration and o.due_on == day
            ]
            most_calibration = max(most_calibration, len(asked))
            assert len(asked) <= DEFAULTS.calibration_checks_per_day, (day, len(asked))
            # the members answer what is asked: the critical plants are still moist, the rest are dry
            await answer_open(h, day, not_ready=critical)
            await answer_open(
                h, day, only={TaskKind.water}
            )  # the must-do waterings a dry reading opened
        assert first_message is not None and isinstance(first_message.content, CareMessageContent)
        content = first_message.content
        # the first care message links to the soil walk instead of listing the 25 first checks
        assert first_message.local_date == DAY1 + timedelta(days=1)
        assert sum(len(link.plant_ids) for link in content.soil_walks) == 25
        listed = [i for g in (*content.trouble, *content.rooms) for i in g.items]
        assert not [
            i for i in listed if i.origin is TaskOrigin.first_check and i.plant_id not in critical
        ]
        assert {
            i.plant_id for i in listed if i.kind is TaskKind.check
        } == critical  # the five stay listed
        assert len(first_texts) == 2
        for first_text in first_texts:
            assert "Check soil: 25 plants in Living room" in first_text
            assert first_text.count("check the soil") <= 5
        assert most_calibration > 0, (
            "no calibration check was ever asked: the cap was not exercised"
        )
        assert all(
            kind in {"overdue_trouble", "frost", "heat", "gust", "pests_nearby"}
            for _, kind, _ in urgent
        )
        print("URGENT ALERTS", urgent, "MOST CALIBRATION CHECKS", most_calibration)
        h.assert_private_only()
        print_traffic(h, "test_i_onboarding_thirty_plants_with_five_critical")

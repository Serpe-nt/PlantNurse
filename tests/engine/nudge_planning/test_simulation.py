"""Simulated households over days and weeks (acceptance: onboarding, a healthy month)."""

from __future__ import annotations

from datetime import date

from plantnurse.domain.ai import DecisionProposal
from plantnurse.domain.engine import EvaluationState
from plantnurse.domain.enums import DecisionAction
from plantnurse.domain.nudges import CareMessageContent
from tests.engine.conftest import proposal
from tests.engine.nudge_planning.conftest import NudgeWorld
from tests.engine.nudge_planning.support import (
    answer_today,
    care_days_and_counts,
    days_from,
    household,
)
from tests.engine.support import past_calibration

START = date(2026, 12, 1)


async def test_onboarding_thirty_plants_five_critical_for_fourteen_days(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plants, rooms = await household(nw, 30, critical=5)
    critical = set(plants[:5])
    first_message = None
    for step, day in enumerate(days_from(START, 14)):
        await nw.day_at(
            day, 8
        )  # one pass a day: the 06:00 jobs are caught up, the message goes out
        if first_message is None:
            first_message = await nw.care_message(day)
        await answer_today(nw, step, chores=False)  # checks and waterings: the fixture's readings
    _, per_member = await care_days_and_counts(nw)
    assert per_member and max(per_member.values()) == 1  # never more than one a day, for anyone
    assert first_message is not None
    content = first_message.content
    assert isinstance(content, CareMessageContent)
    in_trouble = {int(i.plant_id) for g in content.trouble for i in g.items}
    assert {int(p) for p in critical} <= in_trouble
    walked = [int(p) for link in content.soil_walks for p in link.plant_ids]
    assert len(walked) == 25 and {r for link in content.soil_walks for r in [link.room_id]} == set(
        rooms
    )
    assert not critical & {p for p in walked}


async def test_a_healthy_twenty_plant_household_has_three_to_ten_care_days_in_a_month(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    w = nw.w

    def reply(state: EvaluationState) -> DecisionProposal:
        ready = state.estimate.ready_on
        due = 0 if ready is None else max(0, (ready - state.local_date).days)
        # plants differ in pot and light, so their next waterings are spread over a few days
        due += int(state.plant_id) % 5
        return proposal(state, action=DecisionAction.water, due_in_days=due, review_in_days=7)

    w.advisor.reply = reply
    for _ in range(20):
        await past_calibration(w)
    care_days: list[date] = []
    for step, day in enumerate(days_from(START, 30)):
        await nw.day_at(day, 8)
        if await nw.care_message(day) is not None:
            care_days.append(day)
            await answer_today(nw, step)  # everything in the message is watered
    released, per_member = await care_days_and_counts(nw)
    assert 3 <= len(released) <= 10, sorted(released)
    assert set(released) == set(care_days) and max(per_member.values()) == 1

"""QA8 batch 2: refill wording (en), escalation failure isolation, an urgent alert planned in quiet hours
reaching a member who turns urgent alerts on, and a send that races a member's removal
(i18n.md, nudges.md 1.3, 5 and 7.8)."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest

from plantnurse.domain.enums import (
    DeliveryReason,
    DeliveryState,
    GrowingMedium,
    Language,
    NudgeKind,
    NudgeState,
    TaskKind,
)
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.nudges import (
    AdminNoticeContent,
    DeliverySent,
    NewNudge,
    PageSent,
    SystemProblemPayload,
)
from plantnurse.engine.guards import wording
from plantnurse.engine.nudge_planning import constants as k
from plantnurse.engine.nudge_planning.planner import Planner
from plantnurse.engine.nudge_planning.store import NudgeStoreImpl
from tests.engine.nudge_planning import conftest as nudge_conftest
from tests.engine.nudge_planning.conftest import NudgeWorld
from tests.engine.nudge_planning.test_alerts import TUESDAY, WEDNESDAY, pests
from tests.engine.support import past_calibration


def _est(ready_on: date) -> Any:
    return SimpleNamespace(ready_on=ready_on)


nudge_world = nudge_conftest.nudge_world  # the fixture of the nudge-planning world


@pytest.mark.parametrize("lang", [Language.en, Language.uk])
def test_a_refill_estimate_says_to_top_up_the_water_not_that_it_is_ready(lang: Language) -> None:
    res = GrowingMedium.clay_pebbles_reservoir
    today = date(2026, 12, 1)
    texts = [
        wording.estimate_evidence(_est(day), lang, medium=res, today=today)
        for day in (date(2026, 12, 20), date(2026, 11, 11))
    ]
    assert all(t is not None for t in texts)
    for t in texts:
        assert t is not None
        assert (
            ("top up the water" in t.summary) if lang is Language.en else ("доливати" in t.summary)
        )
        assert "ready" not in t.summary


class FailingFirstUrgent:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def raise_alert(self, key: str, kind: object, plant_ids: object, payload: object) -> None:
        self.calls.append(key)
        if len(self.calls) == 1:
            raise RuntimeError("database error mid-transaction")


async def test_one_failed_overdue_alert_does_not_stop_the_next(nudge_world: NudgeWorld) -> None:
    c = nudge_world.w.container
    plant = SimpleNamespace(id=PlantId(1), status=sorted(k.TROUBLE_STATUSES, key=str)[0])
    occs = [
        SimpleNamespace(
            id=OccurrenceId(i),
            plant_id=PlantId(1),
            kind=TaskKind.water,
            original_latest_on=date(2020, 1, 1),
        )
        for i in (1, 2)
    ]
    urgent = FailingFirstUrgent()
    p = Planner(c, NudgeStoreImpl(c), urgent, None)  # type: ignore[arg-type]

    async def plants() -> dict[PlantId, Any]:
        return {PlantId(1): plant}

    async def open_items(_: object) -> list[Any]:
        return occs

    p._plants = plants  # type: ignore[method-assign]
    p._open_items = open_items  # type: ignore[method-assign, assignment]
    await p.escalate(nudge_world.clock.now())
    assert len(urgent.calls) == 2, urgent.calls


async def test_an_alert_planned_for_the_morning_reaches_a_member_who_turns_alerts_on(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    admin, anna = await nw.members()
    plant, other = await past_calibration(nw.w), await past_calibration(nw.w)
    await nw.switches(anna, care=True, urgent=False)
    nw.at(23)
    await pests(nw, plant, other)
    await nw.switches(
        anna, care=True, urgent=True
    )  # still inside quiet hours: the alert is planned
    alert = (await nw.nudges(NudgeKind.urgent_alert))[0]
    assert alert.state is NudgeState.planned
    assert {d.member_id for d in await nw.store.deliveries(alert.id)} == {admin, anna}
    await nw.set_clock_time(7, day=WEDNESDAY)
    assert [d.member_id for n, d in nw.sink.handed if n.kind is NudgeKind.urgent_alert] == [
        admin,
        anna,
    ]
    # once released, a later switch adds nothing (no copy after release)
    await nw.switches(anna, care=True, urgent=False)
    await nw.switches(anna, care=True, urgent=True)
    await nw.settle()
    assert len([1 for n, _ in nw.sink.handed if n.kind is NudgeKind.urgent_alert]) == 2
    assert TUESDAY < WEDNESDAY


async def test_a_removal_during_a_send_still_records_the_pages_that_went_out(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    _, anna = await nw.members()
    store = nw.store
    now = nw.clock.now()
    n = await store.create(
        NewNudge(
            kind=NudgeKind.admin_notice,
            local_date=now.date(),
            idempotency_key="admin_notice:qa8_race",
            plant_id=None,
            content=AdminNoticeContent(
                key="qa8_race", payload=SystemProblemPayload(code="job_failed"), raised_at=now
            ),
            release_at=now,
            recipients=(anna,),
        )
    )
    await store.release(n.id)
    d = next(x.delivery for x in await store.due_deliveries(now) if x.delivery.member_id == anna)
    await store.begin_attempt(d.id)  # the sink is sending
    assert await store.skip_member(anna) == (d.id,)  # the member is removed meanwhile
    out = await store.record_outcome(
        d.id,
        DeliverySent(pages=(PageSent(page_no=1, chat_id=111, message_id=222, occurrence_ids=()),)),
    )
    assert out.state is DeliveryState.skipped and out.reason is DeliveryReason.not_member
    assert [(p.page_no, p.message_id) for p in await store.pages(n.id)] == [(1, 222)]

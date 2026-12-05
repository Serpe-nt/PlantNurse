"""Scenario M: pests (C13)."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date, timedelta

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.enums import (
    CareKind,
    DiagnosisAction,
    HeightPreset,
    IssueKey,
    NudgeKind,
    PestPhase,
    PestType,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    UrgentAlertKind,
)
from plantnurse.domain.ids import RoomId
from plantnurse.domain.nudges import CareMessageContent, UrgentAlertContent
from plantnurse.domain.services import (
    DiagnosisActionItem,
    DiagnosisCause,
    DiagnosisContent,
    Occurrence,
    PlacementInput,
)
from tests.e2e.care_nudges.helpers_2 import (
    finish,
    jump_to,
    nudges,
    open_items,
    page_with,
    pid,
    sent_on,
    show_traffic,
    world,
)
from tests.e2e.harness import Harness

Factory = Callable[..., AbstractAsyncContextManager[Harness]]
MITES = DiagnosisContent(
    summary="Fine webbing under the leaves: spider mites.",
    causes=(
        DiagnosisCause(issue=IssueKey.pests, label="Spider mites", evidence="Webbing, stippling"),
    ),
    actions=(
        DiagnosisActionItem(
            action=DiagnosisAction.isolate, wording="Keep it apart from other plants."
        ),
    ),
    do_not=("Do not mist it.",),
    issue_key=IssueKey.pests,
    pest_type=PestType.spider_mites,
    risks_noticed=(),
    suggested_status=None,
    follow_up=None,
    staged_plan=None,
)


async def place(h: Harness, key: str, room: str, x: float, y: float, preset: HeightPreset) -> None:
    await h.services.inventory.place(
        await h.admin_actor(),
        pid(h, key),
        PlacementInput(room_id=RoomId(h.ids[room]), x_m=x, y_m=y, height_preset=preset),
    )


async def pest_items(h: Harness, key: str, kind: TaskKind) -> list[Occurrence]:
    return [o for o in await open_items(h, key, kind) if o.origin is TaskOrigin.pest_protocol]


async def test_spider_mites_protocol_inspections_and_watch(e2e_factory: Factory) -> None:
    async with world(
        e2e_factory, ["fern", "unknown_plant", "aloe", "calathea", "tradescantia_water"]
    ) as h:
        advisor = h.container.get(CareAdvisor)
        fern, unknown, aloe, calathea, tradescantia = (
            pid(h, k) for k in ("fern", "unknown_plant", "aloe", "calathea", "tradescantia_water")
        )
        # the layout of the bedroom, as of Tue 1 Dec: the fern on a shelf at (1.0, 3.0)
        await place(h, "unknown_plant", "bedroom", 1.5, 3.0, HeightPreset.table)  # 0.5 m from it
        await place(
            h, "aloe", "bedroom", 2.5, 3.0, HeightPreset.shelf
        )  # the same shelf height, 1.5 m
        await place(h, "calathea", "bedroom", 1.4, 3.0, HeightPreset.table)  # shares the spot ...
        await jump_to(h, h.local(date(2026, 12, 3), 8, 0))
        await place(h, "calathea", "living_room", 1.2, 3.2, HeightPreset.table)  # ... and leaves
        # the plant new to the home has its two-week watch from the start: a pest check at +7 days
        (watch,) = await pest_items(h, "unknown_plant", TaskKind.pest_check)
        assert watch.due_on == date(2026, 11, 28) + timedelta(days=7)

        # Fri 4 Dec: the AI diagnoses spider mites on the fern (it acts as the system actor)
        await jump_to(h, h.local(date(2026, 12, 4), 7, 30))
        await h.services.health.record_diagnosis(SYSTEM, fern, MITES, analysis_id=None)
        await h.settle()
        view = await advisor.active_pest_protocol(fern)
        assert view is not None and view.pest_type is PestType.spider_mites
        assert (view.phase, view.rounds_total, view.rounds_done) == (PestPhase.rounds, 3, 0)
        assert "apart from other plants" in view.text  # isolation advice
        (isolate,) = await pest_items(h, "fern", TaskKind.isolate)
        assert isolate.due_on == date(2026, 12, 4)
        # inspections: everyone within 1 m, on the same shelf, or who shared the spot in the last two weeks
        inspected = {
            k
            for k in ("unknown_plant", "aloe", "calathea", "tradescantia_water")
            if await pest_items(h, k, TaskKind.pest_inspection)
        }
        assert inspected == {"unknown_plant", "aloe", "calathea"}, "the far plant is left alone"

        # round 1 travels in the next care message (due Fri 4 Dec, last day Sat 5 Dec)
        (round1,) = await pest_items(h, "fern", TaskKind.pest_treatment)
        assert round1.due_on == date(2026, 12, 4) and round1.latest_on == date(2026, 12, 5)
        await jump_to(h, h.local(date(2026, 12, 5), 5, 59))
        await h.advance_to(h.local(date(2026, 12, 5), 8, 5))
        (message,) = await nudges(h, NudgeKind.care_message, date(2026, 12, 5))
        content = message.content
        assert isinstance(content, CareMessageContent)
        held = {i.occurrence_id for g in (*content.trouble, *content.rooms) for i in g.items}
        assert round1.id in held and isolate.id in held
        page = await page_with(h, h.anna, date(2026, 12, 5), "Fern", "treat pests")
        await h.anna.tap_item(page, "Fern", "treat pests")
        await h.anna.tap(page, "Done")
        entries = [
            e for e in await h.care_rows("fern", CareKind.pest_treatment) if e.voided_at is None
        ]
        assert len(entries) == 1 and entries[0].member_id == h.ids["anna"]
        done1 = h.clock.now()

        # inspections: nothing found on two plants; a finding on the third raises an urgent alert
        for key in ("unknown_plant", "aloe"):
            (inspection,) = await pest_items(h, key, TaskKind.pest_inspection)
            await finish(h, h.alex, inspection.id, TaskResponse.nothing_found, key="clean")
        # (a logged pest check also answers the plant's open watch check: the second one is made at +14 days)
        (second_watch,) = await pest_items(h, "unknown_plant", TaskKind.pest_check)
        assert second_watch.id != watch.id and second_watch.due_on == date(
            2026, 11, 28
        ) + timedelta(days=14)
        (inspection,) = await pest_items(h, "calathea", TaskKind.pest_inspection)
        await finish(h, h.alex, inspection.id, TaskResponse.found_something, key="found")
        await h.advance_by(timedelta(minutes=1))  # the release job's next tick
        (alert,) = await nudges(h, NudgeKind.urgent_alert, date(2026, 12, 5))
        assert isinstance(alert.content, UrgentAlertContent)
        assert alert.content.payload.kind is UrgentAlertKind.pests_nearby
        assert alert.content.plant_ids == (calathea, fern)
        assert set(await sent_on(h, NudgeKind.urgent_alert, date(2026, 12, 5))) == {
            h.alex.telegram_id,
            h.anna.telegram_id,
        }
        assert await advisor.active_pest_protocol(calathea) is not None  # its own protocol starts

        # rounds 2 and 3: 5 to 7 days apart, each due on its day or one day late
        rounds = [done1]
        for n in (2, 3):
            (nxt,) = await pest_items(h, "fern", TaskKind.pest_treatment)
            gap = (nxt.due_on - rounds[-1].astimezone(h.local(0).tzinfo).date()).days
            assert 5 <= gap <= 7 and nxt.latest_on == nxt.due_on + timedelta(days=1), n
            # round 2 is done on its day, round 3 one day late
            at = h.local(nxt.due_on if n == 2 else nxt.due_on + timedelta(days=1), 9, 0)
            await jump_to(h, at)
            await finish(h, h.alex, nxt.id, TaskResponse.done, key=f"round{n}")
            rounds.append(h.clock.now())
        view = await advisor.active_pest_protocol(fern)
        assert view is not None and view.phase is PestPhase.inspections and view.rounds_done == 3
        last = rounds[-1].astimezone(h.local(0).tzinfo).date()

        # the protocol ends only after two clean inspections, at about +7 and +21 days
        own = [  # (the calathea's own protocol asks the fern to be inspected too: those carry a source plant)
            o
            for o in await pest_items(h, "fern", TaskKind.pest_inspection)
            if not (o.payload or {}).get("source_plant_id")
        ]
        first, second = sorted(own, key=lambda o: o.due_on)
        assert first.due_on == last + timedelta(days=7)
        assert second.due_on == last + timedelta(days=21)
        await jump_to(h, h.local(first.due_on, 9, 0))
        await finish(h, h.alex, first.id, TaskResponse.nothing_found, key="own1")
        view = await advisor.active_pest_protocol(fern)
        assert view is not None and view.clean_inspections == 1, (
            "one clean inspection is not the end"
        )
        await jump_to(h, h.local(second.due_on, 9, 0))
        await finish(h, h.alex, second.id, TaskResponse.nothing_found, key="own2")
        assert await advisor.active_pest_protocol(fern) is None
        assert not await pest_items(h, "fern", TaskKind.pest_treatment)
        assert not [
            o
            for o in await pest_items(h, "fern", TaskKind.pest_inspection)
            if o.id in (first.id, second.id)
        ]
        assert tradescantia and aloe and unknown
        h.assert_private_only()
        await show_traffic(h, "m_pests")

"""Conformance suites of the nudge protocols (nudges.md section 10, T03).

NudgeStoreConformance, UrgentAlertsConformance, AdminNoticesConformance, NudgeSinkConformance.

The suites use the canonical household (arrange.ids), a ManualClock in Europe/Berlin and default
settings. NudgeArrange is what a subject provides: switches, occurrences, the event log, the
MessageMap and the transport script.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, timedelta
from typing import Any, Protocol, cast

import pytest

from plantnurse.config import DEFAULTS
from plantnurse.domain.actor import STRANGER, SYSTEM, Actor
from plantnurse.domain.enums import (
    AdminNoticeKind,
    DeliveryReason,
    DeliveryState,
    NudgeKind,
    NudgeState,
    PlantStatus,
    TaskKind,
    TaskOrigin,
    UrgentAlertKind,
)
from plantnurse.domain.errors import Conflict, NotFound, PermissionDenied, Refused, ValidationFailed
from plantnurse.domain.ids import DeliveryId, MemberId, NudgeId, OccurrenceId, PlantId
from plantnurse.domain.nudges import (
    AdminNoticeContent,
    AdminNotices,
    CareItem,
    CareMessageContent,
    ClaimQuestionContent,
    Delivery,
    DeliveryFailed,
    DeliverySent,
    DeliveryUncertain,
    EveningReminderContent,
    FrostPayload,
    GustPayload,
    HeatPayload,
    NewNudge,
    NoRecipientPayload,
    Nudge,
    NudgeContent,
    NudgePage,
    NudgeSink,
    NudgeStore,
    OverdueTroublePayload,
    PageSent,
    PestsNearbyPayload,
    QuietWeekContent,
    RoomGroup,
    SoilWalkLink,
    SpendThresholdPayload,
    SystemProblemPayload,
    UrgentAlertContent,
    UrgentAlerts,
)
from tests.contracts.engine import local
from tests.contracts.subject import Subject
from tests.fakes import factories

HOUR = timedelta(hours=1)
DAY = date(2026, 12, 1)


class NudgeArrange(Protocol):
    ids: Mapping[str, int]
    store: NudgeStore

    def member_id(self, key: str) -> MemberId: ...
    def plant_id(self, key: str) -> PlantId: ...
    async def actor(self, key: str) -> Actor: ...
    async def set_switches(
        self, member_key: str, *, care_messages: bool, urgent_alerts: bool
    ) -> None: ...
    async def occurrence(self, plant_key: str, kind: TaskKind = TaskKind.water) -> OccurrenceId: ...
    async def events(self, event_type: str) -> list[Any]: ...
    async def mapped_plant(self, chat_id: int, message_id: int) -> PlantId | None: ...
    async def telegram_id(self, member_key: str) -> int: ...
    def script_timeout(self) -> None: ...
    def script_forbidden(self) -> None: ...
    def transport_sends(self) -> int: ...
    def ai_calls(self) -> int: ...


def arrange_of(subject: Subject[Any]) -> NudgeArrange:
    return cast(NudgeArrange, subject.arrange)


def item(
    arr: NudgeArrange,
    occ: OccurrenceId,
    plant_key: str,
    room_key: str,
    *,
    kind: TaskKind = TaskKind.water,
) -> CareItem:
    return CareItem(
        occurrence_id=occ,
        plant_id=arr.plant_id(plant_key),
        room_id=cast(Any, arr.ids[room_key]),
        kind=kind,
        origin=TaskOrigin.decision,
        must_do=False,
        alert=False,
        care_state_revision=0,
    )


async def care_content(
    arr: NudgeArrange, on: date = DAY
) -> tuple[CareMessageContent, list[OccurrenceId]]:
    """A care message with items in two rooms, a trouble section, a soil-walk link and a photo request."""
    water_a = await arr.occurrence("monstera")
    water_b = await arr.occurrence("sansevieria")
    water_c = await arr.occurrence("fern")
    trouble = await arr.occurrence("calathea")
    first_a = await arr.occurrence("pothos_reservoir", TaskKind.check)
    first_b = await arr.occurrence("orchid", TaskKind.check)
    photo = await arr.occurrence("aloe", TaskKind.photo_request)
    content = CareMessageContent(
        local_date=on,
        weather=None,
        trouble=(
            RoomGroup(
                room_id=cast(Any, arr.ids["living_room"]),
                items=(item(arr, trouble, "calathea", "living_room"),),
            ),
        ),
        rooms=(
            RoomGroup(
                room_id=cast(Any, arr.ids["living_room"]),
                items=(
                    item(arr, water_a, "monstera", "living_room"),
                    item(arr, water_b, "sansevieria", "living_room"),
                ),
            ),
            RoomGroup(
                room_id=cast(Any, arr.ids["bedroom"]),
                items=(item(arr, water_c, "fern", "bedroom"),),
            ),
        ),
        soil_walks=(
            SoilWalkLink(
                room_id=cast(Any, arr.ids["living_room"]),
                occurrence_ids=(first_a, first_b),
                plant_ids=(arr.plant_id("pothos_reservoir"), arr.plant_id("orchid")),
            ),
        ),
        photo_requests=(item(arr, photo, "aloe", "bedroom", kind=TaskKind.photo_request),),
    )
    return content, [trouble, water_a, water_b, water_c, first_a, first_b, photo]


def frost(at: datetime) -> FrostPayload:
    return FrostPayload(forecast_min_c=-2.0, species_min_c=None, first_cold_hour=at + HOUR)


class NudgeStoreConformance:
    """NudgeStore rules 1 to 19."""

    async def _new(
        self,
        subject: Subject[NudgeStore],
        *,
        key: str = "k1",
        kind: NudgeKind = NudgeKind.care_message,
        content: NudgeContent | None = None,
        release_in: timedelta = HOUR,
        recipients: tuple[str, ...] = ("alex", "anna"),
        plant_key: str | None = None,
    ) -> Nudge:
        arr = arrange_of(subject)
        body = content if content is not None else CareMessageContent(local_date=DAY, weather=None)
        return await subject.impl.create(
            NewNudge(
                kind=kind,
                local_date=DAY,
                idempotency_key=key,
                plant_id=arr.plant_id(plant_key) if plant_key else None,
                content=body,
                release_at=subject.clock.now() + release_in,
                recipients=tuple(arr.member_id(r) for r in recipients),
            )
        )

    def _alert(
        self, arr: NudgeArrange, subject: Subject[Any], key: str = "frost:1"
    ) -> UrgentAlertContent:
        now = subject.clock.now()
        return UrgentAlertContent(
            key=key, plant_ids=(arr.plant_id("basil"),), payload=frost(now), raised_at=now
        )

    async def _released(self, subject: Subject[NudgeStore], **kwargs: Any) -> Nudge:
        nudge = await self._new(subject, **kwargs)
        return await subject.impl.release(nudge.id)

    async def _in_flight(self, subject: Subject[NudgeStore], nudge: Nudge) -> Delivery:
        delivery = (await subject.impl.deliveries(nudge.id))[0]
        return await subject.impl.begin_attempt(delivery.id)

    # 1
    async def test_create_makes_one_pending_delivery_per_recipient(
        self, subject: Subject[NudgeStore]
    ) -> None:
        arr = arrange_of(subject)
        nudge = await self._new(subject)
        assert nudge.state is NudgeState.planned
        deliveries = await subject.impl.deliveries(nudge.id)
        assert [d.member_id for d in deliveries] == [arr.member_id("alex"), arr.member_id("anna")]
        assert all(
            d.state is DeliveryState.pending and d.attempts == 0 and d.pages == ()
            for d in deliveries
        )

    async def test_same_key_returns_the_first_nudge_and_adds_nothing(
        self, subject: Subject[NudgeStore]
    ) -> None:
        first = await self._new(subject, recipients=("alex",))
        again = await self._new(
            subject,
            release_in=3 * HOUR,
            recipients=("anna",),
            content=CareMessageContent(local_date=DAY + timedelta(days=1), weather=None),
        )
        assert again == first
        assert len(await subject.impl.deliveries(first.id)) == 1

    # 2
    async def test_content_of_every_kind_round_trips(self, subject: Subject[NudgeStore]) -> None:
        arr = arrange_of(subject)
        now = subject.clock.now()
        care, occs = await care_content(arr)
        reminder = EveningReminderContent(local_date=DAY, rooms=care.rooms)
        plant = arr.plant_id("basil")
        contents: list[tuple[NudgeContent, str | None]] = [
            (care, None),
            (reminder, None),
            (self._alert(arr, subject), "basil"),
            (
                UrgentAlertContent(
                    key="heat",
                    plant_ids=(plant,),
                    payload=HeatPayload(max_temp_c=35.0, first_hour=now),
                    raised_at=now,
                ),
                "basil",
            ),
            (
                UrgentAlertContent(
                    key="gust",
                    plant_ids=(plant,),
                    payload=GustPayload(max_gust_ms=20.0, first_hour=now),
                    raised_at=now,
                ),
                "basil",
            ),
            (
                UrgentAlertContent(
                    key="od",
                    plant_ids=(plant,),
                    raised_at=now,
                    payload=OverdueTroublePayload(
                        occurrence_id=occs[0],
                        task_kind=TaskKind.water,
                        original_latest_on=DAY,
                        status=PlantStatus.critical,
                    ),
                ),
                "basil",
            ),
            (
                UrgentAlertContent(
                    key="pn",
                    plant_ids=(plant, arr.plant_id("monstera")),
                    raised_at=now,
                    payload=PestsNearbyPayload(
                        pest_type=None, source_plant_id=arr.plant_id("monstera"), occurrence_id=None
                    ),
                ),
                "basil",
            ),
            (
                QuietWeekContent(
                    local_date=DAY, next_care_day=DAY + timedelta(days=3), plant_count=6
                ),
                None,
            ),
            (
                ClaimQuestionContent(
                    occurrence_id=occs[1],
                    plant_id=arr.plant_id("monstera"),
                    member_id=arr.member_id("anna"),
                    task_kind=TaskKind.water,
                    claimed_at=now - 3 * HOUR,
                    expired_at=now - HOUR,
                ),
                "monstera",
            ),
            (
                AdminNoticeContent(
                    key="s",
                    raised_at=now,
                    payload=SpendThresholdPayload(month="2026-12", threshold_usd=10, spend_usd=11),
                ),
                None,
            ),
            (
                AdminNoticeContent(
                    key="n",
                    raised_at=now,
                    payload=NoRecipientPayload(
                        occurrence_id=occs[1],
                        plant_id=arr.plant_id("monstera"),
                        task_kind=TaskKind.water,
                        since=now,
                    ),
                ),
                None,
            ),
            (
                AdminNoticeContent(
                    key="p",
                    raised_at=now,
                    payload=SystemProblemPayload(code="job_failed", subject="x"),
                ),
                None,
            ),
        ]
        for n, (content, plant_key) in enumerate(contents):
            created = await self._new(
                subject, key=f"round:{n}", kind=content.kind, content=content, plant_key=plant_key
            )
            assert (await subject.impl.get(created.id)).content == content

    # 3
    async def test_create_validation_errors(self, subject: Subject[NudgeStore]) -> None:
        arr = arrange_of(subject)
        content = CareMessageContent(local_date=DAY, weather=None)
        base = NewNudge(
            kind=NudgeKind.care_message,
            local_date=DAY,
            idempotency_key="v",
            plant_id=None,
            content=content,
            release_at=subject.clock.now(),
            recipients=(arr.member_id("alex"),),
        )
        with pytest.raises(ValidationFailed) as bad_key:
            await subject.impl.create(base.model_copy(update={"idempotency_key": "not a key!"}))
        assert (bad_key.value.field, bad_key.value.reason) == ("idempotency_key", "format")
        with pytest.raises(ValidationFailed) as mismatch:
            await subject.impl.create(base.model_copy(update={"kind": NudgeKind.quiet_week_note}))
        assert (mismatch.value.field, mismatch.value.reason) == ("content", "kind_mismatch")
        with pytest.raises(ValidationFailed) as dup:
            await subject.impl.create(
                base.model_copy(
                    update={"recipients": (arr.member_id("alex"), arr.member_id("alex"))}
                )
            )
        assert (dup.value.field, dup.value.reason) == ("recipients", "duplicate")
        with pytest.raises(NotFound):
            await subject.impl.create(base.model_copy(update={"plant_id": PlantId(99999)}))
        with pytest.raises(NotFound):
            await subject.impl.create(base.model_copy(update={"recipients": (MemberId(99999),)}))
        with pytest.raises(NotFound):
            await subject.impl.get(NudgeId(99999))
        for call in (subject.impl.deliveries, subject.impl.pages, subject.impl.release):
            with pytest.raises(NotFound):
                await call(NudgeId(99999))
        with pytest.raises(NotFound):
            await subject.impl.cancel(NudgeId(99999), DeliveryReason.cut_off)

    # 4
    async def test_revise_replaces_content_and_adds_recipients(
        self, subject: Subject[NudgeStore]
    ) -> None:
        arr = arrange_of(subject)
        nudge = await self._new(subject, recipients=("alex",))
        later = subject.clock.now() + 5 * HOUR
        revised = await subject.impl.revise(
            nudge.id,
            content=CareMessageContent(
                local_date=DAY, weather=None, report_month="2026-11", report_line="ready"
            ),
            release_at=later,
            recipients=(arr.member_id("alex"), arr.member_id("anna")),
        )
        assert revised.release_at == later
        assert (
            isinstance(revised.content, CareMessageContent)
            and revised.content.report_month == "2026-11"
        )
        assert len(await subject.impl.deliveries(nudge.id)) == 2
        again = await subject.impl.revise(
            nudge.id, content=revised.content, release_at=later, recipients=(arr.member_id("anna"),)
        )
        assert (
            len(await subject.impl.deliveries(again.id)) == 2
        )  # existing deliveries are never removed

    async def test_revise_after_release_or_cancel_conflicts(
        self, subject: Subject[NudgeStore]
    ) -> None:
        arr = arrange_of(subject)
        released = await self._released(subject, key="r")
        cancelled = await self._new(subject, key="c")
        await subject.impl.cancel(cancelled.id, DeliveryReason.nothing_open)
        for nudge in (released, cancelled):
            with pytest.raises(Conflict) as err:
                await subject.impl.revise(
                    nudge.id,
                    content=nudge.content,
                    release_at=nudge.release_at,
                    recipients=(arr.member_id("alex"),),
                )
            assert err.value.reason == "not_planned"

    # 5
    async def test_due_nudges_at_the_release_time_and_not_before(
        self, subject: Subject[NudgeStore]
    ) -> None:
        nudge = await self._new(subject, release_in=HOUR)
        at = nudge.release_at
        assert await subject.impl.due_nudges(at - timedelta(seconds=1)) == ()
        assert [n.id for n in await subject.impl.due_nudges(at)] == [nudge.id]
        await subject.impl.release(nudge.id)
        assert await subject.impl.due_nudges(at) == ()

    # 6
    async def test_release_emits_once_and_refuses_a_cancelled_nudge(
        self, subject: Subject[NudgeStore]
    ) -> None:
        arr = arrange_of(subject)
        nudge = await self._new(subject)
        released = await subject.impl.release(nudge.id)
        assert released.state is NudgeState.released
        assert await subject.impl.release(nudge.id) == released
        assert len(await arr.events("nudge_released")) == 1
        other = await self._new(subject, key="other")
        await subject.impl.cancel(other.id, DeliveryReason.switch_off)
        with pytest.raises(Conflict) as err:
            await subject.impl.release(other.id)
        assert err.value.reason == "cancelled"

    # 7
    async def test_cancel_skips_pending_deliveries_and_keeps_the_key(
        self, subject: Subject[NudgeStore]
    ) -> None:
        nudge = await self._new(subject)
        cancelled = await subject.impl.cancel(nudge.id, DeliveryReason.cut_off)
        assert (
            cancelled.state is NudgeState.cancelled
            and cancelled.cancel_reason is DeliveryReason.cut_off
        )
        assert await subject.impl.cancel(nudge.id, DeliveryReason.switch_off) == cancelled
        deliveries = await subject.impl.deliveries(nudge.id)
        assert all(
            d.state is DeliveryState.skipped and d.reason is DeliveryReason.cut_off
            for d in deliveries
        )
        assert (await self._new(subject)).id == nudge.id  # a cancelled key is never reused
        released = await self._released(subject, key="rel")
        with pytest.raises(Conflict) as err:
            await subject.impl.cancel(released.id, DeliveryReason.cut_off)
        assert err.value.reason == "released"

    # 8, 9
    async def test_due_deliveries_and_the_retry_rule(self, subject: Subject[NudgeStore]) -> None:
        now = subject.clock.now()
        planned = await self._new(subject, key="planned")
        assert (
            await subject.impl.due_deliveries(now + 9 * HOUR) == ()
        )  # not released: nothing is due
        nudge = await self._released(subject, recipients=("alex",))
        due = await subject.impl.due_deliveries(now)
        assert [d.nudge.id for d in due] == [nudge.id] and due[
            0
        ].delivery.state is DeliveryState.pending
        assert planned.state is NudgeState.planned
        started = await subject.impl.begin_attempt(due[0].delivery.id)
        assert started.state is DeliveryState.uncertain and started.attempts == 1
        assert started.last_attempt_at is not None
        recorded = await subject.impl.record_outcome(started.id, DeliveryUncertain())
        assert recorded.state is DeliveryState.uncertain
        delay = DEFAULTS.nudge_retry_delay
        assert (
            await subject.impl.due_deliveries(
                started.last_attempt_at + delay - timedelta(seconds=1)
            )
            == ()
        )
        retry = await subject.impl.due_deliveries(started.last_attempt_at + delay)
        assert [d.delivery.id for d in retry] == [started.id]
        second = await subject.impl.begin_attempt(started.id)
        assert second.attempts == 2
        assert await subject.impl.due_deliveries(started.last_attempt_at + 10 * delay) == ()

    async def test_a_third_attempt_is_refused(self, subject: Subject[NudgeStore]) -> None:
        nudge = await self._released(subject, recipients=("alex",))
        delivery = (await subject.impl.deliveries(nudge.id))[0]
        await subject.impl.begin_attempt(delivery.id)
        await subject.impl.begin_attempt(delivery.id)
        with pytest.raises(Conflict) as err:
            await subject.impl.begin_attempt(delivery.id)
        assert err.value.reason == "not_due"

    async def test_a_crash_after_begin_attempt_leaves_one_retry(
        self, subject: Subject[NudgeStore]
    ) -> None:
        nudge = await self._released(subject, recipients=("alex",))
        delivery = (await subject.impl.deliveries(nudge.id))[0]
        started = await subject.impl.begin_attempt(
            delivery.id
        )  # no outcome recorded: the process died
        assert started.last_attempt_at is not None
        assert (await subject.impl.deliveries(nudge.id))[0].state is DeliveryState.uncertain
        due = await subject.impl.due_deliveries(
            started.last_attempt_at + DEFAULTS.nudge_retry_delay
        )
        assert [d.delivery.id for d in due] == [delivery.id]

    # 10
    async def test_record_outcome_sent_failed_and_errors(
        self, subject: Subject[NudgeStore]
    ) -> None:
        arr = arrange_of(subject)
        chat = await arr.telegram_id("alex")
        nudge = await self._released(subject)
        alex, anna = await subject.impl.deliveries(nudge.id)
        with pytest.raises(Conflict) as err:
            await subject.impl.record_outcome(
                alex.id,
                DeliverySent(
                    pages=(PageSent(page_no=1, chat_id=chat, message_id=1, occurrence_ids=()),)
                ),
            )
        assert err.value.reason == "not_in_flight"
        await subject.impl.begin_attempt(alex.id)
        with pytest.raises(ValidationFailed) as empty:
            await subject.impl.record_outcome(alex.id, DeliverySent(pages=()))
        assert (empty.value.field, empty.value.reason) == ("pages", "empty")
        with pytest.raises(ValidationFailed) as notfail:
            await subject.impl.record_outcome(
                alex.id, DeliveryFailed(reason=DeliveryReason.cut_off)
            )
        assert (notfail.value.field, notfail.value.reason) == ("reason", "not_a_failure")
        page = PageSent(page_no=1, chat_id=chat, message_id=11, occurrence_ids=())
        sent = await subject.impl.record_outcome(alex.id, DeliverySent(pages=(page,)))
        assert sent.state is DeliveryState.sent and sent.sent_at == subject.clock.now()
        assert [(p.page_no, p.message_id) for p in sent.pages] == [(1, 11)]
        await subject.impl.begin_attempt(anna.id)
        failed = await subject.impl.record_outcome(
            anna.id, DeliveryFailed(reason=DeliveryReason.blocked)
        )
        assert failed.state is DeliveryState.failed and failed.reason is DeliveryReason.blocked

    async def test_a_page_recorded_twice_keeps_the_first_row(
        self, subject: Subject[NudgeStore]
    ) -> None:
        arr = arrange_of(subject)
        chat = await arr.telegram_id("alex")
        nudge = await self._released(subject, recipients=("alex",))
        delivery = (await subject.impl.deliveries(nudge.id))[0]
        await subject.impl.begin_attempt(delivery.id)
        first = PageSent(page_no=1, chat_id=chat, message_id=21, occurrence_ids=())
        await subject.impl.record_outcome(delivery.id, DeliveryUncertain(pages=(first,)))
        await subject.impl.begin_attempt(delivery.id)
        again = PageSent(page_no=1, chat_id=chat, message_id=22, occurrence_ids=())
        await subject.impl.record_outcome(delivery.id, DeliverySent(pages=(again,)))
        assert [(p.page_no, p.message_id) for p in await subject.impl.pages(nudge.id)] == [(1, 21)]

    # 11
    async def test_skip_and_skip_member(self, subject: Subject[NudgeStore]) -> None:
        arr = arrange_of(subject)
        chat = await arr.telegram_id("alex")
        sent_nudge = await self._released(subject, key="s1", recipients=("alex",))
        sent = (await subject.impl.deliveries(sent_nudge.id))[0]
        await subject.impl.begin_attempt(sent.id)
        await subject.impl.record_outcome(
            sent.id,
            DeliverySent(
                pages=(PageSent(page_no=1, chat_id=chat, message_id=31, occurrence_ids=()),)
            ),
        )
        with pytest.raises(Conflict) as err:
            await subject.impl.skip(sent.id, DeliveryReason.switch_off)
        assert err.value.reason == "final"
        a = await self._new(subject, key="a")
        b = await self._new(subject, key="b")
        pending_anna = next(
            d for d in await subject.impl.deliveries(a.id) if d.member_id == arr.member_id("anna")
        )
        waiting = next(
            d for d in await subject.impl.deliveries(b.id) if d.member_id == arr.member_id("anna")
        )
        await subject.impl.release(b.id)
        await subject.impl.begin_attempt(waiting.id)  # uncertain, awaiting its retry
        skipped = await subject.impl.skip(pending_anna.id, DeliveryReason.switch_off)
        assert (
            skipped.state is DeliveryState.skipped and skipped.reason is DeliveryReason.switch_off
        )
        assert await subject.impl.skip(pending_anna.id, DeliveryReason.cut_off) == skipped
        ids = await subject.impl.skip_member(arr.member_id("anna"))
        assert ids == (waiting.id,)
        assert (await subject.impl.deliveries(b.id))[1].reason is DeliveryReason.not_member
        assert (await subject.impl.deliveries(a.id))[
            0
        ].state is DeliveryState.pending  # alex untouched
        assert await subject.impl.skip_member(arr.member_id("anna")) == ()

    # 12
    async def test_pages_and_their_plants(self, subject: Subject[NudgeStore]) -> None:
        arr = arrange_of(subject)
        content, occs = await care_content(arr)
        nudge = await self._released(subject, content=content)
        by_member: dict[str, int] = {}
        for key in ("alex", "anna"):
            delivery = next(
                d
                for d in await subject.impl.deliveries(nudge.id)
                if d.member_id == arr.member_id(key)
            )
            chat = await arr.telegram_id(key)
            by_member[key] = chat
            await subject.impl.begin_attempt(delivery.id)
            await subject.impl.record_outcome(
                delivery.id,
                DeliverySent(
                    pages=(
                        PageSent(
                            page_no=1,
                            chat_id=chat,
                            message_id=41,
                            occurrence_ids=(occs[0], occs[1]),
                        ),
                        PageSent(
                            page_no=2,
                            chat_id=chat,
                            message_id=42,
                            occurrence_ids=(occs[4], occs[5]),
                        ),
                    )
                ),
            )
        page = await subject.impl.page_at(by_member["alex"], 41)
        assert page is not None and page.nudge_id == nudge.id and page.page_no == 1
        assert page.plant_ids == (arr.plant_id("calathea"), arr.plant_id("monstera"))
        soil = await subject.impl.page_at(by_member["alex"], 42)
        assert soil is not None and soil.plant_ids == (
            arr.plant_id("pothos_reservoir"),
            arr.plant_id("orchid"),
        )
        assert await subject.impl.page_at(by_member["alex"], 9999) is None
        found = await subject.impl.pages_for_occurrence(occs[0])
        assert [(p.member_id, p.page_no) for p in found] == [
            (arr.member_id("alex"), 1),
            (arr.member_id("anna"), 1),
        ]
        assert len(await subject.impl.pages(nudge.id)) == 4

    async def test_page_plants_of_an_urgent_alert(self, subject: Subject[NudgeStore]) -> None:
        arr = arrange_of(subject)
        chat = await arr.telegram_id("alex")
        nudge = await self._released(
            subject,
            kind=NudgeKind.urgent_alert,
            content=self._alert(arr, subject),
            plant_key="basil",
            recipients=("alex",),
        )
        delivery = (await subject.impl.deliveries(nudge.id))[0]
        await subject.impl.begin_attempt(delivery.id)
        await subject.impl.record_outcome(
            delivery.id,
            DeliverySent(
                pages=(PageSent(page_no=1, chat_id=chat, message_id=51, occurrence_ids=()),)
            ),
        )
        page = await subject.impl.page_at(chat, 51)
        assert page is not None and page.plant_ids == (arr.plant_id("basil"),)

    # 13
    async def test_nudges_on_filters_by_date_and_kind(self, subject: Subject[NudgeStore]) -> None:
        arr = arrange_of(subject)
        care = await self._new(subject, key="care")
        quiet = await self._new(
            subject,
            key="quiet",
            kind=NudgeKind.quiet_week_note,
            content=QuietWeekContent(local_date=DAY, next_care_day=None, plant_count=0),
        )
        other_day = await subject.impl.create(
            NewNudge(
                kind=NudgeKind.care_message,
                local_date=DAY + timedelta(days=1),
                idempotency_key="next",
                plant_id=None,
                content=CareMessageContent(local_date=DAY + timedelta(days=1), weather=None),
                release_at=subject.clock.now(),
                recipients=(arr.member_id("alex"),),
            )
        )
        assert [n.id for n in await subject.impl.nudges_on(DAY)] == [care.id, quiet.id]
        assert [n.id for n in await subject.impl.nudges_on(DAY, NudgeKind.quiet_week_note)] == [
            quiet.id
        ]
        assert [n.id for n in await subject.impl.nudges_on(DAY + timedelta(days=1))] == [
            other_day.id
        ]

    # 12
    async def test_released_care_messages(self, subject: Subject[NudgeStore]) -> None:
        arr = arrange_of(subject)

        async def made(
            key: str, day: date, kind: NudgeKind = NudgeKind.care_message, *, release: bool
        ) -> Nudge:
            content: NudgeContent = (
                CareMessageContent(local_date=day, weather=None)
                if kind is NudgeKind.care_message
                else QuietWeekContent(local_date=day, next_care_day=None, plant_count=0)
            )
            nudge = await subject.impl.create(
                NewNudge(
                    kind=kind,
                    local_date=day,
                    idempotency_key=key,
                    plant_id=None,
                    content=content,
                    release_at=subject.clock.now() + HOUR,
                    recipients=(arr.member_id("alex"),),
                )
            )
            return await subject.impl.release(nudge.id) if release else nudge

        def d(n: int) -> date:
            return DAY + timedelta(days=n)

        late = await made("late", d(2), release=True)  # created first: ordered by date, not by ID
        early = await made("early", d(0), release=True)
        await made("planned", d(1), release=False)  # not released
        cancelled = await made("cancelled", d(3), release=False)
        await subject.impl.cancel(cancelled.id, DeliveryReason.nothing_open)
        await made("quiet", d(1), NudgeKind.quiet_week_note, release=True)  # not a care message
        assert [n.id for n in await subject.impl.released_care_messages(d(0))] == [
            early.id,
            late.id,
        ]
        assert [n.id for n in await subject.impl.released_care_messages(d(1))] == [late.id]
        assert await subject.impl.released_care_messages(d(3)) == ()
        # one local date: by ID (rule 12), and the later date after both whatever its ID
        later = await made("later", d(6), release=True)
        tie_a = await made("tie-a", d(5), release=True)
        tie_b = await made("tie-b", d(5), release=True)
        assert [n.id for n in await subject.impl.released_care_messages(d(5))] == [
            tie_a.id,
            tie_b.id,
            later.id,
        ]

    # 14
    async def test_last_message_at(self, subject: Subject[NudgeStore]) -> None:
        arr = arrange_of(subject)
        chat = await arr.telegram_id("alex")
        assert await subject.impl.last_message_at(arr.member_id("alex")) is None
        nudge = await self._released(subject, recipients=("alex",))
        delivery = (await subject.impl.deliveries(nudge.id))[0]
        await subject.impl.begin_attempt(delivery.id)
        await subject.impl.record_outcome(delivery.id, DeliveryUncertain())
        assert await subject.impl.last_message_at(arr.member_id("alex")) is None
        subject.clock.advance(HOUR)
        await subject.impl.begin_attempt(delivery.id)
        await subject.impl.record_outcome(
            delivery.id,
            DeliverySent(
                pages=(PageSent(page_no=1, chat_id=chat, message_id=61, occurrence_ids=()),)
            ),
        )
        assert await subject.impl.last_message_at(arr.member_id("alex")) == subject.clock.now()
        assert await subject.impl.last_message_at(arr.member_id("anna")) is None

    # 15
    async def test_acknowledge(self, subject: Subject[NudgeStore]) -> None:
        arr = arrange_of(subject)
        alert = await self._new(
            subject,
            key="alert",
            kind=NudgeKind.urgent_alert,
            content=self._alert(arr, subject),
            plant_key="basil",
        )
        anna, alex = await arr.actor("anna"), await arr.actor("alex")
        acked = await subject.impl.acknowledge(alert.id, anna)
        assert (
            acked.acknowledged_by == arr.member_id("anna")
            and acked.acknowledged_at == subject.clock.now()
        )
        subject.clock.advance(HOUR)
        again = await subject.impl.acknowledge(alert.id, alex)
        assert (
            again.acknowledged_by == arr.member_id("anna")
            and again.acknowledged_at == acked.acknowledged_at
        )
        assert len(await arr.events("nudge_acknowledged")) == 1
        care = await self._new(subject, key="care")
        with pytest.raises(Refused) as not_alert:
            await subject.impl.acknowledge(care.id, alex)
        assert not_alert.value.code == "not_an_alert"
        for actor in (SYSTEM, STRANGER):
            with pytest.raises(PermissionDenied):
                await subject.impl.acknowledge(alert.id, actor)
        gone = await self._new(
            subject,
            key="gone",
            kind=NudgeKind.urgent_alert,
            content=self._alert(arr, subject, "frost:2"),
            plant_key="basil",
        )
        await subject.impl.cancel(gone.id, DeliveryReason.nothing_open)
        with pytest.raises(Refused) as cancelled:
            await subject.impl.acknowledge(gone.id, alex)
        assert cancelled.value.code == "cancelled"

    # 16
    async def test_open_alerts_window(self, subject: Subject[NudgeStore]) -> None:
        arr = arrange_of(subject)
        alert = await self._new(
            subject,
            key="a1",
            kind=NudgeKind.urgent_alert,
            content=self._alert(arr, subject),
            plant_key="basil",
        )
        other = await self._new(
            subject,
            key="a2",
            kind=NudgeKind.urgent_alert,
            content=self._alert(arr, subject, "frost:2"),
            plant_key="basil",
        )
        assert [n.id for n in await subject.impl.open_alerts(DAY)] == [alert.id, other.id]
        assert [n.id for n in await subject.impl.open_alerts(DAY + timedelta(days=2))] == [
            alert.id,
            other.id,
        ]
        assert await subject.impl.open_alerts(DAY + timedelta(days=3)) == ()
        assert await subject.impl.open_alerts(DAY, arr.plant_id("rosemary")) == ()
        assert len(await subject.impl.open_alerts(DAY, arr.plant_id("basil"))) == 2
        await subject.impl.acknowledge(alert.id, await arr.actor("alex"))
        await subject.impl.cancel(other.id, DeliveryReason.nothing_open)
        assert await subject.impl.open_alerts(DAY) == ()

    # 17
    async def test_care_days_per_week(self, subject: Subject[NudgeStore]) -> None:
        arr = arrange_of(subject)
        for n, offset in enumerate((0, 1, 8)):  # Tue 1, Wed 2 Dec and Wed 9 Dec
            day = DAY + timedelta(days=offset)
            nudge = await subject.impl.create(
                NewNudge(
                    kind=NudgeKind.care_message,
                    local_date=day,
                    idempotency_key=f"cd:{n}",
                    plant_id=None,
                    content=CareMessageContent(local_date=day, weather=None),
                    release_at=subject.clock.now(),
                    recipients=(arr.member_id("alex"),),
                )
            )
            await subject.impl.release(nudge.id)
        cancelled = await subject.impl.create(
            NewNudge(
                kind=NudgeKind.care_message,
                local_date=DAY + timedelta(days=2),
                idempotency_key="cd:x",
                plant_id=None,
                content=CareMessageContent(local_date=DAY + timedelta(days=2), weather=None),
                release_at=subject.clock.now(),
                recipients=(arr.member_id("alex"),),
            )
        )
        await subject.impl.cancel(cancelled.id, DeliveryReason.cut_off)
        weeks = await subject.impl.care_days_per_week(DAY + timedelta(days=8), 8)
        assert len(weeks) == 8
        assert [w.week_start for w in weeks][-2:] == [date(2026, 11, 30), date(2026, 12, 7)]
        assert [w.week_start for w in weeks] == sorted(w.week_start for w in weeks)
        assert all(w.week_start.weekday() == 0 for w in weeks)
        assert [w.care_days for w in weeks][-2:] == [2, 1]
        assert sum(w.care_days for w in weeks[:-2]) == 0
        for bad in (0, 53):
            with pytest.raises(ValidationFailed):
                await subject.impl.care_days_per_week(DAY, bad)


class UrgentAlertsConformance:
    async def _raise(
        self,
        subject: Subject[UrgentAlerts],
        key: str = "frost:1:2026-12-01",
        kind: UrgentAlertKind = UrgentAlertKind.frost,
        plant_keys: tuple[str, ...] = ("basil",),
    ) -> Nudge:
        arr = arrange_of(subject)
        now = subject.clock.now()
        payload: Any
        if kind is UrgentAlertKind.frost:
            payload = frost(now)
        elif kind is UrgentAlertKind.pests_nearby:
            payload = PestsNearbyPayload(
                pest_type=None, source_plant_id=arr.plant_id("monstera"), occurrence_id=None
            )
        else:
            payload = OverdueTroublePayload(
                occurrence_id=await arr.occurrence("calathea"),
                task_kind=TaskKind.water,
                original_latest_on=DAY,
                status=PlantStatus.critical,
            )
        return await subject.impl.raise_alert(
            key, kind, tuple(arr.plant_id(k) for k in plant_keys), payload
        )

    async def test_raising_creates_one_nudge_for_members_with_alerts_on(
        self, subject: Subject[UrgentAlerts]
    ) -> None:
        arr = arrange_of(subject)
        await arr.set_switches("anna", care_messages=True, urgent_alerts=False)
        nudge = await self._raise(subject, plant_keys=("basil", "rosemary"))
        assert nudge.kind is NudgeKind.urgent_alert and nudge.state is NudgeState.planned
        assert nudge.idempotency_key == "urgent_alert:frost:1:2026-12-01"
        assert nudge.plant_id is None  # a multi-plant alert names no single plant (QA round 8)
        assert isinstance(nudge.content, UrgentAlertContent)
        assert nudge.content.plant_ids == (arr.plant_id("basil"), arr.plant_id("rosemary"))
        assert nudge.content.raised_at == subject.clock.now()
        assert nudge.local_date == DAY
        assert [d.member_id for d in await arr.store.deliveries(nudge.id)] == [
            arr.member_id("alex")
        ]

    async def test_the_same_key_twice_is_one_nudge(self, subject: Subject[UrgentAlerts]) -> None:
        arr = arrange_of(subject)
        first = await self._raise(subject)
        subject.clock.advance(HOUR)
        again = await self._raise(subject, plant_keys=("rosemary",))
        assert again == first
        assert len(await arr.store.nudges_on(DAY, NudgeKind.urgent_alert)) == 1

    async def test_release_times_around_quiet_hours(self, subject: Subject[UrgentAlerts]) -> None:
        subject.clock.set(local(DAY, 23, 0))
        frost_alert = await self._raise(subject, "f")
        pests = await self._raise(subject, "p", UrgentAlertKind.pests_nearby)
        overdue = await self._raise(subject, "o", UrgentAlertKind.overdue_trouble)
        assert frost_alert.release_at == local(DAY, 23, 0)
        assert pests.release_at == local(DAY + timedelta(days=1), 7, 0)
        assert overdue.release_at == local(DAY + timedelta(days=1), 7, 0)
        subject.clock.set(local(DAY, 21, 0))
        assert (await self._raise(subject, "p2", UrgentAlertKind.pests_nearby)).release_at == local(
            DAY, 21, 0
        )

    async def test_with_every_switch_off_the_nudge_exists_with_no_deliveries(
        self, subject: Subject[UrgentAlerts]
    ) -> None:
        arr = arrange_of(subject)
        for key in ("alex", "anna"):
            await arr.set_switches(key, care_messages=True, urgent_alerts=False)
        nudge = await self._raise(subject)
        assert await arr.store.deliveries(nudge.id) == ()

    async def test_validation_errors(self, subject: Subject[UrgentAlerts]) -> None:
        arr = arrange_of(subject)
        now = subject.clock.now()
        basil = arr.plant_id("basil")
        with pytest.raises(ValidationFailed) as bad:
            await subject.impl.raise_alert("bad key", UrgentAlertKind.frost, (basil,), frost(now))
        assert (bad.value.field, bad.value.reason) == ("key", "format")
        with pytest.raises(ValidationFailed) as long:
            await subject.impl.raise_alert("k" * 181, UrgentAlertKind.frost, (basil,), frost(now))
        assert (long.value.field, long.value.reason) == ("key", "format")
        with pytest.raises(ValidationFailed) as empty:
            await subject.impl.raise_alert("k", UrgentAlertKind.frost, (), frost(now))
        assert (empty.value.field, empty.value.reason) == ("plant_ids", "empty")
        with pytest.raises(ValidationFailed) as dup:
            await subject.impl.raise_alert("k", UrgentAlertKind.frost, (basil, basil), frost(now))
        assert (dup.value.field, dup.value.reason) == ("plant_ids", "duplicate")
        with pytest.raises(ValidationFailed) as mismatch:
            await subject.impl.raise_alert("k", UrgentAlertKind.heat, (basil,), frost(now))
        assert (mismatch.value.field, mismatch.value.reason) == ("payload", "kind_mismatch")
        with pytest.raises(NotFound):
            await subject.impl.raise_alert(
                "k", UrgentAlertKind.frost, (PlantId(99999),), frost(now)
            )


class AdminNoticesConformance:
    def _payload(self, subject: Subject[Any]) -> SystemProblemPayload:
        return SystemProblemPayload(code="backup_failed")

    async def test_one_nudge_to_the_admin_whatever_the_switches(
        self, subject: Subject[AdminNotices]
    ) -> None:
        arr = arrange_of(subject)
        await arr.set_switches("alex", care_messages=False, urgent_alerts=False)
        nudge = await subject.impl.notice(
            "system_problem:backup_failed:2026-12-01",
            AdminNoticeKind.system_problem,
            self._payload(subject),
        )
        assert nudge.kind is NudgeKind.admin_notice and nudge.plant_id is None
        assert nudge.idempotency_key == "admin_notice:system_problem:backup_failed:2026-12-01"
        assert (
            isinstance(nudge.content, AdminNoticeContent)
            and nudge.content.raised_at == subject.clock.now()
        )
        assert [d.member_id for d in await arr.store.deliveries(nudge.id)] == [
            arr.member_id("alex")
        ]

    async def test_idempotent_per_key(self, subject: Subject[AdminNotices]) -> None:
        arr = arrange_of(subject)
        first = await subject.impl.notice(
            "k", AdminNoticeKind.system_problem, self._payload(subject)
        )
        subject.clock.advance(HOUR)
        again = await subject.impl.notice(
            "k", AdminNoticeKind.system_problem, SystemProblemPayload(code="other")
        )
        assert again == first
        assert len(await arr.store.nudges_on(DAY, NudgeKind.admin_notice)) == 1

    async def test_release_times_around_quiet_hours(self, subject: Subject[AdminNotices]) -> None:
        subject.clock.set(local(DAY, 23, 0))
        late = await subject.impl.notice(
            "late", AdminNoticeKind.system_problem, self._payload(subject)
        )
        assert late.release_at == local(DAY + timedelta(days=1), 7, 0)
        subject.clock.set(local(DAY, 21, 0))
        early = await subject.impl.notice(
            "early", AdminNoticeKind.system_problem, self._payload(subject)
        )
        assert early.release_at == local(DAY, 21, 0)

    async def test_payload_kind_must_match(self, subject: Subject[AdminNotices]) -> None:
        with pytest.raises(ValidationFailed) as err:
            await subject.impl.notice("k", AdminNoticeKind.spend_threshold, self._payload(subject))
        assert (err.value.field, err.value.reason) == ("payload", "kind_mismatch")
        with pytest.raises(ValidationFailed):
            await subject.impl.notice(
                "bad key", AdminNoticeKind.system_problem, self._payload(subject)
            )


class NudgeSinkConformance:
    async def _delivery(
        self,
        subject: Subject[NudgeSink],
        member_key: str,
        nudge: Nudge,
        pages: tuple[NudgePage, ...] = (),
    ) -> Delivery:
        arr = arrange_of(subject)
        return Delivery(
            id=DeliveryId(1),
            nudge_id=nudge.id,
            member_id=arr.member_id(member_key),
            state=DeliveryState.uncertain,
            reason=None,
            attempts=1,
            last_attempt_at=subject.clock.now(),
            sent_at=None,
            pages=pages,
        )

    async def test_a_care_message_is_sent_page_by_page_to_the_members_chat(
        self, subject: Subject[NudgeSink]
    ) -> None:
        arr = arrange_of(subject)
        content, occs = await care_content(arr)
        nudge = factories.nudge(1, content=content)
        before = arr.transport_sends()
        outcome = await subject.impl.deliver(nudge, await self._delivery(subject, "anna", nudge))
        assert isinstance(outcome, DeliverySent)
        assert [p.page_no for p in outcome.pages] == list(range(1, len(outcome.pages) + 1))
        chat = await arr.telegram_id("anna")
        assert {p.chat_id for p in outcome.pages} == {chat}
        pinned = [o for p in outcome.pages for o in p.occurrence_ids]
        assert sorted(pinned) == sorted(occs)  # every occurrence of the content, exactly once
        assert arr.transport_sends() - before == len(
            outcome.pages
        )  # one send per page, nothing resent

    async def test_a_scripted_timeout_is_uncertain_and_forbidden_is_blocked(
        self, subject: Subject[NudgeSink]
    ) -> None:
        arr = arrange_of(subject)
        content, _ = await care_content(arr)
        nudge = factories.nudge(1, content=content)
        delivery = await self._delivery(subject, "anna", nudge)
        arr.script_timeout()
        assert isinstance(await subject.impl.deliver(nudge, delivery), DeliveryUncertain)
        arr.script_forbidden()
        outcome = await subject.impl.deliver(nudge, delivery)
        assert isinstance(outcome, DeliveryFailed) and outcome.reason is DeliveryReason.blocked

    async def test_it_has_no_rules_of_its_own(self, subject: Subject[NudgeSink]) -> None:
        arr = arrange_of(subject)
        await arr.set_switches("anna", care_messages=False, urgent_alerts=False)
        subject.clock.set(local(DAY, 23, 30))
        content, _ = await care_content(arr)
        nudge = factories.nudge(1, content=content)
        assert isinstance(
            await subject.impl.deliver(nudge, await self._delivery(subject, "anna", nudge)),
            DeliverySent,
        )

    async def test_only_an_urgent_alert_is_recorded_in_the_message_map(
        self, subject: Subject[NudgeSink]
    ) -> None:
        arr = arrange_of(subject)
        now = subject.clock.now()
        alert_content = UrgentAlertContent(
            key="frost:1", plant_ids=(arr.plant_id("basil"),), payload=frost(now), raised_at=now
        )
        alert = factories.nudge(1, content=alert_content, plant_id=int(arr.plant_id("basil")))
        outcome = await subject.impl.deliver(alert, await self._delivery(subject, "alex", alert))
        assert isinstance(outcome, DeliverySent)
        for page in outcome.pages:
            assert await arr.mapped_plant(page.chat_id, page.message_id) == arr.plant_id("basil")
        content, _occs = await care_content(arr)
        care = factories.nudge(2, content=content)
        care_out = await subject.impl.deliver(care, await self._delivery(subject, "alex", care))
        reminder = factories.nudge(
            3, content=EveningReminderContent(local_date=DAY, rooms=content.rooms)
        )
        reminder_out = await subject.impl.deliver(
            reminder, await self._delivery(subject, "alex", reminder)
        )
        for result in (care_out, reminder_out):
            assert isinstance(result, DeliverySent)
            for page in result.pages:
                assert await arr.mapped_plant(page.chat_id, page.message_id) is None

    async def test_a_retry_sends_only_the_items_not_on_recorded_pages(
        self, subject: Subject[NudgeSink]
    ) -> None:
        arr = arrange_of(subject)
        content, occs = await care_content(arr)
        nudge = factories.nudge(1, content=content)
        chat = await arr.telegram_id("anna")
        first = NudgePage(
            id=1,
            nudge_id=nudge.id,
            kind=NudgeKind.care_message,
            member_id=arr.member_id("anna"),
            page_no=1,
            chat_id=chat,
            message_id=1,
            occurrence_ids=(occs[0],),
            plant_ids=(arr.plant_id("calathea"),),
            sent_at=subject.clock.now(),
        )
        outcome = await subject.impl.deliver(
            nudge, await self._delivery(subject, "anna", nudge, (first,))
        )
        assert isinstance(outcome, DeliverySent)
        assert outcome.pages[0].page_no == 2
        sent_now = [o for p in outcome.pages for o in p.occurrence_ids]
        assert occs[0] not in sent_now
        assert sorted([*sent_now, occs[0]]) == sorted(occs)

    async def test_rendering_makes_no_ai_call(self, subject: Subject[NudgeSink]) -> None:
        arr = arrange_of(subject)
        content, _ = await care_content(arr)
        nudge = factories.nudge(1, content=content)
        await subject.impl.deliver(nudge, await self._delivery(subject, "alex", nudge))
        assert arr.ai_calls() == 0

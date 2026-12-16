"""Nudges: content, store, urgent alerts, admin notices, sink (docs/contracts/nudges.md)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from plantnurse.domain.actor import Actor
from plantnurse.domain.enums import (
    AdminNoticeKind,
    DeliveryReason,
    DeliveryState,
    NudgeKind,
    NudgeState,
    PestType,
    PlantStatus,
    TaskKind,
    TaskOrigin,
    UrgentAlertKind,
)
from plantnurse.domain.ids import (
    DeliveryId,
    MemberId,
    NudgeId,
    NudgePageId,
    OccurrenceId,
    PlantId,
    RoomId,
)
from plantnurse.domain.light_weather import WeatherSummary


class CareItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    occurrence_id: OccurrenceId
    plant_id: PlantId
    room_id: RoomId | None  # room of the plant's current placement at planning; None when unplaced
    kind: TaskKind
    origin: TaskOrigin
    must_do: bool  # Occurrence.is_must_do(local_date) at planning: at or past its latest day
    alert: bool  # at planning the plant had an open urgent alert (NudgeStore.open_alerts) or guarded_advice gave action "alert"
    care_state_revision: int  # Plant.care_state_revision at planning (the revision the list showed)


class MoreLink(BaseModel):
    """A plant's items past the per-plant cap, behind one "More for <plant>" button (nudges.md section 3 rule 11)."""

    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    items: tuple[CareItem, ...]  # ranked as rule 11 orders them


class RoomGroup(BaseModel):
    model_config = ConfigDict(frozen=True)

    room_id: RoomId | None  # None: plants with no placement
    items: tuple[CareItem, ...]
    more: tuple[MoreLink, ...] = ()  # one per plant with items past the cap, by plant_id


class SoilWalkLink(BaseModel):
    model_config = ConfigDict(frozen=True)

    room_id: RoomId | None
    occurrence_ids: tuple[OccurrenceId, ...]  # the first checks this link stands for
    plant_ids: tuple[PlantId, ...]  # same order as occurrence_ids


class CadenceQuestion(BaseModel):
    """Asked once after a plant's chore of this kind first lapsed (care-rules.md 7.11)."""

    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    kind: TaskKind  # one of CHORE_KINDS


class CareMessageContent(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal[NudgeKind.care_message] = NudgeKind.care_message
    local_date: date
    weather: (
        WeatherSummary | None
    )  # Weather.summary(D) at planning; None when it raises NotAvailable
    report_month: str | None = None  # "YYYY-MM": ReportNotice.month (care-advisor.md)
    report_line: str | None = None  # ReportNotice.line, shown verbatim; set iff report_month is set
    trouble: tuple[RoomGroup, ...] = ()  # plants in trouble: their waterings, checks and check-ins
    rooms: tuple[RoomGroup, ...] = ()  # every other item, one walk through the home
    soil_walks: tuple[SoilWalkLink, ...] = ()  # first checks collapsed per room
    photo_requests: tuple[CareItem, ...] = ()
    cadence_questions: tuple[CadenceQuestion, ...] = ()  # keep / half as often / stop (7.11)


class EveningReminderContent(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal[NudgeKind.evening_reminder] = NudgeKind.evening_reminder
    local_date: date
    rooms: tuple[RoomGroup, ...]  # must-do items only, claimed ones included


class FrostPayload(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal[UrgentAlertKind.frost] = UrgentAlertKind.frost
    forecast_min_c: float
    species_min_c: float | None  # None: a generic limit was used (an estimate)
    first_cold_hour: AwareDatetime  # OutdoorAlert.first_hour_end: first forecast hour at or below the limit + DEFAULTS.frost_margin_c


class HeatPayload(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal[UrgentAlertKind.heat] = UrgentAlertKind.heat
    max_temp_c: float
    first_hour: AwareDatetime


class GustPayload(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal[UrgentAlertKind.gust] = UrgentAlertKind.gust
    max_gust_ms: float
    first_hour: AwareDatetime


class OverdueTroublePayload(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal[UrgentAlertKind.overdue_trouble] = UrgentAlertKind.overdue_trouble
    occurrence_id: OccurrenceId
    task_kind: TaskKind
    original_latest_on: date
    status: PlantStatus  # stressed or critical at raising


class PestsNearbyPayload(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal[UrgentAlertKind.pests_nearby] = UrgentAlertKind.pests_nearby
    pest_type: PestType | None
    source_plant_id: PlantId  # the plant whose protocol asked for the inspection
    occurrence_id: OccurrenceId | None  # the inspection answered "found something"


AlertPayload = Annotated[
    FrostPayload | HeatPayload | GustPayload | OverdueTroublePayload | PestsNearbyPayload,
    Field(discriminator="kind"),
]


class UrgentAlertContent(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal[NudgeKind.urgent_alert] = NudgeKind.urgent_alert
    key: str  # the alert key given to raise_alert
    plant_ids: tuple[PlantId, ...]  # [0] is the subject plant; the rest are named, never mapped
    payload: AlertPayload
    raised_at: AwareDatetime


class QuietWeekContent(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal[NudgeKind.quiet_week_note] = NudgeKind.quiet_week_note
    local_date: date
    next_care_day: date | None  # Upcoming.next_care_day; None: none in the next 14 days
    plant_count: int  # Upcoming.next_care_day_plant_count (0 when next_care_day is None)


class ClaimQuestionContent(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal[NudgeKind.claim_question] = NudgeKind.claim_question
    occurrence_id: OccurrenceId
    plant_id: PlantId
    member_id: MemberId  # the claimant
    task_kind: TaskKind  # water or refill
    claimed_at: AwareDatetime
    expired_at: AwareDatetime


class SpendThresholdPayload(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal[AdminNoticeKind.spend_threshold] = AdminNoticeKind.spend_threshold
    month: str  # "YYYY-MM", household-local
    threshold_usd: Decimal
    spend_usd: Decimal


class NoRecipientPayload(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal[AdminNoticeKind.no_recipient] = AdminNoticeKind.no_recipient
    occurrence_id: OccurrenceId
    plant_id: PlantId
    task_kind: TaskKind
    since: AwareDatetime  # start of the 48 h with no eligible recipient (§7.6)


class SystemProblemPayload(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal[AdminNoticeKind.system_problem] = AdminNoticeKind.system_problem
    code: str  # snake_case identifier, e.g. "job_failed", "backup_failed"
    subject: str | None = None  # an identifier such as a job name; never user text


NoticePayload = Annotated[
    SpendThresholdPayload | NoRecipientPayload | SystemProblemPayload,
    Field(discriminator="kind"),
]


class AdminNoticeContent(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal[NudgeKind.admin_notice] = NudgeKind.admin_notice
    key: str  # the notice key given to notice()
    payload: NoticePayload
    raised_at: AwareDatetime


NudgeContent = Annotated[
    CareMessageContent
    | EveningReminderContent
    | UrgentAlertContent
    | QuietWeekContent
    | ClaimQuestionContent
    | AdminNoticeContent,
    Field(discriminator="kind"),
]


class NewNudge(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: NudgeKind
    local_date: date
    idempotency_key: str
    plant_id: PlantId | None  # urgent_alert: plant_ids[0]; claim_question: its plant; else None
    content: NudgeContent
    release_at: AwareDatetime
    recipients: tuple[MemberId, ...]  # distinct; may be empty


class Nudge(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: NudgeId
    kind: NudgeKind
    local_date: date
    idempotency_key: str
    plant_id: PlantId | None
    content: NudgeContent
    release_at: AwareDatetime
    state: NudgeState
    cancel_reason: DeliveryReason | None
    acknowledged_at: AwareDatetime | None
    acknowledged_by: MemberId | None
    created_at: AwareDatetime


class PageSent(BaseModel):  # what the sink reports per page it sent
    model_config = ConfigDict(frozen=True)

    page_no: int  # 1-based, contiguous per (nudge, member)
    chat_id: int
    message_id: int
    occurrence_ids: tuple[
        OccurrenceId, ...
    ]  # items and soil-walk occurrences pinned to this page, in display order


class NudgePage(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: NudgePageId
    nudge_id: NudgeId
    kind: NudgeKind
    member_id: MemberId
    page_no: int
    chat_id: int
    message_id: int
    occurrence_ids: tuple[OccurrenceId, ...]
    plant_ids: tuple[PlantId, ...]  # derived, see NudgeStore rule 14
    sent_at: AwareDatetime


class Delivery(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: DeliveryId
    nudge_id: NudgeId
    member_id: MemberId
    state: DeliveryState
    reason: DeliveryReason | None
    attempts: int  # attempts begun: 0, 1 or 2
    last_attempt_at: AwareDatetime | None
    sent_at: AwareDatetime | None
    pages: tuple[NudgePage, ...]  # pages already recorded for this member, by page_no


class DueDelivery(BaseModel):
    model_config = ConfigDict(frozen=True)

    nudge: Nudge
    delivery: Delivery


class DeliverySent(BaseModel):
    model_config = ConfigDict(frozen=True)

    outcome: Literal["sent"] = "sent"
    pages: tuple[PageSent, ...]  # every page of this attempt; at least one


class DeliveryUncertain(BaseModel):
    model_config = ConfigDict(frozen=True)

    outcome: Literal["uncertain"] = "uncertain"
    pages: tuple[PageSent, ...] = ()  # pages confirmed before the uncertain one


class DeliveryFailed(BaseModel):
    model_config = ConfigDict(frozen=True)

    outcome: Literal["failed"] = "failed"
    reason: DeliveryReason  # blocked, chat_not_found or rejected
    pages: tuple[PageSent, ...] = ()  # pages confirmed before the failure


DeliveryOutcome = Annotated[
    DeliverySent | DeliveryUncertain | DeliveryFailed,
    Field(discriminator="outcome"),
]


class WeekCareDays(BaseModel):
    model_config = ConfigDict(frozen=True)

    week_start: date  # a Monday, household-local
    care_days: int  # 0-7


KEY_PATTERN: str = r"^[A-Za-z0-9_:.\-]{1,200}$"  # alert, notice and idempotency keys


class NudgeStore(Protocol):
    async def create(self, new: NewNudge) -> Nudge: ...
    async def revise(
        self,
        nudge_id: NudgeId,
        *,
        content: NudgeContent,
        release_at: datetime,
        recipients: tuple[MemberId, ...],
    ) -> Nudge: ...
    async def cancel(self, nudge_id: NudgeId, reason: DeliveryReason) -> Nudge: ...
    async def release(self, nudge_id: NudgeId) -> Nudge: ...
    async def due_nudges(self, now: datetime) -> tuple[Nudge, ...]: ...
    async def due_deliveries(self, now: datetime) -> tuple[DueDelivery, ...]: ...
    async def begin_attempt(self, delivery_id: DeliveryId) -> Delivery: ...
    async def record_outcome(
        self, delivery_id: DeliveryId, outcome: DeliveryOutcome
    ) -> Delivery: ...
    async def skip(self, delivery_id: DeliveryId, reason: DeliveryReason) -> Delivery: ...
    async def skip_member(self, member_id: MemberId) -> tuple[DeliveryId, ...]: ...
    async def get(self, nudge_id: NudgeId) -> Nudge: ...
    async def deliveries(self, nudge_id: NudgeId) -> tuple[Delivery, ...]: ...
    async def nudges_on(
        self, local_date: date, kind: NudgeKind | None = None
    ) -> tuple[Nudge, ...]: ...
    async def released_care_messages(self, since: date) -> tuple[Nudge, ...]: ...
    async def page_at(self, chat_id: int, message_id: int) -> NudgePage | None: ...
    async def pages(self, nudge_id: NudgeId) -> tuple[NudgePage, ...]: ...
    async def pages_for_occurrence(self, occurrence_id: OccurrenceId) -> tuple[NudgePage, ...]: ...
    async def last_message_at(self, member_id: MemberId) -> datetime | None: ...
    async def open_alerts(self, on: date, plant_id: PlantId | None = None) -> tuple[Nudge, ...]: ...
    async def care_days_per_week(self, until: date, weeks: int = 8) -> tuple[WeekCareDays, ...]: ...
    async def acknowledge(self, nudge_id: NudgeId, actor: Actor) -> Nudge: ...


class UrgentAlerts(Protocol):
    async def raise_alert(
        self, key: str, kind: UrgentAlertKind, plant_ids: tuple[PlantId, ...], payload: AlertPayload
    ) -> Nudge: ...


class AdminNotices(Protocol):
    async def notice(self, key: str, kind: AdminNoticeKind, payload: NoticePayload) -> Nudge: ...


class NudgeSink(Protocol):
    async def deliver(self, nudge: Nudge, delivery: Delivery) -> DeliveryOutcome: ...

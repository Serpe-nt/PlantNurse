# Nudges

Code: `plantnurse.domain.nudges` (the DTOs, protocols and shared constants below; built by T02). Providers: the engine package (`engine/nudge_planning/`, T37) provides `NudgeStore`, `UrgentAlerts` and `AdminNotices`; the bot (`bot/nudges/`, T40) provides `NudgeSink`. Fakes `FakeNudgeStore`, `FakeUrgentAlerts`, `FakeAdminNotices`, `FakeNudgeSink` in `tests/fakes/nudges.py` share one in-memory store; suites in `tests/contracts/nudges.py` (T03).

A nudge is one logical message pushed to members' private chats: a care message, an evening reminder, an urgent alert, a quiet-week note, a claim question or an admin notice. The engine decides whether, when and to whom (planning and the release job). The bot renders and sends one copy per recipient (the sink). Rendering a nudge never makes an AI call. A nudge never records care.

From `domain.md`: `NudgeKind`, `NudgeSwitch`, `NUDGE_SWITCH`, `NudgeState`, `DeliveryState`, `DeliveryReason`, `UrgentAlertKind`, `AdminNoticeKind`, `TaskKind`, `TaskOrigin`, `PlantStatus`, `PestType`; IDs `NudgeId`, `NudgePageId`, `DeliveryId`, `MemberId`, `PlantId`, `RoomId`, `OccurrenceId`; tables `nudges`, `nudge_pages`, `deliveries` (owner: engine; `deliveries.reason` and `nudges.cancel_reason` hold `DeliveryReason` values). From `light-weather.md`: `WeatherSummary` (`plantnurse.domain.light_weather`). Numbers come from `DEFAULTS` (`config.md`, §9 below).

## 1. Kinds, switches, recipients

| Kind | What | Switch (`NUDGE_SWITCH`) | Recipients at planning | One nudge per | Idempotency key |
|---|---|---|---|---|---|
| `care_message` | Every open item of a care day | `care_messages` | `Users.recipients(care_messages)` | household-local date | `care_message:<D>` |
| `evening_reminder` | Open must-do items at the reminder time | `care_messages` | `Users.recipients(care_messages)` minus members whose care message for D went out less than `DEFAULTS.reminder_gap` (3 h) before the reminder's `release_at` | date | `evening_reminder:<D>` |
| `urgent_alert` | Frost, heat, gust, an overdue plant in trouble, pests next to other plants | `urgent_alerts` | `Users.recipients(urgent_alerts)` | alert key | `urgent_alert:<alert key>` |
| `quiet_week_note` | "All good. Next care day is likely Thursday (6 plants)." | `care_messages`, and household `quiet_week_note_on` | the one member whose silent stretch qualifies (§7.4) | member and date | `quiet_week_note:<D>:<member_id>` |
| `claim_question` | "Did you water it?" after a claim expires | `care_messages` | the claimant only, when eligible | claim | `claim_question:<occurrence_id>:<claimed_at>` |
| `admin_notice` | Spend above the soft threshold; a must-do item with no eligible recipient for 48 h; a system problem | `always_on` | `Users.recipients(always_on)`: the admin only, whatever their switches | notice key | `admin_notice:<notice key>` |

`<D>` is a household-local date `YYYY-MM-DD`; an instant inside a key is UTC `YYYYMMDDTHHMMSSZ`.

1. **Routine kinds** are `care_message`, `evening_reminder`, `quiet_week_note` and `claim_question`. **Cut-off kinds** are `care_message`, `evening_reminder` and `quiet_week_note`. Urgent alerts and admin notices are neither.
2. **Eligibility is checked twice:** at planning (the recipients above) and by the release job immediately before it hands a delivery to the sink: `Users.is_eligible(member_id, NUDGE_SWITCH[kind])` (for `always_on` this is true only for the admin, `services.md` Users rule 9). A `quiet_week_note` also needs `quiet_week_note_on` at release. A recipient who fails the check gets a `skipped` delivery and nothing reaches the sink for them.
3. A member who turns a switch on after a nudge was released gets no copy of it. A member added to the recipients of a nudge still `planned` gets one (`NudgeStore.revise`).
4. An urgent alert or admin notice with no recipient is still stored, with no deliveries, so its key stays used.
5. At most one `care_message` per household-local date exists (the key), so each member gets at most one care message a day.

## 2. Release times, quiet hours, cut-off

Definitions, all from `Household.settings()` in the household zone (`Household.time_zone()`):

- `local(D, t)`: the UTC instant of local clock time `t` on local date `D`. A time that does not exist that day (spring clock change) maps to the next valid minute; a time that occurs twice (autumn) maps to its first occurrence (the same rule as the job runner, `engine.md`).
- **Inside quiet hours:** an instant whose local clock time `c` satisfies `start <= c < end` when `start < end`, or `c >= start or c < end` when `start > end` (spanning midnight). `start == end` means no quiet hours.
- `quiet_end_after(x)`: `x` itself when `x` is outside quiet hours; otherwise the first instant after `x` whose local clock time is `quiet_hours_end`.
- `next_morning(x)`: the first instant after `x` whose local clock time is `quiet_hours_end`.
- `cutoff(D)` = `local(D, routine_cutoff_time)`.

| Kind | `release_at` (`p` = the planning or raising instant) | Quiet hours | Cut-off |
|---|---|---|---|
| `care_message` for D | `max(local(D, care_round_time), p)` | Never released inside them. A stored `care_round_time` inside quiet hours is replaced by `quiet_hours_end` and a warning `care_round_in_quiet_hours` is logged | Not planned when `p >= cutoff(D)`; a planned one is cancelled at the cut-off (§5) |
| `evening_reminder` for D | `max(local(D, evening_reminder_time), p)` | as care message | as care message |
| `quiet_week_note` for D | `max(local(D, care_round_time), p)`, with the same quiet-hours replacement | as care message | as care message |
| `claim_question` | `p` = the claim's `expires_at` when it lies outside quiet hours and before `cutoff` of its local date; otherwise `next_morning(expires_at)` | waits for their end | moves to the next morning; never cancelled by the cut-off |
| `urgent_alert`, payload kind `frost` | `p` | ignored: released at once at any hour | ignored |
| `urgent_alert`, any other kind | `quiet_end_after(p)` | waits for their end | ignored |
| `admin_notice` | `quiet_end_after(p)` | waits for their end | ignored |

1. A nudge's `local_date` is D for the date-scoped kinds and the household-local date of `p` for the others.
2. A care message for D is planned only once evaluation of D has completed (the engine's `completed:<D>` marker, written with `evaluation_completed`, `engine.md` §3 rule 6); by then every active plant had a current decision or a failure default, and a plant added later is evaluated at once without reopening D. Planning reads the marker, not `DecisionStore.all_covered`. Urgent alerts, admin notices and claim questions never wait for evaluation.
3. "Catching up": planning that completes after `local(D, care_round_time)` and before `cutoff(D)` gives `release_at = p`, so the release job sends it on its next tick.
4. The sink applies no time rule of its own: whatever it is handed, it sends at once.

## 3. Content

Content is data only, frozen at planning (or revised while `planned`). The bot renders it with the current state of every occurrence, plant and claim it names, read through `Tasks`, `Inventory`, `Engine` and `CareAdvisor` at render time. Content is stored in `nudges.content` as canonical JSON and must round-trip to an equal model.

```python
class CareItem(BaseModel):
    occurrence_id: OccurrenceId
    plant_id: PlantId
    room_id: RoomId | None          # room of the plant's current placement at planning; None when unplaced
    kind: TaskKind
    origin: TaskOrigin
    must_do: bool                   # Occurrence.is_must_do(local_date) at planning: at or past its latest day
    alert: bool                     # at planning the plant had an open urgent alert (NudgeStore.open_alerts) or guarded_advice gave action "alert"
    care_state_revision: int        # Plant.care_state_revision at planning (the revision the list showed)

class MoreLink(BaseModel):                # rule 11 (owner decision 2026-12-15, per-plant cap)
    plant_id: PlantId
    items: tuple[CareItem, ...]     # ranked as rule 11 orders them

class RoomGroup(BaseModel):
    room_id: RoomId | None          # None: plants with no placement
    items: tuple[CareItem, ...]
    more: tuple[MoreLink, ...] = () # one per plant with items past the cap, by plant_id

class SoilWalkLink(BaseModel):
    room_id: RoomId | None
    occurrence_ids: tuple[OccurrenceId, ...]   # the first checks this link stands for
    plant_ids: tuple[PlantId, ...]             # same order as occurrence_ids

class CadenceQuestion(BaseModel):         # care-rules.md §7 rule 11 (owner decision 2026-12-14, QA round 3)
    plant_id: PlantId
    kind: TaskKind                          # one of CHORE_KINDS

class CareMessageContent(BaseModel):
    kind: Literal[NudgeKind.care_message] = NudgeKind.care_message
    local_date: date
    weather: WeatherSummary | None             # Weather.summary(D) at planning; None when it raises NotAvailable
    report_month: str | None = None            # "YYYY-MM": ReportNotice.month (care-advisor.md)
    report_line: str | None = None             # ReportNotice.line, shown verbatim; set iff report_month is set
    trouble: tuple[RoomGroup, ...] = ()        # plants in trouble: their waterings, checks and check-ins
    rooms: tuple[RoomGroup, ...] = ()          # every other item, one walk through the home
    soil_walks: tuple[SoilWalkLink, ...] = ()  # first checks collapsed per room
    photo_requests: tuple[CareItem, ...] = ()
    cadence_questions: tuple[CadenceQuestion, ...] = ()   # asked once after a chore first lapsed

class EveningReminderContent(BaseModel):
    kind: Literal[NudgeKind.evening_reminder] = NudgeKind.evening_reminder
    local_date: date
    rooms: tuple[RoomGroup, ...]               # must-do items only, claimed ones included

class FrostPayload(BaseModel):
    kind: Literal[UrgentAlertKind.frost] = UrgentAlertKind.frost
    forecast_min_c: float
    species_min_c: float | None                # None: a generic limit was used (an estimate)
    first_cold_hour: datetime                  # OutdoorAlert.first_hour_end: first forecast hour at or below the limit + DEFAULTS.frost_margin_c

class HeatPayload(BaseModel):
    kind: Literal[UrgentAlertKind.heat] = UrgentAlertKind.heat
    max_temp_c: float
    first_hour: datetime

class GustPayload(BaseModel):
    kind: Literal[UrgentAlertKind.gust] = UrgentAlertKind.gust
    max_gust_ms: float
    first_hour: datetime

class OverdueTroublePayload(BaseModel):
    kind: Literal[UrgentAlertKind.overdue_trouble] = UrgentAlertKind.overdue_trouble
    occurrence_id: OccurrenceId
    task_kind: TaskKind
    original_latest_on: date
    status: PlantStatus                         # stressed or critical at raising

class PestsNearbyPayload(BaseModel):
    kind: Literal[UrgentAlertKind.pests_nearby] = UrgentAlertKind.pests_nearby
    pest_type: PestType | None
    source_plant_id: PlantId                    # the plant whose protocol asked for the inspection
    occurrence_id: OccurrenceId | None          # the inspection answered "found something"

AlertPayload = Annotated[
    FrostPayload | HeatPayload | GustPayload | OverdueTroublePayload | PestsNearbyPayload,
    Field(discriminator="kind"),
]

class UrgentAlertContent(BaseModel):
    kind: Literal[NudgeKind.urgent_alert] = NudgeKind.urgent_alert
    key: str                                    # the alert key given to raise_alert
    plant_ids: tuple[PlantId, ...]              # [0] is the subject plant; the rest are named, never mapped
    payload: AlertPayload
    raised_at: datetime

class QuietWeekContent(BaseModel):
    kind: Literal[NudgeKind.quiet_week_note] = NudgeKind.quiet_week_note
    local_date: date
    next_care_day: date | None                  # Upcoming.next_care_day; None: none in the next 14 days
    plant_count: int                            # Upcoming.next_care_day_plant_count (0 when next_care_day is None)

class ClaimQuestionContent(BaseModel):
    kind: Literal[NudgeKind.claim_question] = NudgeKind.claim_question
    occurrence_id: OccurrenceId
    plant_id: PlantId
    member_id: MemberId                         # the claimant
    task_kind: TaskKind                         # water or refill
    claimed_at: datetime
    expired_at: datetime

class SpendThresholdPayload(BaseModel):
    kind: Literal[AdminNoticeKind.spend_threshold] = AdminNoticeKind.spend_threshold
    month: str                                  # "YYYY-MM", household-local
    threshold_usd: Decimal
    spend_usd: Decimal

class NoRecipientPayload(BaseModel):
    kind: Literal[AdminNoticeKind.no_recipient] = AdminNoticeKind.no_recipient
    occurrence_id: OccurrenceId
    plant_id: PlantId
    task_kind: TaskKind
    since: datetime                             # start of the 48 h with no eligible recipient (§7.6)

class SystemProblemPayload(BaseModel):
    kind: Literal[AdminNoticeKind.system_problem] = AdminNoticeKind.system_problem
    code: str                                   # snake_case identifier, e.g. "job_failed", "backup_failed"
    subject: str | None = None                  # an identifier such as a job name; never user text

NoticePayload = Annotated[
    SpendThresholdPayload | NoRecipientPayload | SystemProblemPayload,
    Field(discriminator="kind"),
]

class AdminNoticeContent(BaseModel):
    kind: Literal[NudgeKind.admin_notice] = NudgeKind.admin_notice
    key: str                                    # the notice key given to notice()
    payload: NoticePayload
    raised_at: datetime

NudgeContent = Annotated[
    CareMessageContent | EveningReminderContent | UrgentAlertContent
    | QuietWeekContent | ClaimQuestionContent | AdminNoticeContent,
    Field(discriminator="kind"),
]
```

Content rules (T37 builds, T40 renders):

1. **Care message membership.** Every occurrence returned by `Tasks.due_on(D)` (open or snoozed, window includes D or overdue; a snoozed one counts from `snoozed_until`) of a plant that is not archived appears exactly once, in one of `trouble`, `rooms`, `soil_walks` or `photo_requests`, or in a `MoreLink` of a `rooms` group (rule 11).
2. **Trouble section.** Items of kind `water`, `refill`, `check`, `follow_up` or `rescue_checkpoint` of a plant whose status is `stressed` or `critical` at planning go to `trouble`. Their other items (chores, photo requests) go where any plant's would.
3. **Photo requests.** Items of kind `photo_request` not in `trouble` go to `photo_requests`.
4. **Soil walk.** When the items with origin `first_check` that are not in `trouble` number more than `DEFAULTS.soil_walk_threshold` (5), all of them leave `rooms` and become one `SoilWalkLink` per room. Otherwise they stay ordinary items.
5. **Walk order.** Groups (in `trouble`, `rooms`, `soil_walks`) are ordered indoor rooms first, then outdoor rooms, each by `RoomId` ascending, then the unplaced group (`room_id` None) last. Items inside a group, and `photo_requests`, are ordered by `plant_id`, then `occurrence_id`. Empty groups are omitted.
6. **Numbering** is the bot's: items are numbered 1..N in the order `trouble`, `rooms`, `photo_requests`. Soil-walk links and items behind a More button are not numbered. Every button carries the occurrence ID, never the number.
7. **Report line.** `report_month` and `report_line` are copied from `CareAdvisor.report_ready()` (a `ReportNotice`, or `None` once announced) at planning, and only onto a care message that exists for its items: the report line never makes a care day and is never a message of its own. The release job calls `CareAdvisor.mark_announced(month)` when it releases that care message. No `care_message_lines` provider adds the report line. The bot draws the line from `report_month` in the reader's language and does not show the stored English `report_line` (languages, 2026-12-16; `i18n.md`).
8. **Weather line.** `weather` is `Weather.summary(D)` (`light-weather.md`), taken at planning; `None` when it raises `NotAvailable`.
9. **Evening reminder membership.** Open or snoozed occurrences with `is_must_do(D)` true, claimed ones included, grouped as in rule 5 (no trouble section, no soil-walk links). No must-do item: no reminder.
10. **Stale or missing references.** An item whose occurrence or plant no longer exists (purged) is left out when rendering. An item already resolved is rendered as done, with who and when.
11. **Per-plant cap** (owner decision 2026-12-15, per-plant cap). A plant shows at most `DEFAULTS.items_per_plant` (3) items across `trouble`, `rooms` and `photo_requests` of a care message, and in the `rooms` of an evening reminder. They are chosen by rank: (1) its items in `trouble`; (2) `water`, `refill`, `check`, `reservoir_check`, `follow_up`, `rescue_checkpoint` and pest-protocol items (`isolate`, `pest_treatment`, `pest_inspection`, `set_traps`); (3) other must-do items; (4) other items, except (5) `photo_request`, `risk_fix`, `intake_question` and `seasonal_advice`, which come last; within a rank by `latest_on`, then occurrence ID. The shown items go where rules 2 to 5 put them. The rest become one `MoreLink` for the plant in the `more` of its room's `rooms` group (the group exists even when all its items are behind More). The bot shows it as one "More for <plant> (<n>)" button that opens the list of those items, each with its button, rendered with current state. Soil-walk links and cadence questions are outside the cap. An item behind a More button is not shown for the lapse rule (`care-rules.md` §7 rule 11).

## 4. Nudges, deliveries, pages

```python
class NewNudge(BaseModel):
    kind: NudgeKind
    local_date: date
    idempotency_key: str
    plant_id: PlantId | None                   # urgent_alert: its plant when it names one plant; claim_question: its plant; else None
    content: NudgeContent
    release_at: datetime
    recipients: tuple[MemberId, ...]           # distinct; may be empty

class Nudge(BaseModel):
    id: NudgeId
    kind: NudgeKind
    local_date: date
    idempotency_key: str
    plant_id: PlantId | None
    content: NudgeContent
    release_at: datetime
    state: NudgeState
    cancel_reason: DeliveryReason | None
    acknowledged_at: datetime | None
    acknowledged_by: MemberId | None
    created_at: datetime

class PageSent(BaseModel):                     # what the sink reports per page it sent
    page_no: int                               # 1-based, contiguous per (nudge, member)
    chat_id: int
    message_id: int
    occurrence_ids: tuple[OccurrenceId, ...]   # items and soil-walk occurrences pinned to this page, in display order

class NudgePage(BaseModel):
    id: NudgePageId
    nudge_id: NudgeId
    kind: NudgeKind
    member_id: MemberId
    page_no: int
    chat_id: int
    message_id: int
    occurrence_ids: tuple[OccurrenceId, ...]
    plant_ids: tuple[PlantId, ...]             # derived, see NudgeStore rule 14
    sent_at: datetime

class Delivery(BaseModel):
    id: DeliveryId
    nudge_id: NudgeId
    member_id: MemberId
    state: DeliveryState
    reason: DeliveryReason | None
    attempts: int                              # attempts begun: 0, 1 or 2
    last_attempt_at: datetime | None
    sent_at: datetime | None
    pages: tuple[NudgePage, ...]               # pages already recorded for this member, by page_no

class DueDelivery(BaseModel):
    nudge: Nudge
    delivery: Delivery

class DeliverySent(BaseModel):
    outcome: Literal["sent"] = "sent"
    pages: tuple[PageSent, ...]                # every page of this attempt; at least one

class DeliveryUncertain(BaseModel):
    outcome: Literal["uncertain"] = "uncertain"
    pages: tuple[PageSent, ...] = ()           # pages confirmed before the uncertain one

class DeliveryFailed(BaseModel):
    outcome: Literal["failed"] = "failed"
    reason: DeliveryReason                     # blocked, chat_not_found or rejected
    pages: tuple[PageSent, ...] = ()           # pages confirmed before the failure

DeliveryOutcome = Annotated[
    DeliverySent | DeliveryUncertain | DeliveryFailed,
    Field(discriminator="outcome"),
]

class WeekCareDays(BaseModel):
    week_start: date                           # a Monday, household-local
    care_days: int                             # 0-7

KEY_PATTERN: str = r"^[A-Za-z0-9_:.\-]{1,200}$"  # alert, notice and idempotency keys
```

## Protocol: NudgeStore

Provided by the engine (T37). The planning side (create, revise, cancel, release, the due queries, attempts, outcomes, skips) is called only by `engine.nudge_planning`. Other packages read, and call `acknowledge`: the bot (T40: pages, acknowledge), plant chat (T44: `page_at`), insights (T50: `care_days_per_week`), the engine's attention and advice (`open_alerts`).

```python
class NudgeStore(Protocol):
    async def create(self, new: NewNudge) -> Nudge: ...
    async def revise(self, nudge_id: NudgeId, *, content: NudgeContent, release_at: datetime, recipients: tuple[MemberId, ...]) -> Nudge: ...
    async def cancel(self, nudge_id: NudgeId, reason: DeliveryReason) -> Nudge: ...
    async def release(self, nudge_id: NudgeId) -> Nudge: ...
    async def due_nudges(self, now: datetime) -> tuple[Nudge, ...]: ...
    async def due_deliveries(self, now: datetime) -> tuple[DueDelivery, ...]: ...
    async def begin_attempt(self, delivery_id: DeliveryId) -> Delivery: ...
    async def record_outcome(self, delivery_id: DeliveryId, outcome: DeliveryOutcome) -> Delivery: ...
    async def skip(self, delivery_id: DeliveryId, reason: DeliveryReason) -> Delivery: ...
    async def skip_member(self, member_id: MemberId) -> tuple[DeliveryId, ...]: ...
    async def get(self, nudge_id: NudgeId) -> Nudge: ...
    async def deliveries(self, nudge_id: NudgeId) -> tuple[Delivery, ...]: ...
    async def nudges_on(self, local_date: date, kind: NudgeKind | None = None) -> tuple[Nudge, ...]: ...
    async def released_care_messages(self, since: date) -> tuple[Nudge, ...]: ...
    async def page_at(self, chat_id: int, message_id: int) -> NudgePage | None: ...
    async def pages(self, nudge_id: NudgeId) -> tuple[NudgePage, ...]: ...
    async def pages_for_occurrence(self, occurrence_id: OccurrenceId) -> tuple[NudgePage, ...]: ...
    async def last_message_at(self, member_id: MemberId) -> datetime | None: ...
    async def open_alerts(self, on: date, plant_id: PlantId | None = None) -> tuple[Nudge, ...]: ...
    async def care_days_per_week(self, until: date, weeks: int = 8) -> tuple[WeekCareDays, ...]: ...
    async def acknowledge(self, nudge_id: NudgeId, actor: Actor) -> Nudge: ...
```

1. **create** writes one `nudges` row (state `planned`) and one `pending` delivery (attempts 0) per recipient, in one transaction. If `idempotency_key` exists, it returns that nudge unchanged and writes nothing, whatever the new content, release time or recipients. Errors: `ValidationFailed("idempotency_key", "format")` (not matching `KEY_PATTERN`), `ValidationFailed("content", "kind_mismatch")` (`content.kind != kind`), `ValidationFailed("release_at", "naive")`, `ValidationFailed("recipients", "duplicate")`; `NotFound` for an unknown plant or member.
2. **revise** (state `planned` only) replaces content and `release_at` and adds a `pending` delivery for each recipient that has none; existing deliveries are kept, never removed. On a `released` or `cancelled` nudge: `Conflict("not_planned", current=nudge)`. Same validation errors as create.
3. **cancel** moves `planned` to `cancelled` with `cancel_reason`, and every `pending` delivery to `skipped` with the same reason. A second cancel returns the nudge unchanged. On a `released` nudge: `Conflict("released", current=nudge)`. A cancelled key is never reused: no second nudge with that key can exist.
4. **release** moves `planned` to `released` and emits `nudge_released` in the same transaction. On a `released` nudge it returns it unchanged and emits nothing. On a `cancelled` nudge: `Conflict("cancelled", current=nudge)`.
5. **due_nudges(now)**: nudges in state `planned` with `release_at <= now`, ordered by `release_at` then ID.
6. **due_deliveries(now)**: deliveries of `released` nudges that are `pending`, or `uncertain` with `attempts == 1` and `last_attempt_at + DEFAULTS.nudge_retry_delay <= now`. Never `sent`, `failed`, `skipped`, or `uncertain` with `attempts == 2`. Ordered by nudge `release_at`, nudge ID, member ID.
7. **begin_attempt** records that an attempt starts, before the sink is called: state `uncertain`, `attempts + 1`, `last_attempt_at = now`. Allowed on `pending` and on `uncertain` with `attempts == 1`; otherwise `Conflict("not_due", current=delivery)`. So a delivery is handed to the sink at most twice, even across a crash: a crash after `begin_attempt` leaves it `uncertain`, retried once.
8. **record_outcome** (state `uncertain` only, i.e. after `begin_attempt`, or `skipped` with reason `not_member` and attempts 1, i.e. the member was removed while the send ran: then it records the pages and the state stays `skipped` (QA round 8); otherwise `Conflict("not_in_flight", current=delivery)`): `DeliverySent` gives `sent` with `sent_at = now`; `DeliveryFailed` gives `failed` with its reason; `DeliveryUncertain` leaves `uncertain`. In the same transaction it records the outcome's pages as `nudge_pages` rows with `sent_at = now`; a `page_no` already recorded for that nudge and member keeps its first row. `DeliverySent` with no page: `ValidationFailed("pages", "empty")`. A `DeliveryFailed` reason other than `blocked`, `chat_not_found`, `rejected`: `ValidationFailed("reason", "not_a_failure")`.
9. **skip** moves a `pending` delivery, or an `uncertain` one awaiting its retry (`attempts == 1`), to `skipped` with the reason (`attempts` unchanged). On a `skipped` delivery it returns it unchanged. On `sent`, `failed` or `uncertain` with `attempts == 2`: `Conflict("final", current=delivery)`.
10. **skip_member** skips, with reason `not_member`, every delivery of that member that `skip` accepts, across all nudges, and returns their IDs in ID order. A repeat returns `()`. Called on `member_removed`.
11. **get** raises `NotFound` for an unknown ID. **deliveries** lists a nudge's deliveries by member ID, each with its pages.
12. **nudges_on** lists nudges with that `local_date` (and kind, when given), any state, by ID. **released_care_messages** lists the care messages in state `released` with `local_date` on or after `since`, by local date then ID (lapse counting, §7 rule 9; QA round 3).
13. **page_at**, **pages**, **pages_for_occurrence** return recorded pages only (the message exists in Telegram as far as we know). `pages_for_occurrence` returns every page, of any nudge and any member, whose `occurrence_ids` contains it, ordered by nudge ID, member ID, page number. `page_at` returns None for a message that is not a nudge page.
14. **plant_ids of a page**: for care messages and evening reminders, the distinct `plant_id`s of the content's items and soil-walk links whose occurrences are pinned to that page, in display order; for urgent alerts, the content's `plant_ids`; for claim questions, its plant; for admin notices with `NoRecipientPayload`, its plant; otherwise `()`. This is what plant chat offers when someone replies to the page.
15. **last_message_at**: the latest `sent_at` of the member's `sent` deliveries of any kind, or None. `uncertain`, `failed` and `skipped` deliveries do not count.
16. **open_alerts(on, plant_id)**: `urgent_alert` nudges not `cancelled`, not acknowledged, with `on - (DEFAULTS.alert_open_days - 1) days <= local_date <= on`, and, when `plant_id` is given, with that plant in `content.plant_ids`. Ordered by ID. This is the one definition of "open urgent alert" (`Engine.attention`, the `urgent` entries of `GuardedAdvice.alerts`, `CareItem.alert`).
17. **care_days_per_week(until, weeks)**: exactly `weeks` entries, oldest first, the last being the Monday-to-Sunday week containing `until`. `care_days` counts the local dates in that week that have a `care_message` in state `released`. `ValidationFailed("weeks", "range")` unless `1 <= weeks <= 52`.
18. **acknowledge** (admin or helper; system and stranger `PermissionDenied`): on an `urgent_alert` not yet acknowledged, stores `acknowledged_at = now` and `acknowledged_by` and emits `nudge_acknowledged` in the same transaction; every copy then shows who. If already acknowledged it returns the nudge unchanged with the first acknowledger and emits nothing. Other kinds: `Refused("not_an_alert")`. Allowed in any state except `cancelled` (`Refused("cancelled")`).
19. Methods that take an ID raise `NotFound` for an unknown one. Instants returned are aware UTC; `now` is the injected clock's.

## Protocol: UrgentAlerts

Provided by the engine (T37). Consumers: care (T34: `frost`, `heat`, `gust` from `Weather.outdoor_alerts` on `weather_synced`; `pests_nearby` on a neighbour's finding; `care-advisor.md`), the engine itself (T37: `overdue_trouble`).

```python
class UrgentAlerts(Protocol):
    async def raise_alert(self, key: str, kind: UrgentAlertKind, plant_ids: tuple[PlantId, ...], payload: AlertPayload) -> Nudge: ...
```

1. Creates one `urgent_alert` nudge with idempotency key `urgent_alert:<key>`, `plant_id` = the plant when `plant_ids` has one entry, else `None` (so purging one plant of a multi-plant alert keeps the alert for the others; QA round 8), content `UrgentAlertContent(key, plant_ids, payload, raised_at=now)`, `local_date` = today (household-local), recipients `Users.recipients(urgent_alerts)` at raising, and `release_at` from §2: `now` for `frost`, `quiet_end_after(now)` for every other kind. It ignores the cut-off and never waits for evaluation.
2. **Idempotent per key.** A key raised before returns the existing nudge unchanged (its first payload, recipients and release time), whatever its state, and creates nothing.
3. The caller decides urgency: only alerts that need a person now are raised. An outdoor alert with `urgent` false (first qualifying hour more than `DEFAULTS.frost_urgent_within`, 12 h, away) is not raised; it feeds evaluation through `weather_alert` (`events.md`).
4. Errors: `ValidationFailed("key", "format")` (not matching `KEY_PATTERN` or longer than 180 characters, so the prefixed key fits), `ValidationFailed("plant_ids", "empty")`, `ValidationFailed("plant_ids", "duplicate")`, `ValidationFailed("payload", "kind_mismatch")` (`payload.kind != kind`), `NotFound` for an unknown plant.
5. Key formats (callers use these so repeats dedupe): `frost:<plant_id>:<local date>`, `heat:<plant_id>:<local date>`, `gust:<plant_id>:<local date>`, `OutdoorAlert.key` (`light-weather.md`: the household date of the first qualifying hour), except that one continuing episode keeps the key it started with (`care-advisor.md`, the `weather_alert` duty), so one cold night is one alert; `overdue_trouble:<occurrence_id>` (once per occurrence); `pests_nearby:<plant_id>:<source_plant_id>` (once per infested plant and neighbour).

## Protocol: AdminNotices

Provided by the engine (T37). Consumers: ai (T51: `spend_threshold`, from its own subscriber on `spend_threshold_crossed`), the engine itself (T37: `no_recipient`), any package reporting a `system_problem`.

```python
class AdminNotices(Protocol):
    async def notice(self, key: str, kind: AdminNoticeKind, payload: NoticePayload) -> Nudge: ...
```

1. Creates one `admin_notice` nudge with idempotency key `admin_notice:<key>`, `plant_id` None, content `AdminNoticeContent(key, payload, raised_at=now)`, `local_date` = today, one recipient: the admin (`Users.recipients(always_on)`), whatever the admin's switches, and `release_at = quiet_end_after(now)`. It ignores the cut-off.
2. **Idempotent per key**, as `raise_alert` rule 2.
3. Errors: as `raise_alert` rule 4 for `key` and `payload` (`ValidationFailed("payload", "kind_mismatch")` when `payload.kind != kind`).
4. Key formats: `spend_threshold:<YYYY-MM>`; `no_recipient:<occurrence_id>:<since as UTC YYYYMMDDTHHMMSSZ>`; `system_problem:<code>:<local date>` (at most one per problem code a day).

## Protocol: NudgeSink

Provided by the bot (T40). Its only caller is the engine's release job (T37).

```python
class NudgeSink(Protocol):
    async def deliver(self, nudge: Nudge, delivery: Delivery) -> DeliveryOutcome: ...
```

1. Sends one recipient's copy: renders the content with current state (§3), splits it into pages (§6), and sends each page to `chat_id = Users.member(delivery.member_id).telegram_user_id` through the bot's Telegram transport, in page order. It sends only the items not already pinned to `delivery.pages` (a retry after a partial send), numbering new pages after the highest recorded `page_no`.
2. **No rules of its own.** It does not check eligibility, quiet hours, the cut-off or whether the nudge is still wanted; the release job has decided. It never writes to `NudgeStore` and never records care.
3. **Timeout and outcome.** Each page goes out with `TelegramOut.send(chat_id, view, retry_after=False)` (`bot-framework.md` §9.2), so a 429 is never retried inside the call; each request has the `DEFAULTS.delivery_timeout` (10 s) timeout. All pages sent: `DeliverySent(pages)`. A page whose `SendResult` has state `uncertain` (a timeout, or `error = "retry_after"`), or state `failed` with `error = "network"`: stop and return `DeliveryUncertain(pages confirmed so far)`. Any other `failed` result stops too and returns, with the pages confirmed so far: `error = "forbidden"` (the member blocked the bot) `DeliveryFailed(DeliveryReason.blocked)`; `error = "chat_not_found"` `DeliveryFailed(DeliveryReason.chat_not_found)`; any other error `DeliveryFailed(DeliveryReason.rejected)`. It never retries within a call. A nudge's pages after the first (`page_no` > 1, including new pages of a retry; care messages and evening reminders are the ones that have several) go out with `silent=True`, through `send` and through the rich variant alike, so only page 1 notifies (owner decision 2026-12-15, QA round 3 choices).
4. It does not raise for Telegram errors. If it raises anyway, the release job logs the exception type, leaves the delivery `uncertain`, and the store's rules retry it once.
5. **MessageMap.** For an `urgent_alert` it calls `MessageMap.record(chat_id, message_id, nudge.plant_id)` for each page sent. No other kind is ever recorded in `MessageMap`.
6. No photo or banner image is attached to any nudge. Rendering makes zero AI calls.
7. With the `TG_RICH_MESSAGES` flag on, a variant may be sent as a rich message; on any API error it falls back to the HTML version within the same call. Outcome and page rules are the same.

## 5. The release job and the delivery state machine

The release job (`engine.release`, `EveryTick`, T37; `engine.md` §5) is the only caller of `NudgeSink.deliver`. Each tick, in this order:

1. For each of `due_nudges(now)`:
   - a cut-off kind with `now >= cutoff(local_date)`: `cancel(cut_off)`. Its items stay open and are planned into the next morning's care message (`care-rules.md` §7 rule 9): the next day is a care day for those items even if no other rule makes it one (§7 rule 1).
   - a `care_message`, `evening_reminder` or `claim_question` none of whose occurrences is still open or snoozed, an `overdue_trouble` alert whose occurrence is no longer open or snoozed, or a `claim_question` whose occurrence's claim is no longer the claimant's with state `expired_unconfirmed`: `cancel(nothing_open)`.
   - a `quiet_week_note` while `quiet_week_note_on` is false: `cancel(switch_off)`.
   - a routine kind whose `now` lies inside quiet hours: left `planned` (defensive; §2 never plans one there).
   - otherwise `release`; for a care message with `report_month`, then `CareAdvisor.mark_announced(report_month)`.
2. For each of `due_deliveries(now)`:
   - a `pending` delivery of a cut-off kind with `now >= cutoff(local_date)`: `skip(cut_off)`.
   - recipient not eligible (§1 rule 2): `skip(not_member)` if no longer a member, else `skip(switch_off)`.
   - otherwise `begin_attempt`, then `deliver`, then `record_outcome`.
   A retry of an `uncertain` delivery is exempt from the cut-off and quiet hours (it follows its first attempt by about `DEFAULTS.nudge_retry_delay`), but not from the eligibility check.

States of a delivery:

| From | Event | To |
|---|---|---|
| (none) | `create`, `revise` adds a recipient | `pending`, attempts 0 |
| `pending` | not eligible, cut-off, nudge cancelled, member removed | `skipped` (reason) |
| `pending` | `begin_attempt` | `uncertain`, attempts 1 |
| `uncertain` | outcome sent / failed / uncertain | `sent` / `failed` / `uncertain` |
| `uncertain`, attempts 1 | member removed | `skipped` (`not_member`; attempts stays 1) |
| `uncertain`, attempts 1, `DEFAULTS.nudge_retry_delay` passed | not eligible | `skipped` (reason; attempts stays 1) |
| `uncertain`, attempts 1, `DEFAULTS.nudge_retry_delay` passed | `begin_attempt` | `uncertain`, attempts 2 |

Final: `sent`, `failed`, `skipped`, and `uncertain` with attempts 2 (handed over twice, never confirmed; left as it is). A `failed` delivery is never retried. A recipient already `sent` is never sent again, so a crash between two recipients delivers the second after restart and does not resend the first.

States of a nudge: `planned` → `released` (release job) or `cancelled` (cut-off, nothing open, switch off). `released` and `cancelled` are final.

## 6. Paging (bot)

1. A care message or evening reminder is split into pages by `rendered_length` (UTF-16 units, `bot-framework.md`). No page text exceeds 4,096 units. Nothing is truncated; splits fall only between items (and after the header).
2. **Sized for the longest state.** When splitting, each item counts at its longest possible form: its rendered line(s) plus a done-by line and a claim line, each computed with a 64-character display name (the member-name limit, `domain.md` §6). So adding "done by" and "claimed by" lines later always fits.
3. The header (title with the date, weather line, any `care_message_lines` lines, the report line) is on page 1 only.
4. **Pinned.** Each item, and each soil-walk link with its occurrences, is pinned to the page it was first sent on, recorded as that page's `occurrence_ids`. Its button is on that page. A `MoreLink` is pinned the same way: its occurrences are recorded on the page that carries its button, and the list it opens shows exactly those occurrences (owner decision 2026-12-15, per-plant cap). A re-render of a page shows exactly its pinned occurrences, from `NudgeStore.pages` or `pages_for_occurrence`, never re-splitting.
5. **Compact fallback.** If Telegram still rejects an edit of a page as too long, that page re-renders its items in compact form ("3. Calathea - done by Anna").
6. **Re-rendering.** After any change to an occurrence on a sent page (completion, undo, claim, snooze, re-date, care logged elsewhere), the bot re-renders every page from `pages_for_occurrence` through the render queue; after `nudge_acknowledged`, every page from `pages(nudge_id)`. A page whose message no longer exists, or whose chat blocked the bot, is skipped quietly and does not stop the others. A page sent to a member who has since been removed is never re-rendered: the removal stubs it once (`bot-framework.md`), and later changes edit only the remaining members' copies.
7. Urgent alerts, quiet-week notes, claim questions and admin notices are one page each.

## 7. Planning rules (engine, T37)

Care days, windows, must-do and escalation follow `care-rules.md` §7; the care-day test is `care_days(...)` (`engine.md`). This section fixes what the nudge store sees. The jobs are the engine's (`engine.md` §5): `engine.plan`, `engine.release`, `engine.evening_reminder`, `engine.escalate`, `engine.quiet_week`, `engine.expire_claims`.

1. **Care message** (`engine.plan`, after `engine.evaluate` and again on `evaluation_completed`). For local date D, once evaluation of D has completed (§2 rule 2) and D is a care day: create `care_message:<D>` (§3 content, §2 release). While it is `planned`, planning re-runs on the events in §8 and `revise`s it. Once released, items that arise later that day wait: must-do ones go into the evening reminder, others to the next care day. If no care message exists for D yet, a must-do item arising before `cutoff(D)` (for example a ready-reading watering) makes D a care day and its care message is created and released at once. A care message cancelled at the cut-off or for `nothing_open` ends D's care message: none other is sent that day. The items of a care message cancelled at the cut-off make D + 1 a care day and go into `care_message:<D + 1>`, even if no other rule makes D + 1 a care day.
2. **Evening reminder** (`engine.evening_reminder`). At `local(D, evening_reminder_time)`, if must-do items are open: create `evening_reminder:<D>` for the care-messages recipients, excluding each member whose `care_message:<D>` delivery has `sent_at` (or, when `uncertain`, `last_attempt_at`) less than `DEFAULTS.reminder_gap` before the reminder's `release_at`. No recipient left: no nudge.
3. **Escalation** (`engine.escalate`, and on the events of §8). An open or snoozed occurrence, other than a `photo_request`, `risk_fix`, `intake_question` or `seasonal_advice` (owner decision 2026-12-15, QA round 3 choices), of a plant whose status is `stressed` or `critical`, with D ≥ `original_latest_on + DEFAULTS.escalate_after` (2 days), raises `overdue_trouble:<occurrence_id>` through `UrgentAlerts` (once per occurrence, by the key). Snoozes never move `original_latest_on`.
4. **Quiet-week note** (`engine.quiet_week`). At `local(D, care_round_time)`, once evaluation of D has completed (§2 rule 2), for each member with care messages on while `quiet_week_note_on` is true: let L be the local date of `last_message_at(member)`, or of the member's `joined_at` when None. If `(D - L).days >= DEFAULTS.quiet_week_days + 1` (7 silent days, note on the eighth), no open or snoozed occurrence in the household has `latest_on < D`, and the member gets no care message for D: create `quiet_week_note:<D>:<member_id>` with `Engine.upcoming(D)`'s next care day and plant count. The note is itself a message, so it ends the stretch.
5. **Claim question.** The `engine.expire_claims` job calls `Tasks.expire_claims(now)`. On `claim_expired`, for each `(occurrence_id, plant_id, member_id)` whose claimant is eligible for `care_messages`: read the claim with `Tasks.get` and create `claim_question:<occurrence_id>:<claimed_at>` for that member only (§2 release).
6. **Nobody to tell.** A must-do item open while `Users.recipients(care_messages)` is empty: let `since` be the later of the start of the item's latest day (`local(latest_on, 00:00)`) and the instant the recipient list last became empty (kept in the engine's `package_state` key `no_recipient_since`, `{"since": <UTC ISO> | null}`, null while the list is not empty; `domain.md` §8). At `since + DEFAULTS.no_recipient_notice_after` (48 h) and not before, `AdminNotices.notice(no_recipient:<occurrence_id>:<since>, no_recipient, NoRecipientPayload)`. When someone becomes eligible and later the list is empty again, `since` is new, so the item may be noticed again; otherwise the key prevents a repeat.
7. **Idempotency.** Every nudge is created by its §1 key, so running planning twice for the same event creates one nudge and one delivery per recipient.
8. **Failure isolation.** A plant whose evaluation failed is planned like any other from its occurrences (its advice is the guarded "check first"); an error planning one nudge does not stop urgent alerts or other nudges.
9. **Lapse and cadence questions** (owner decision 2026-12-14, QA round 3; delivery, cut-over and cap (QA round 3 fixes, 2026-12-15)). Planning applies `care-rules.md` §7 rule 11 before it builds a care message: it counts each open item's ignored rounds from the released care messages of the nudge store (`released_care_messages`) that have a `sent` delivery (`deliveries`) and fall on or after the engine's cut-over day, lapses the items that reached 3, leaves them out, and puts at most 2 waiting cadence questions, oldest first, into `cadence_questions`; each stays waiting in the engine's `package_state` until a care message carrying it has a `sent` delivery. Lapsed items and cadence questions never make a care day by themselves. The bot shows each question after the room walk as one line with three buttons (Keep, Half as often, Stop for this plant; callback data within 64 bytes); questions that do not fit a page go on further pages, so no page ever exceeds 4,096 units or 100 buttons (rule 1; `bot-framework.md` §3 rule 4). A question delivered but never answered waits again at that chore's next lapse (`care-rules.md` §7 rule 11) (owner decision 2026-12-15, QA round 3 choices).

## 8. Events

Emitted (by the engine, through `NudgeStore`; `events.md`):

| Event | Payload | When |
|---|---|---|
| `nudge_released` | nudge_id, kind, local_date | `release` moves a nudge to `released` |
| `nudge_acknowledged` | nudge_id, member_id | the first `acknowledge` of an alert |

Consumed:

| Consumer | Events | Purpose |
|---|---|---|
| engine (T37) | `evaluation_completed` (trigger; readiness is the engine's completed marker, §2 rule 2), `occurrence_created`, `occurrence_redated`, `occurrence_resolved`, `occurrence_snoozed`, `bulk_completed`, `reading_recorded`, `voided`, `status_changed`, `plant_archived`, `settings_changed`, `switches_changed` | re-plan `planned` nudges, escalation, the no-recipient clock |
| engine (T37) | `claim_expired` | claim questions |
| engine (T37) | `member_removed` | `skip_member` |
| bot (T40) | `occurrence_resolved`, `occurrence_redated`, `occurrence_snoozed`, `bulk_completed`, `care_logged`, `reading_recorded`, `voided`, `placement_changed`, `plant_facts_changed`, `fact_state_changed`, `plant_archived`, `claim_made`, `claim_released`, `claim_expired`, `member_removed`, `nudge_acknowledged` | re-render every page that shows the occurrence or nudge (§6 rule 6) |
| care (T34) | `weather_synced` | `UrgentAlerts.raise_alert` for frost, heat, gust |
| ai (T51) | `spend_threshold_crossed` | `AdminNotices.notice(spend_threshold:<month>, ...)` |

Every handler tolerates a repeat (keys, state checks).

## 9. Constants

| Value | Default | Home |
|---|---|---|
| Care-round, evening-reminder, cut-off times; quiet hours; quiet-week note on | 08:00, 19:00, 20:00, 22:00–07:00, on | household settings (`services.md` `HouseholdSettings`) |
| Reminder gap after a care message | 3 h | `DEFAULTS.reminder_gap` |
| Escalation after the original latest day | 2 days | `DEFAULTS.escalate_after` |
| No eligible recipient before an admin notice | 48 h | `DEFAULTS.no_recipient_notice_after` |
| Silent days before a quiet-week note | 7 days | `DEFAULTS.quiet_week_days` |
| Claim expiry | 2 h | `DEFAULTS.claim_ttl` |
| Telegram request timeout in the sink | 10 s | `DEFAULTS.delivery_timeout` |
| Retries of an uncertain delivery | 1 | `DEFAULTS.delivery_retries` (the store's "attempts at most 2") |
| Retry delay | 60 s, starting value | `DEFAULTS.nudge_retry_delay` |
| Alert open window | 3 days (its date and the next 2), starting value | `DEFAULTS.alert_open_days` |
| First checks before soil-walk links | more than 5, starting value | `DEFAULTS.soil_walk_threshold` |
| Items a plant shows before a More button | 3 (owner decision 2026-12-15) | `DEFAULTS.items_per_plant` |
| Frost margin, urgency horizon | 2.0 °C, 12 h | `DEFAULTS.frost_margin_c`, `DEFAULTS.frost_urgent_within` (applied by `Weather.outdoor_alerts`) |
| Alert, notice and idempotency key format | 1–200 characters of `A–Z a–z 0–9 _ : . -` | `KEY_PATTERN` (`plantnurse.domain.nudges`, §4) |

## 10. Conformance (`tests/contracts/nudges.py`)

The suites use the canonical household, a `ManualClock` in Europe/Berlin and default settings. `arrange` sets switches, creates occurrences and, for the sink, scripts the transport.

**NudgeStoreConformance**
1. `create` gives state `planned` and one `pending` delivery per recipient with attempts 0; the same key again returns the same nudge unchanged and adds no delivery, even with other content and recipients.
2. Content of every kind round-trips equal through `get`.
3. Each validation error of rule 1; `get` of an unknown ID raises `NotFound`.
4. `revise` replaces content and release time and adds a delivery for a new recipient; on a released nudge it raises `Conflict`.
5. `due_nudges` returns a planned nudge at its `release_at` and not one second before.
6. `release` emits `nudge_released` once; a second release emits nothing; release of a cancelled nudge raises `Conflict`.
7. `cancel` skips pending deliveries with the reason; cancel of a released nudge raises `Conflict`; a cancelled key stays used.
8. `due_deliveries` returns pending deliveries of released nudges only; after `begin_attempt` and an uncertain outcome the delivery is absent until `DEFAULTS.nudge_retry_delay` has passed and present after; after a second attempt it never returns.
9. `begin_attempt` three times on one delivery: the third raises `Conflict("not_due")`. A crash simulated after `begin_attempt` (no outcome) leaves it `uncertain` and due once after `DEFAULTS.nudge_retry_delay`.
10. `record_outcome`: sent stores `sent_at` and pages; failed stores the reason; on a pending delivery raises `Conflict`; a page number recorded twice keeps the first row.
11. `skip` on a sent delivery raises `Conflict`; `skip_member` skips that member's pending and awaiting-retry deliveries across two nudges, leaves another member's alone, and returns `()` when repeated.
12. `page_at` returns the page with `plant_ids` as rule 14; an unknown message returns None. `pages_for_occurrence` finds the pages of two members' copies.
13. `nudges_on` filters by date and kind.
14. `last_message_at` is the latest `sent_at` of sent deliveries; an uncertain delivery does not change it; None for a member with none.
15. `acknowledge` by a helper sets who and when and emits `nudge_acknowledged` once; a second acknowledge by the admin keeps the helper; a care message raises `Refused("not_an_alert")`; the system actor and a stranger raise `PermissionDenied`.
16. `open_alerts` includes an unacknowledged alert on its date and two days later, not three days later, not after acknowledgement, and filters by plant.
17. `care_days_per_week(until, 8)` returns 8 Monday-started weeks, oldest first, counting released care messages only (a cancelled one is not counted).

**UrgentAlertsConformance**
1. One nudge with key `urgent_alert:<key>`, `plant_id` the plant when `plant_ids` has one entry, else `None`, and one pending delivery per member with urgent alerts on; none for a member with only care messages on.
2. The same key twice returns the same nudge; one nudge exists.
3. Raised at 23:00: `frost` has `release_at` 23:00; `pests_nearby` and `overdue_trouble` have 07:00 the next day. Raised at 21:00 (after the cut-off, before quiet hours): `release_at` 21:00.
4. With every member's urgent alerts off, the nudge exists with no deliveries.
5. The validation errors of rule 4; an unknown plant raises `NotFound`.

**AdminNoticesConformance**
1. One nudge with key `admin_notice:<key>` and one delivery, to the admin, with both of the admin's switches off.
2. Idempotent per key.
3. Raised at 23:00: `release_at` 07:00 next day; at 21:00: 21:00.
4. `payload.kind != kind` raises `ValidationFailed`.

**NudgeSinkConformance**
1. A care message with items in two rooms, a soil-walk link and a photo request returns `DeliverySent`; the pages' `occurrence_ids` together hold every occurrence of the content exactly once; page numbers run 1..k; every `chat_id` is the member's Telegram user ID.
2. One transport send per page; nothing is resent within the call.
3. A scripted timeout returns `DeliveryUncertain`; a scripted forbidden error returns `DeliveryFailed("blocked")`.
4. At 23:30, and for a member with every switch off, it still sends (no rules of its own).
5. An urgent alert is recorded in `MessageMap` for its subject plant; a care message and an evening reminder are not.
6. With `delivery.pages` holding page 1, it sends only the items not on page 1, numbered from page 2.
7. Zero AI calls (asserted on the AI fake).

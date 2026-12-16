# Events

Code: `plantnurse.events` (T01): the `Event` base model (frozen; `event_id: int | None`, `occurred_at: datetime`; a class variable `event_type: ClassVar[str]` naming the event), a type registry so the dispatcher can rebuild a stored event from `event_type` and its JSON payload, the `emit`/`subscribe` API and the dispatcher; T01 tests them with test-only event classes. `plantnurse.domain.events` (T02b): one frozen model per event below, subclassing `Event`, named PascalCase of the event name plus `Event` (`care_logged` gives `CareLoggedEvent`), with `event_type` equal to the event name and the fields exactly as the class blocks in §2 give them (types from `plantnurse.domain`), plus `ExpiredClaim`. Table: `outbox` and `outbox_deliveries` (`domain.md`).

## 1. Rules

1. **Transactional.** `emit(session, event)` writes the event into the caller's open transaction. The change and its event commit together or not at all.
2. **Durable, at-least-once.** The dispatcher delivers committed events in outbox order to every subscriber of their type, tracking delivery per subscriber. It runs after each commit that emitted events and on every scheduler tick; at startup everything pending is replayed before the loops start. A failing handler is retried with backoff (1 s, 5 s, 30 s, 2 min) up to 5 attempts (`DEFAULTS.outbox_attempts`), then marked failed and logged at error level with the event ID, type and subscriber name. A failure never blocks other subscribers or later events. A handler still running after `DEFAULTS.outbox_handler_timeout` (30 min, a hang guard well above the longest AI route with its retries) is cancelled and counts as a failed attempt. **A subscriber sees only events emitted after it first existed:** the first time the dispatcher sees a subscriber name it records the highest outbox ID at that moment in `package_state` (package `foundation`, key `subscriber_from:<name>`), and outbox rows at or below it get no delivery for that subscriber; a renamed subscriber is a new one. The floor is 0 when the database holds no `subscriber_from:` key yet (a fresh install: every subscriber exists before any event) and when the subscriber already has delivery rows. `App.prepare` records the floors right after migration, before any startup hook can emit. A subscriber registered at run time, after the floors were recorded, gets as its floor the dispatcher's highest scheduled outbox ID at the moment it subscribes, so every event emitted after it subscribed reaches it (QA 2026-12-06).
3. **The subscriber rule.** A handler may receive the same event more than once and must reach the same end state (use the event ID, an idempotency key, or a state check). A handler never assumes another subscriber has already run, and never relies on delivery order across different event types: where order matters, read current state through the owner's protocol.
4. **Naming.** `subscribe(EventType, "<package>.<purpose>", handler)`; subscriber names are unique. Handlers are `async def handler(event: EventType) -> None` and open their own transactions.
5. **Payload rules.** IDs and enum values only, never user-written text. Every event carries `event_id` (the outbox ID, filled on delivery) and `occurred_at` (UTC, the clock's now at emit).
6. **Who emits.** Only the package that owns the change emits its event. Services emits exactly one event per mutating call (`services.md` §1), except `ensure_admin`, which adds one `member_updated` per admin it demotes (`services.md` Users rule 3); its clean-up job writes one event per record it removes. Records resolved or released as a side effect of a call are listed in that call's event, never as an event of their own.

## 2. Events

Each section gives the payload classes (fields after the base fields `event_id` and `occurred_at`; the comment names the event) and a table of who emits each event and who consumes it. "Subscribers" lists the known consumers; any package may subscribe. Every event any contract emits or consumes is listed here. Money values are `Decimal`, written as decimal strings in JSON.

### Users and household (services)

```python
class MemberJoinedEvent(Event):           # member_joined
    member_id: MemberId
    role: Role

class MemberUpdatedEvent(Event):          # member_updated
    member_id: MemberId

class InviteCreatedEvent(Event):          # invite_created
    invite_id: InviteId

class InviteRevokedEvent(Event):          # invite_revoked
    invite_id: InviteId

class MemberRemovedEvent(Event):          # member_removed
    member_id: MemberId
    telegram_user_id: int
    purge_conversations: bool
    released_occurrence_ids: tuple[OccurrenceId, ...]   # occurrences whose claim by this member the removal released

class PurgeRequestedEvent(Event):         # purge_requested
    member_id: MemberId

class SwitchesChangedEvent(Event):        # switches_changed
    member_id: MemberId
    care_messages_on: bool
    urgent_alerts_on: bool

class SettingsChangedEvent(Event):        # settings_changed
    fields: tuple[str, ...]               # names of the HouseholdSettings fields that changed
    revision: int                         # HouseholdSettings.revision after the change

class LocationChangedEvent(Event):        # location_changed
    location_id: LocationId | None        # None: the location was cleared
```

| Event | Emitted by | Subscribers |
|---|---|---|
| `member_joined` | `ensure_admin`, `redeem_invite` | — (the redeem handler sends the welcome itself) |
| `member_updated` | `ensure_admin`, `touch_profile` | — |
| `invite_created` | `create_invite` | — |
| `invite_revoked` | `revoke_invite` | — |
| `member_removed` | `remove_member` | bot (stubs on their messages, `clear_chat`), ai (end sessions; purge when the flag is set), engine (skip their pending deliveries) |
| `purge_requested` | `request_conversation_purge` | ai (delete transcripts and summaries) |
| `switches_changed` | `set_switches` | engine (re-plan; eligibility is re-checked at send time anyway) |
| `settings_changed` | `update_settings` | engine (job times, planning), ai (spend threshold) |
| `location_changed` | `set_location`, `clear_location` | weather (sync, archive), weather pipeline (heatmaps) |

### Inventory and photos (services)

```python
class RoomCreatedEvent(Event):            # room_created
    room_id: RoomId

class RoomChangedEvent(Event):            # room_changed
    room_id: RoomId
    revision: int                         # the room's new revision
    removed_window_ids: tuple[WindowId, ...]

class PlantCreatedEvent(Event):           # plant_created
    plant_id: PlantId
    room_id: RoomId
    added_by: MemberId

class PlantFactsChangedEvent(Event):      # plant_facts_changed
    plant_id: PlantId
    fields: tuple[str, ...]               # names of the PlantFactsUpdate fields that changed
    resolved_occurrence_ids: tuple[OccurrenceId, ...]   # the intake question the call answered (services.md Inventory rule 9)

class SpeciesSetEvent(Event):             # species_set
    plant_id: PlantId
    species_key: SpeciesKey | None
    previous_key: SpeciesKey | None
    confirmed: bool

class PlacementChangedEvent(Event):       # placement_changed
    plant_id: PlantId
    placement_id: PlacementId
    room_id: RoomId
    previous_room_id: RoomId              # the room of the placement it replaced; never None, because create_plant makes the first placement and emits plant_created instead; equal to room_id for set_spot and set_height
    outdoor: bool
    effective_from: datetime
    resolved_occurrence_ids: tuple[OccurrenceId, ...]   # the intake question the call answered

class FactStateChangedEvent(Event):       # fact_state_changed
    plant_id: PlantId
    fact: LazyFact
    state: FactState
    resolved_occurrence_ids: tuple[OccurrenceId, ...]   # the intake question the call answered

class PlantArchivedEvent(Event):          # plant_archived
    plant_id: PlantId
    cancelled_occurrence_ids: tuple[OccurrenceId, ...]  # the open and snoozed occurrences archiving cancelled

class PlantRestoredEvent(Event):          # plant_restored
    plant_id: PlantId

class PlantPurgedEvent(Event):            # plant_purged
    plant_id: PlantId
    blob_hashes: tuple[str, ...]          # every copy hash (original and derived) of the blobs the purge deleted

class PhotoAddedEvent(Event):             # photo_added
    attachment_id: AttachmentId
    plant_id: PlantId | None              # None: an intake upload
    source: PhotoSource
    uploader_id: MemberId

class PhotoLinkedEvent(Event):            # photo_linked
    attachment_ids: tuple[AttachmentId, ...]   # the attachments this call linked
    plant_id: PlantId

class PhotoDeletedEvent(Event):           # photo_deleted
    attachment_id: AttachmentId
    plant_id: PlantId | None
    blob_hashes: tuple[str, ...]          # the original and every derived copy of the attachment's blob
    blob_deleted: bool                    # False: another attachment still uses the blob
```

| Event | Emitted by | Subscribers |
|---|---|---|
| `room_created` | `create_room`, `quick_room`, `quick_outdoor` | weather pipeline |
| `room_changed` | `save_room` | weather pipeline (rebuild tables, queue heatmap), care (risks) |
| `plant_created` | `create_plant` | engine (on-demand evaluation, first check), care (risks, pest watch), ai (dossier) |
| `plant_facts_changed` | `update_facts` | engine (re-evaluate, intake questions), care (risks, pest watch), ai (dossier), bot (re-render pages of resolved items) |
| `species_set` | `set_species` | engine, care (risks), ai (dossier; profile pre-generation) |
| `placement_changed` | `set_spot`, `set_height`, `place` | weather pipeline (tables, heatmaps of both rooms), engine (re-evaluate, intake questions), care (risks), ai (dossier), bot (re-render pages of resolved items) |
| `fact_state_changed` | `set_fact_state` | engine (intake questions), bot (re-render pages of resolved items) |
| `plant_archived` | `archive` | engine (skip nudge items; no new occurrences), care (close risks and protocols), weather pipeline (stop computing; heatmap of its room), bot (re-render pages of cancelled items) |
| `plant_restored` | `restore` | engine (occurrences again), care, weather pipeline (resume computing; heatmap of its room) |
| `plant_purged` | `purge` | every package that keeps files, in-process state or `package_state` keys about the plant: ai, render, bot, care, engine, weather pipeline (also re-checks indoor heatmaps) |
| `photo_added` | `Photos.add` | engine (re-evaluate) |
| `photo_linked` | `Photos.link` | engine (re-evaluate) |
| `photo_deleted` | `Photos.delete`, job `services.photo_cleanup` | ai (discard analyses built on those hashes; end chat sessions that sent that attachment), render |

### Care, health, notes (services)

```python
class CareLoggedEvent(Event):             # care_logged
    entry_id: CareEntryId
    plant_id: PlantId
    kind: CareKind
    origin: CareOrigin
    approximate: bool
    member_id: MemberId                   # who acted
    resolved_occurrence_ids: tuple[OccurrenceId, ...]
    care_state_revision: int

class ReadingRecordedEvent(Event):        # reading_recorded
    reading_id: ReadingId
    plant_id: PlantId
    meaning: ReadingMeaning
    opened_watering_id: OccurrenceId | None        # the must-do watering a ready reading opened
    resolved_occurrence_ids: tuple[OccurrenceId, ...]
    released_claim_ids: tuple[OccurrenceId, ...]   # occurrences whose claim a not-ready or veto reading released
    care_state_revision: int

class VoidedEvent(Event):                 # voided
    target_kind: Literal["care", "reading", "growth", "batch"]
    record_ids: tuple[int, ...]           # the voided care entry, reading or growth entry IDs (a batch: its care entry IDs)
    plant_ids: tuple[PlantId, ...]        # ascending
    reason: VoidReason
    reopened_occurrence_ids: tuple[OccurrenceId, ...]
    cancelled_occurrence_ids: tuple[OccurrenceId, ...]

class EnvironmentRecordedEvent(Event):    # environment_recorded
    environment_event_id: EnvironmentEventId
    plant_id: PlantId
    kind: EnvironmentKind

class StatusChangedEvent(Event):          # status_changed
    plant_id: PlantId
    old_status: PlantStatus
    new_status: PlantStatus
    source: StatusSource

class SymptomRecordedEvent(Event):        # symptom_recorded
    symptom_id: SymptomId
    plant_id: PlantId
    kind: SymptomKind

class SymptomClosedEvent(Event):          # symptom_closed
    symptom_id: SymptomId
    plant_id: PlantId

class GrowthRecordedEvent(Event):         # growth_recorded
    entry_id: GrowthEntryId
    plant_id: PlantId

class DiagnosisRecordedEvent(Event):      # diagnosis_recorded
    diagnosis_id: DiagnosisId
    plant_id: PlantId
    issue_key: IssueKey
    pest_type: PestType | None
    follow_up_due_on: date | None
    follow_up_observation: ObservationKind | None
    risks_noticed: tuple[StandingRiskKind, ...]
    superseded_ids: tuple[DiagnosisId, ...]

class DiagnosisClosedEvent(Event):        # diagnosis_closed
    diagnosis_id: DiagnosisId
    plant_id: PlantId

class PlanRecordedEvent(Event):           # plan_recorded
    health_log_id: HealthLogId
    plant_id: PlantId
    plan_kind: PlanKind
    diagnosis_id: DiagnosisId | None
    protocol_id: ProtocolId | None

class ReviewRecordedEvent(Event):         # review_recorded
    health_log_id: HealthLogId
    plant_id: PlantId

class PhotoComparedEvent(Event):          # photo_compared
    comparison_id: ComparisonId
    plant_id: PlantId
    outcome: ComparisonOutcome

class NoteAddedEvent(Event):              # note_added
    note_id: NoteId
    plant_id: PlantId
```

| Event | Emitted by | Subscribers |
|---|---|---|
| `care_logged` | `log_care`, `log_intake_watering` | engine (re-evaluate, recurrence, intake questions), care (risks), bot (re-render), ai (dossier) |
| `reading_recorded` | `record_reading` | engine (re-evaluate, re-date, next check), care (chronically wet, dries too fast), bot |
| `voided` | `undo`, `void` | engine, care, bot |
| `environment_recorded` | `record_environment_event` | engine (postpone advice, ask for a check) |
| `status_changed` | `set_status` | engine, care (episodes, rescue plan on critical), ai (dossier) |
| `symptom_recorded` | `record_symptom` | engine, care (risks, stall clock) |
| `symptom_closed` | `close_symptom` | — |
| `growth_recorded` | `record_growth` | care (positive evidence) |
| `diagnosis_recorded` | `record_diagnosis` | engine (follow-up occurrence), care (pest protocol, risks noticed, staged plan), ai (dossier) |
| `diagnosis_closed` | `close_diagnosis` | — |
| `plan_recorded` | `record_plan` | care (stage occurrences), ai (dossier) |
| `review_recorded` | `record_review` | — |
| `photo_compared` | `record_photo_comparison` | care (positive evidence) |
| `note_added` | `Notes.add` | ai (dossier) |

### Tasks (services)

```python
class OccurrenceCreatedEvent(Event):      # occurrence_created
    occurrence_id: OccurrenceId
    plant_id: PlantId
    kind: TaskKind
    origin: TaskOrigin
    due_on: date
    latest_on: date

class OccurrenceRedatedEvent(Event):      # occurrence_redated
    occurrence_id: OccurrenceId
    plant_id: PlantId
    due_on: date
    earliest_on: date
    latest_on: date

class OccurrenceResolvedEvent(Event):     # occurrence_resolved
    occurrence_id: OccurrenceId
    plant_id: PlantId
    kind: TaskKind
    origin: TaskOrigin
    state: TaskState                      # done, cancelled or superseded
    via: ResolvedVia
    by: MemberId | None                   # None when the system resolved it
    response: TaskResponse | None
    record_ref: str | None                # the record written, in the form of Occurrence.resolved_record ("care:<id>", "reading:<id>", "growth:<id>", "attachment:<id>"); None when none
    closed_diagnosis_id: DiagnosisId | None    # symptom_gone: the diagnosis it closed
    closed_symptom_ids: tuple[SymptomId, ...]  # symptom_gone: the symptoms it closed
    resolved_occurrence_ids: tuple[OccurrenceId, ...] = ()  # other open occurrences the care entry or reading written resolved (not occurrence_id)
    care_state_revision: int

class BulkCompletedEvent(Event):          # bulk_completed
    batch_id: BatchId
    occurrence_ids: tuple[OccurrenceId, ...]
    entry_ids: tuple[CareEntryId, ...]
    plant_ids: tuple[PlantId, ...]
    member_id: MemberId
    resolved_occurrence_ids: tuple[OccurrenceId, ...] = ()  # other open occurrences the care entries resolved (none of occurrence_ids)

class OccurrenceSnoozedEvent(Event):      # occurrence_snoozed
    occurrence_id: OccurrenceId
    plant_id: PlantId
    until: date

class ClaimMadeEvent(Event):              # claim_made
    occurrence_id: OccurrenceId
    plant_id: PlantId
    member_id: MemberId
    expires_at: datetime

class ClaimReleasedEvent(Event):          # claim_released
    occurrence_id: OccurrenceId
    plant_id: PlantId
    member_id: MemberId                   # the claimant
    reason: Literal["released", "not_watered"]

class ExpiredClaim(BaseModel):            # frozen; one item of claim_expired
    occurrence_id: OccurrenceId
    plant_id: PlantId
    member_id: MemberId                   # the claimant

class ClaimExpiredEvent(Event):           # claim_expired
    expired: tuple[ExpiredClaim, ...]
```

| Event | Emitted by | Subscribers |
|---|---|---|
| `occurrence_created` | `create` | engine (planning) |
| `occurrence_redated` | `redate` | engine (planning), bot |
| `occurrence_resolved` | `complete`, `answer_claim` (watered), `cancel`, `supersede` | engine (recurrence, re-evaluate, planning), care (pest rounds, inspections, pest watch, risk-fix state; risks when `record_ref` is a reading), bot (every copy shows done and by whom) |
| `bulk_completed` | `complete_bulk` | engine, bot |
| `occurrence_snoozed` | `snooze` | engine (planning), bot |
| `claim_made` | `claim` | bot ("Anna is on it" on every copy) |
| `claim_released` | `release_claim`, `answer_claim` | bot |
| `claim_expired` | `expire_claims` | engine (claim question to the claimant), bot ("claimed, not confirmed") |

Occurrences resolved or cancelled as a side effect of another call are listed in that call's event, never as a separate `occurrence_resolved`: logged care (`care_logged.resolved_occurrence_ids`), a reading (`reading_recorded.resolved_occurrence_ids`), a completion or a claim answer whose care entry or reading resolves other open occurrences (`occurrence_resolved.resolved_occurrence_ids`, never the completed occurrence itself), an intake answer (`resolved_occurrence_ids` of `placement_changed`, `plant_facts_changed`, `fact_state_changed` or `care_logged`), an archive (`plant_archived.cancelled_occurrence_ids`), an undo or void (`voided`). A completion or snooze ends the occurrence's claim with no `claim_released`; claims released by another call are listed in its event (`reading_recorded.released_claim_ids`, `member_removed.released_occurrence_ids`). Symptoms and a diagnosis closed by a `symptom_gone` answer are listed in `occurrence_resolved` (`closed_symptom_ids`, `closed_diagnosis_id`), with no `symptom_closed` or `diagnosis_closed`.

### Engine and nudges

```python
class DecisionStoredEvent(Event):         # decision_stored
    decision_id: DecisionId
    plant_id: PlantId
    local_date: date
    action: DecisionAction
    source: DecisionSource
    due_on: date

class EvaluationCompletedEvent(Event):    # evaluation_completed
    local_date: date
    plants: int                           # active plants covered for that date
    failed: int                           # of those, plants with a failure_default decision

class NudgeReleasedEvent(Event):          # nudge_released
    nudge_id: NudgeId
    kind: NudgeKind
    local_date: date

class NudgeAcknowledgedEvent(Event):      # nudge_acknowledged
    nudge_id: NudgeId
    member_id: MemberId
```

| Event | Emitted by | Subscribers |
|---|---|---|
| `decision_stored` | engine (T30) | engine (T35: occurrences) |
| `evaluation_completed` | engine (T30), once per local date | engine (T37: planning trigger; readiness is `DecisionStore.all_covered`, `engine.md`) |
| `nudge_released` | engine (T37, `NudgeStore.release`) | — |
| `nudge_acknowledged` | engine (`NudgeStore.acknowledge`) | bot (every copy shows who) |

### Weather, light, care, ai, art

```python
class WeatherSyncedEvent(Event):          # weather_synced
    location_id: LocationId
    synced_at: datetime
    forecast_until: datetime              # hour_end of the newest forecast hour

class ArchiveRevisedEvent(Event):         # archive_revised
    location_id: LocationId
    revision: int                         # the newest complete UTC year in the archive
    first_year: int
    last_year: int

class HeatingSeasonChangedEvent(Event):   # heating_season_changed
    on: bool

class LightUpdatedEvent(Event):           # light_updated
    plant_ids: tuple[PlantId, ...]
    local_date: date

class WeatherAlertEvent(Event):           # weather_alert
    plant_id: PlantId
    kind: UrgentAlertKind                 # frost, heat or gust
    urgent: bool
    key: str                              # OutdoorAlert.key (light-weather.md); one event per key

class RiskOpenedEvent(Event):             # risk_opened
    risk_id: RiskId
    plant_id: PlantId
    kind: StandingRiskKind

class RiskClosedEvent(Event):             # risk_closed
    risk_id: RiskId
    plant_id: PlantId
    kind: StandingRiskKind
    reason: RiskCloseReason

class CareProtocolStartedEvent(Event):    # care_protocol_started
    protocol_id: ProtocolId
    plant_id: PlantId
    kind: ProtocolKind
    pest_type: PestType | None            # None except for kind pest

class CareProtocolEndedEvent(Event):      # care_protocol_ended
    protocol_id: ProtocolId
    plant_id: PlantId
    kind: ProtocolKind
    state: ProtocolState

class UpgradeSuggestedEvent(Event):       # upgrade_suggested
    plant_id: PlantId
    from_status: PlantStatus
    to_status: PlantStatus

class HealthReportBuiltEvent(Event):      # health_report_built
    month: str                            # "YYYY-MM", household-local

class SpeciesProfileChangedEvent(Event):  # species_profile_changed
    species_key: SpeciesKey
    version: int
    reason: Literal["generated", "regenerated", "seed_loaded"]

class SpendThresholdCrossedEvent(Event):  # spend_threshold_crossed
    month: str                            # "YYYY-MM", household-local
    threshold_usd: Decimal
    spend_usd: Decimal

class ArtAssetDecidedEvent(Event):        # art_asset_decided
    key: AssetKey
    version: int
    state: ArtState                       # approved or rejected
```

| Event | Emitted by | Subscribers |
|---|---|---|
| `weather_synced` | weather (T20), after each successful sync | care (outdoor alerts, cold draught) |
| `archive_revised` | weather (T20) | weather pipeline (monthly profiles, heatmaps) |
| `heating_season_changed` | weather (T20), when the flag flips | care (risks). The engine does not subscribe: the next evaluation sees the change through the input hash (`engine.md` §3) |
| `light_updated` | weather pipeline (T27), after computing a day or rebuilding a profile | care (light risks, scorch). The engine does not subscribe (as for `heating_season_changed`) |
| `weather_alert` | care (T34), once per key | engine (re-evaluate) |
| `risk_opened` | care (T34) | — |
| `risk_closed` | care (T34) | — |
| `care_protocol_started` | care (T34) | — (also written when an undo reactivates a pest protocol or pest watch that had ended on the undone answer: the same `protocol_id` and `started_at`; a consumer counts protocols by ID, never by events; QA 2026-12-06) |
| `care_protocol_ended` | care (T34) | — |
| `upgrade_suggested` | care (T34) | — |
| `health_report_built` | care (T34) | — |
| `species_profile_changed` | ai (T21) | engine (re-evaluate plants of that species), care (risks), ai (dossiers) |
| `spend_threshold_crossed` | ai (T51), at most once per month | ai (admin notice through `AdminNotices`) |
| `art_asset_decided` | art (T43), `approve` and `reject` | — |

Events listed here and not yet emitted by a merged package are still defined in `plantnurse.domain.events` from the foundation on, so subscribers can be written against them.

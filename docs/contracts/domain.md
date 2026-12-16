# Domain: IDs, enums, Actor, errors, presets, tables

Code: `plantnurse.domain.ids`, `.enums`, `.actor`, `.errors`, `.presets`, `.limits`, `.canonical`, `.tables` (T02), the models in `plantnurse.db.models.<owner>` (T02; `core.py` by T01), and the UTC column type in `plantnurse.db.types`.

**Where the other DTOs live.** Entity DTOs (Plant, Room, CareEntry, Reading, Occurrence and the rest) are defined in `services.md`. Every other contract defines its own DTOs and protocols. T02 builds the modules of this file; T02b, T02c and T02d build the other contracts' DTOs, and their protocols as `typing.Protocol` classes, each in the module its contract names (`contracts/README.md`). The frame helpers listed in `light-weather.md` §2.12 live in `plantnurse.domain.light_weather` and are built by T02c.

## 1. IDs (`plantnurse.domain.ids`)

Every table has `id INTEGER PRIMARY KEY` unless stated. IDs are positive integers, at most 2^53 − 1, exposed as NewTypes of `int`:

`MemberId, InviteId, LocationId, RoomId, WindowId, PlantId, PlacementId, BlobId, AttachmentId, CareEntryId, ReadingId, EnvironmentEventId, GrowthEntryId, HealthLogId, SymptomId, DiagnosisId, ComparisonId, NoteId, OccurrenceId, DecisionId, JobRunId, NudgeId, NudgePageId, DeliveryId, RiskId, ProtocolId, ProfileId, AnalysisId, ConversationId, ChatMessageId, SuggestionId, AiCallId, ArtAssetId`.

String identifiers:

| Type | Form |
|---|---|
| `BatchId` | 22 characters, base64url without padding, from 16 random bytes (`secrets.token_urlsafe(16)`) |
| `SpeciesKey` | Normalised name: lower case, letters of any script with Latin accents folded to ASCII (so every key that was ASCII stays the same; a Cyrillic name keeps its letters) (QA round 5, 2026-12-16), single spaces, no leading or trailing space, 1–64 characters, equal to its own normalisation, e.g. `monstera deliciosa`, `goeppertia`; genus-level keys are the genus alone |
| `AssetKey` | Art key grammar in `art.md` |
| `OperationId` | Caller-supplied idempotency token, 1–64 characters of `A–Z a–z 0–9 _ - : .`. Importable from `plantnurse.domain.ids` as `OperationId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_:.-]{1,64}$")]`, so request models validate it at the boundary |

A Telegram member is identified inside the system by `MemberId` (`users.id`). Their Telegram user ID is `telegram_user_id`; in a private chat the chat ID equals the Telegram user ID.

## 2. Enums (`plantnurse.domain.enums`)

All are `StrEnum` with snake_case values (the value is the member name unless shown), except `RouterStage` (`IntEnum`). An enum lives here when a table column stores it or more than one package uses it. A value set used by one package only and stored in no table stays in that package's contract module (for example `ButtonIntent` in `plantnurse.domain.bot_framework`).

| Enum | Values |
|---|---|
| `ActorKind` | `admin`, `helper`, `none` (stranger), `system` |
| `Role` | `admin`, `helper` (stored on `users`) |
| `Language` | `en`, `uk` (stored on `users` and `translations`; `i18n.md`) |
| `PlantStatus` | `healthy`, `stressed`, `critical` (ordered: healthy < stressed < critical in severity) |
| `LightBand` | `too_dark`, `low`, `good`, `very_bright` (T02's "light verdict" enum; scorch is a separate boolean) |
| `ScorchTrigger` | `move`, `spring_rise` (why a scorch risk is flagged: `light-weather.md` §3.6) |
| `LightClass` | `low_light`, `medium`, `bright_indirect`, `some_direct_sun`, `full_sun` |
| `BestSpotOutcome` | `not_available`, `fine`, `hold_in_place`, `move`, `compare_only`, `brightest_already`, `no_adequate_spot` (`care-advisor.md`, best spot) |
| `SunTolerance` | `none`, `low`, `medium`, `high` (direct-sun tolerance) |
| `WateringSensitivity` | `moisture_loving`, `average`, `drought_tolerant` |
| `HumidityNeed` | `low`, `medium`, `high` |
| `ToxicityLevel` | `non_toxic`, `mild`, `toxic`, `unknown` (ordered by caution: non_toxic < mild < toxic; unknown is treated as toxic when shown) |
| `ProfileLevel` | `genus`, `species` |
| `ProfileSource` | `generated`, `seed`, `generic` |
| `GrowthSeason` | `growing`, `rest` |
| `GrowingMedium` | `soil`, `bark`, `clay_pebbles_reservoir`, `water_culture`, `unknown` |
| `CheckKind` | `top_2cm`, `finger_depth`, `whole_pot`, `bark_weight`, `reservoir` |
| `WateringMethod` | `soak_and_drain`, `bottom`, `measured_small`, `bark_soak`, `reservoir_refill`, `water_change` (`care-advisor.md`, technique) |
| `ReadingLevel` | `dry`, `still_moist`, `moist`, `wet`, `dry_through`, `moist_below`, `light_silvery`, `heavy_or_green`, `empty`, `low`, `fine` (which levels belong to which check kind: `care-rules.md` §1) |
| `ReadingMeaning` | `ready`, `not_ready`, `veto` |
| `DecisionAction` | `water`, `check_first`, `skip`, `alert` |
| `DecisionSource` | `ai` (model answer, guarded), `fallback` (the advisor failed; estimator, guarded), `failure_default` (evaluating this plant failed; guarded "check first", flagged) |
| `Urgency` | `routine`, `soon`, `urgent` |
| `TaskKind` | `water`, `check`, `refill`, `reservoir_check`, `water_change`, `flush`, `rotate`, `clean_leaves`, `feed`, `mist`, `humidity_care`, `pest_check`, `repot_check`, `follow_up`, `rescue_checkpoint`, `pest_treatment`, `pest_inspection`, `isolate`, `set_traps`, `photo_request`, `intake_question`, `risk_fix`, `seasonal_advice` |
| `TaskOrigin` | `decision`, `ready_reading`, `recurrence`, `calibration`, `first_check`, `diagnosis_follow_up`, `rescue_checkpoint`, `risk_fix`, `pest_protocol`, `seasonal_advice`, `photo_request`, `intake_question` |
| `TaskState` | `open`, `snoozed`, `done`, `cancelled`, `superseded` |
| `ResolvedVia` | `task` (completed from the task, or cancelled by a member), `care` (matching care logged outside the task, or a watering resolving a check), `bulk`, `system` (cancelled or superseded by the system) |
| `ClaimState` | `active`, `expired_unconfirmed`, `released` |
| `TaskResponse` | `watered`, `reading`, `done`, `nothing_found`, `found_something`, `observed`, `photo_sent`, `not_now`, `answered`, `acknowledged` (meaning per task kind: `care-rules.md` §8) |
| `EvidenceKind` | `reading`, `care`, `rain`, `decision`, `estimate`, `status`, `symptom`, `guard` |
| `ReviewTrend` | `improving`, `stable`, `declining`, `unclear` |
| `ReportTrend` | `recovering`, `stable`, `declining` (a plant's line in the monthly report, `care-advisor.md`) |
| `FeedAdvice` | `full`, `half`, `held` |
| `EstimateFlag` | `unreviewed_profile`, `generic_profile`, `unknown_species`, `height_default`, `no_cycle_yet`, `estimator_date`, `light_unavailable` |
| `AttentionReason` | `critical`, `stressed`, `overdue`, `urgent_alert`, `risk` |
| `ObservationKind` | `same`, `better`, `worse`, `new_growth`, `symptom_gone` |
| `PositiveSign` | `growth`, `photo_better` (`care-advisor.md`, recovery) |
| `CareKind` | `water`, `feed`, `mist`, `rotate`, `clean_leaves`, `repot`, `pest_check`, `pest_treatment`, `refill`, `water_change`, `flush`, `humidity_care`, `isolate`, `set_traps` |
| `CareOrigin` | `app` (a person logged it directly, in chat or the Mini App), `task` (a task completion), `bulk` (a bulk batch), `intake` (a last watering reported at intake: approximate, seeds the estimator, starts no cycle, not counted as care done) |
| `FeedStrength` | `full`, `half` |
| `CheckResult` | `nothing_found`, `found_something` |
| `VoidReason` | `undo`, `admin_void` |
| `EnvironmentKind` | `rain` |
| `SymptomKind` | `yellowing`, `brown_tips`, `drooping`, `soft_stem`, `leaf_drop`, `spots`, `pests`, `stretched_growth`, `other` |
| `IssueKey` | `overwatering_or_root_rot`, `underwatering`, `low_light`, `scorch`, `pests`, `nutrient_deficiency`, `cold_damage`, `low_humidity`, `transplant_shock`, `root_bound`, `other`, `unknown` |
| `PestType` | `spider_mites`, `mealybug`, `scale`, `thrips`, `aphids`, `fungus_gnats`, `other` |
| `DiagnosisAction` | `water`, `withhold_water`, `feed`, `feed_half_strength`, `repot`, `move`, `isolate`, `prune`, `treat_pests`, `improve_drainage`, `adjust_humidity`, `observe` |
| `StandingRiskKind` | `no_drainage`, `pot_too_large`, `too_dark`, `scorch_risk`, `radiator`, `cold_draught`, `species_unknown`, `chronically_wet`, `dries_too_fast`, `new_to_home`, `outgrown_pot` (owner decision 2026-12-13) |
| `RiskCloseReason` | `resolved`, `dismissed`, `condition_gone` |
| `ProtocolKind` | `pest`, `pest_watch`, `recovery` |
| `ProtocolState` | `active`, `completed`, `cancelled` |
| `RescueState` | `not_requested`, `requested`, `received`, `unavailable` (the rescue plan of a recovery episode, `care-advisor.md`) |
| `PestPhase` | `rounds`, `traps`, `inspections` (`care-advisor.md`, pest protocol) |
| `HealthLogKind` | `status_change`, `plan`, `second_opinion`, `weekly_review` |
| `PlanKind` | `staged`, `rescue`, `second_opinion` |
| `StatusSource` | `admin`, `diagnosis`, `rescue`, `review`, `suggestion` (an admin accepted an upgrade suggestion; the reason is machine-written English, i18n.md §5 rule 6) |
| `ComparisonOutcome` | `better`, `same`, `worse`, `inconclusive` |
| `SecondOpinionReason` | `stalled_recovery`, `admin_request` |
| `NudgeKind` | `care_message`, `evening_reminder`, `urgent_alert`, `quiet_week_note`, `claim_question`, `admin_notice` |
| `NudgeSwitch` | `care_messages`, `urgent_alerts`, `always_on` |
| `NudgeState` | `planned`, `released`, `cancelled` |
| `DeliveryState` | `pending`, `sent`, `uncertain`, `failed`, `skipped` |
| `DeliveryReason` | `not_member` (not, or no longer, a member at release), `switch_off` (the kind's switch, or the household quiet-week setting, is off at release), `cut_off` (not released or not handed over by the routine cut-off), `nothing_open` (every occurrence the nudge lists was resolved before release), `blocked` (the member blocked the bot), `chat_not_found`, `rejected` (any other Telegram refusal) |
| `UrgentAlertKind` | `frost`, `heat`, `gust`, `overdue_trouble`, `pests_nearby` |
| `AdminNoticeKind` | `spend_threshold`, `no_recipient`, `system_problem` |
| `Wall` | `A` (+y), `B` (+x), `C` (−y), `D` (−x) (values are the capital letters) |
| `GlazingPreset` | `single`, `double`, `low_e_double`, `triple`, `unglazed` |
| `WallReflectance` | `light`, `medium`, `dark` |
| `RoomKind` | `indoor`, `outdoor` |
| `Railing` | `none`, `solid`, `glass`, `open` |
| `HeightPreset` | `floor`, `table`, `sill`, `shelf`, `exact` |
| `HeightSource` | `entered` (a person typed or dragged it), `preset` (a person chose a preset), `default` (nobody entered it: an estimate) |
| `SpotDistance` | `sill`, `under_1m`, `between_1_2m`, `between_2_3m`, `over_3m` |
| `SpotSide` | `left`, `centre`, `right` (as seen from inside, facing the window) |
| `PotSize` | `small`, `medium`, `large`, `extra_large`, `unknown` |
| `PotMaterial` | `plastic`, `terracotta`, `glazed_ceramic`, `other`, `unknown` |
| `Drainage` | `yes`, `no`, `unknown` |
| `LazyFact` | `spot`, `height`, `pot`, `medium`, `last_watering`, `new_to_home` |
| `FactState` | `asked`, `answered`, `unknown` ("I don't know": never asked again), `skipped` (asked again later) |
| `ChoreCadence` | `normal`, `half` (interval doubled), `stopped` (none created) — a plant's chore of one kind, `care-rules.md` §7 rule 11 (owner decision 2026-12-14) |
| `LastWateringBand` | `today`, `few_days`, `about_week`, `longer`, `unknown` |
| `PhotoSize` | `original`, `px2576` = "2576", `px1568` = "1568", `thumbnail` |
| `PhotoSource` | `identification`, `diagnosis`, `timeline`, `photo_request`, `chat` |
| `ViewType` | `whole_plant`, `close_up`, `detail`, `unknown` |
| `Compass8` | `n`, `ne`, `e`, `se`, `s`, `sw`, `w`, `nw` (azimuths 0, 45, …, 315; binning an arbitrary azimuth: `light-weather.md` §2.6) |
| `RoomSizePreset` | `small`, `medium`, `large` |
| `WindowSizePreset` | `small`, `medium`, `large`, `balcony_door` |
| `ObstructionPreset` | `open_sky`, `partly_blocked`, `heavily_blocked` |
| `Route` | `identify`, `species_profile`, `diagnose`, `rescue_plan`, `daily_decision`, `chat`, `general_chat`, `guard_check`, `router`, `summarise`, `photo_compare`, `weekly_review`, `translate` (`i18n.md` §5) |
| `Effort` | `low`, `medium`, `high` |
| `CachePolicy` | `none`, `system_5m`, `system_1h_tail_1h` |
| `ChatRole` | `user`, `assistant`, `system` |
| `SuggestionKind` | `plant_fact`, `care_entry`, `symptom`, `status` |
| `SuggestionState` | `pending`, `accepted`, `dismissed` |
| `RouterStage` (IntEnum) | `reply_mapped` = 1, `active_plant` = 2, `lexical` = 3, `pick` = 4, `model` = 5, `general` = 6 |
| `RenderKind` | `plant_card`, `room_map`, `sun_chart`, `health_timeline` (`render.md`) |
| `ArtKind` | `species_illustration`, `interface_illustration`, `card_backdrop`, `avatar`, `splash` |
| `ArtState` | `pending`, `approved`, `rejected`, `failed` |
| `JobOutcome` | `running`, `ok`, `failed`, `interrupted` (defined in `plantnurse.container` by T01, which runs before this module exists; `plantnurse.domain.enums` re-exports it) |
| `EvalState` | `pending`, `done`, `failed` |
| `HeatmapState` | `queued`, `running`, `complete`, `failed` |
| `HeatmapSpotKind` | `sill`, `wall_band`, `plant` (`light-weather.md` §3.7) |
| `UnavailableReason` | `no_location`, `no_placement`, `not_computed`, `computing`, `service_unavailable`, `outdoor` (the plant is outdoor: spot comparison is for indoor plants, `care-advisor.md` best spot) |
| `WeatherCondition` | `clear`, `partly_cloudy`, `overcast` |

`NUDGE_SWITCH: Mapping[NudgeKind, NudgeSwitch]`: care_message, evening_reminder, quiet_week_note and claim_question → `care_messages`; urgent_alert → `urgent_alerts`; admin_notice → `always_on`. A test asserts every kind is mapped.

`CHORE_KINDS: frozenset[TaskKind]`: `rotate`, `clean_leaves`, `feed`, `mist`, `humidity_care`, `pest_check`, `repot_check`. The kinds a decision may suggest as an extra task: `ExtraTask.kind` must be one of them.

## 3. Actor (`plantnurse.domain.actor`)

```python
@dataclass(frozen=True)
class Actor:
    kind: ActorKind
    member_id: MemberId | None   # None for system and none

    @property
    def can_log_care(self) -> bool: ...      # True only for admin and helper
    @property
    def is_admin(self) -> bool: ...

SYSTEM: Actor       # Actor(ActorKind.system, None)
STRANGER: Actor     # Actor(ActorKind.none, None)
def member_actor(member_id: MemberId, role: Role) -> Actor: ...
```

The system actor is used by schedulers and AI features. It may create, re-date, supersede and cancel task occurrences, store decisions, diagnoses, plans, photo comparisons and AI results, record inferred environment events, set a species, and worsen a status. It can never log care or a reading: `can_log_care` is `False` and services refuse it with `PermissionDenied`. The full matrix is in `services.md`.

## 4. Errors (`plantnurse.domain.errors`)

```python
class PlantNurseError(Exception): ...
class PermissionDenied(PlantNurseError): ...   # operation: str, actor_kind: ActorKind
class NotFound(PlantNurseError): ...           # entity: str, id: object
class ValidationFailed(PlantNurseError): ...   # field: str, reason: str (a fixed snake_case code)
class Conflict(PlantNurseError): ...           # reason: str, current: object | None (the current state the caller should show)
class Refused(PlantNurseError): ...            # code: str, detail: str | None  (a business rule said no; codes listed per method)
class NotAvailable(PlantNurseError): ...       # reason: UnavailableReason
class AIError(PlantNurseError): ...
class AIUnavailable(AIError): ...          # transient: connection, timeout, 429, 5xx after the SDK's retries, or the client marked unavailable
class AIRequestRejected(AIError): ...      # any 4xx other than 429 after the SDK's retries (400, 401, 403, 404, 409, 413, 422, ...)
```

Each carries its fields as attributes and a message that names them and nothing else (no user text, no secrets). `ValidationFailed.reason` and `Refused.code` are fixed snake_case codes listed by the contract that raises them (the window-fit and position codes: `light-weather.md` §2.11); they never hold user-written text or a computed value.

## 5. Presets (`plantnurse.domain.presets`), all starting values

| Preset | Value |
|---|---|
| `RoomSizePreset` (width × depth × height, m) | small 3.0 × 3.0 × 2.6; medium 4.0 × 4.0 × 2.6; large 5.0 × 6.0 × 2.6 |
| `WindowSizePreset` (width × height, sill, m) | small 0.8 × 1.0, sill 0.9; medium 1.2 × 1.4, sill 0.85; large 1.8 × 1.5, sill 0.8; balcony_door 0.9 × 2.1, sill 0.0 |
| `ObstructionPreset` (elevation over the 180° in front of the window, centred on its outward normal) | open_sky 0°; partly_blocked 20°; heavily_blocked 40° |
| `HeightPreset` canopy height above the floor (m) | floor 0.4; table 0.9; sill = sill height of the nearest window + 0.2 (0.9 + 0.2 when the room has none); shelf 1.2; exact = as entered |
| Default canopy height when nobody entered one | 0.8 m, `HeightSource.default` (an estimate) |
| Stand surface height (m), used when the plant's height is known (owner decision 2026-12-13) | floor 0; table 0.75*; sill = sill height of the nearest window (0.9 when the room has none); shelf 1.0*. Canopy height = stand surface + pot height + half the plant height (`services.md` Inventory rule 5) |
| Default canopy width | 0.3 m when unknown (an estimate) |
| `SpotDistance` (distance of the canopy centre from the window's wall, m) | sill 0.15; under_1m 0.5; between_1_2m 1.5; between_2_3m 2.5; over_3m 3.5 (clamped to stay 0.1 m inside the floor) |
| `SpotSide` (offset along the wall from the window centre, m) | centre 0; left/right: half the window width + 0.3, to the left or right as seen from inside facing the window (left and right: `light-weather.md` §2.3) |
| `PotSize` (nominal diameter, cm) | small 10; medium 15; large 22; extra_large 30. A typed diameter given without a size sets the size whose nominal diameter is nearest (ties to the larger) (owner decision 2026-12-12) |
| Glazing transmittance (normal incidence) | single 0.88; double 0.78; low_e_double 0.70; triple 0.62; unglazed 1.0 |
| Wall reflectance | light 0.6; medium 0.4; dark 0.2 |
| Railing transmittance | none 1.0; solid 0.0; glass 0.8; open 0.75 |
| Window defaults | reveal depth 0.2 m; glazing double; glazed fraction 0.75; opens for airing false; obstruction open_sky; no overhang |
| Outdoor defaults (outdoor room) | slab height 2.5 m, slab depth 1.5 m; railing height 1.0 m at 1.5 m from the facade; a plant's first placement at x = half the room width, y = 0.8 m from the facade, canopy 0.5 m up |
| `Compass8` to azimuth | n 0, ne 45, e 90, se 135, s 180, sw 225, w 270, nw 315 |

**Quick room setup** (`Inventory.quick_room`): an indoor room of the chosen size preset whose wall A faces the chosen compass direction (rotation = that azimuth), with one window of the chosen size preset centred on wall A and the chosen obstruction preset. An outdoor spot is an outdoor room (see §7, `rooms`) whose rotation is the direction it faces. **Quick outdoor setup** (`Inventory.quick_outdoor`): an outdoor room 4.0 m wide (along the facade), 6.0 m deep and 3.0 m high, facing the chosen compass direction, with the outdoor defaults above for slab and railing.

**Obstruction profile.** 24 sectors of 15°, sector *i* centred on compass azimuth 15·*i* (sector 0 spans 352.5°–7.5°), each an elevation angle in degrees (0–90) of whatever blocks the sky in that direction. Stored as absolute compass azimuths. A preset fills the sectors whose centre lies at most 90° from the window's outward azimuth with its elevation and the rest with 0.

```python
def obstruction_profile(preset: ObstructionPreset, room_rotation_deg: float, wall: Wall) -> tuple[float, ...]: ...
```

Sync, in `plantnurse.domain.presets`. Returns the 24 sector elevations of the rule above. The window's outward azimuth is the room rotation plus 0° (A), 90° (B), 180° (C) or 270° (D), modulo 360 (`light-weather.md` §2.2). Inventory and the web package both expand presets with this function, so they agree.

## 6. Limits (`plantnurse.domain.limits`)

Plant nickname 40 characters; room name 40; member display name 64; note 2,000; symptom note 500; decision reason 140; decision question 200; admin note on a profile 500; risk dismissal reason (`standing_risks.close_note`) 200. Services refuse longer values with `ValidationFailed`.

## 7. Tables

Column types: `int`, `text`, `real`, `bool` (INTEGER 0/1), `utc` (the UTC column type from `db/types.py`: refuses naive datetimes, returns aware UTC), `date` (household-local date, ISO text), `time` (local clock time, `HH:MM` text), `json` (canonical JSON text), `blob`, `enum(X)` (text holding a value of enum X; no database check constraint). `?` marks a nullable column. `→ t` is a foreign key to `t.id` with the delete rule shown (`cascade`, `set null`, `restrict`; default `restrict`). Every table has `id int` primary key unless it states another key.

`TABLE_OWNERS` in `plantnurse.domain.tables` maps every table below to its owner. Only the owner reads or writes it with SQL.

### foundation (T01)

- `outbox`: id; event_type text; payload json; emitted_at utc. Index on id order is the primary key.
- `outbox_deliveries`: key (outbox_id → outbox cascade, subscriber text); state text (`pending`, `done`, `failed`); attempts int; next_attempt_at utc?; last_error text? (exception type name only); updated_at utc.
- `package_state`: key (package text, key text); value json; updated_at utc.

### services

- `users`: telegram_user_id int unique; display_name text; role enum(Role); language enum(Language) default 'en' (migration 0004, `i18n.md`); care_messages_on bool default 1; urgent_alerts_on bool default 1; joined_at utc; removed_at utc?; removed_by → users?.
- `invites`: code_hash text unique (SHA-256 hex of the code); created_by → users; created_at utc; expires_at utc; used_at utc?; used_by → users?; revoked_at utc?; revoked_by → users?.
- `household`: exactly one row, id = 1. care_round_time time; evening_reminder_time time; quiet_hours_start time; quiet_hours_end time; routine_cutoff_time time; evaluation_time time; preferred_care_days json (ISO weekdays 1–7, ascending); quiet_week_note_on bool; plantnet_on bool; art_on bool; spend_soft_threshold_usd text? (decimal string); location_id → locations set null ?; revision int; updated_at utc.
- `locations`: city text; region text?; country text?; latitude real; longitude real (both rounded to 0.01°); elevation_m real; time_zone text (IANA); created_at utc.
- `rooms`: name text; kind enum(RoomKind); width_m real; depth_m real; height_m real; rotation_deg real (0 ≤ r < 360); wall_reflectance enum(WallReflectance); slab_above bool?; slab_height_m real?; slab_depth_m real?; railing enum(Railing)?; railing_height_m real?; railing_distance_m real? (the six outdoor columns are set only for outdoor rooms); revision int (rises on any change to the room or its windows); created_at utc.
- `windows`: room_id → rooms cascade; wall enum(Wall); offset_m real; width_m real; height_m real; sill_m real; reveal_depth_m real default 0.2; glazing enum(GlazingPreset) default double; glazed_fraction real default 0.75; opens_for_airing bool default 0; obstruction json (24 elevations); overhang_depth_m real?; overhang_height_m real? (height of the overhang's edge above the floor).
- `plants`: nickname text; species_key text?; species_name text? (display name); species_confidence real?; species_confirmed bool default 0 (the owner confirmed the identity independently of the bot); medium enum(GrowingMedium) default unknown; pot_size enum(PotSize) default unknown; pot_diameter_cm real?; pot_height_cm real? (null: as deep as it is wide); pot_material enum(PotMaterial) default unknown; drainage enum(Drainage) default unknown; saucer bool?; plant_height_cm real? (the plant's own height, pot excluded; shown and given to the dossier) (owner decision 2026-12-12); near_radiator bool default 0; outdoor bool default 0 (kept equal to the kind of the room of the current placement); rain_exposed bool default 0; status enum(PlantStatus) default healthy; new_to_home_on date?; added_by → users; added_at utc; archived_at utc?; revision int default 1; care_state_revision int default 0.
- `plant_placements`: plant_id → plants cascade; room_id → rooms; x_m real?; y_m real? (null: the room is known, the position is not); canopy_height_m real; height_preset enum(HeightPreset); height_source enum(HeightSource); canopy_width_m real?; window_id → windows set null ?; spot_distance enum(SpotDistance)?; spot_side enum(SpotSide)?; effective_from utc; recorded_at utc; recorded_by → users?. Append-only: a move or a geometry change adds a row.
- `plant_facts`: key (plant_id → plants cascade, fact enum(LazyFact)); state enum(FactState); updated_at utc.
- `photo_blobs`: hash text unique (SHA-256 of the stored, metadata-stripped original); media_type text; width int; height int; byte_size int; hash_2576 text?; hash_1568 text?; hash_thumbnail text? (derived copies; null until made, regenerated on read); created_at utc. The original lives at `DATA_DIR/photos/<first two hex>/<hash>.<ext>` and is written before its row is committed. Derived copies (2576, 1568, thumbnail) live at `DATA_DIR/photos/derived/<first two hex>/<hash>.<ext>`, named by their own hash; they are not backed up (`app.md` §9 rule 2) and are regenerated on read when missing.
- `photo_attachments`: plant_id → plants cascade ? (null for an intake photo not yet linked to a plant; `Photos.link` sets it; unlinked attachments older than `DEFAULTS.unlinked_photo_ttl` are deleted by the job `services.photo_cleanup`); blob_id → photo_blobs restrict; attached_at utc; source enum(PhotoSource); album_id text?; view_type enum(ViewType) default unknown; operation_id text? unique (where not null); uploader_id → users.
- `message_plants`: key (chat_id int, message_id int); plant_id → plants cascade; recorded_at utc.
- `care_events`: plant_id → plants cascade; kind enum(CareKind); happened_at utc; recorded_at utc; approximate bool; origin enum(CareOrigin); member_id → users (who acted); recorded_by → users (who entered it); occurrence_id → task_occurrences set null ?; batch_id text?; amount_ml int?; strength enum(FeedStrength)?; check_result enum(CheckResult)?; operation_id text? unique; voided_at utc?; voided_by → users?; void_reason enum(VoidReason)?.
- `soil_readings`: plant_id → plants cascade; check_kind enum(CheckKind); level enum(ReadingLevel); meaning enum(ReadingMeaning); ready bool (meaning = ready); meter_value real?; happened_at utc; recorded_at utc; member_id → users; recorded_by → users; occurrence_id → task_occurrences set null ?; operation_id text? unique; voided_at utc?; voided_by → users?; void_reason enum(VoidReason)?.
- `environment_events`: plant_id → plants cascade; kind enum(EnvironmentKind); amount_mm real?; period_start utc; period_end utc; happened_at utc; recorded_at utc; dedupe_key text unique (e.g. `rain:<plant_id>:<local date>`). Origin is always inferred and the actor always the system; neither is stored.
- `growth_entries`: plant_id → plants cascade; note text?; happened_at utc; recorded_at utc; member_id → users; occurrence_id → task_occurrences set null ?; operation_id text? unique; voided_at utc?; voided_by → users?.
- `health_log`: plant_id → plants cascade; kind enum(HealthLogKind); old_status enum(PlantStatus)?; new_status enum(PlantStatus)?; source enum(StatusSource)?; reason text?; plan_kind enum(PlanKind)?; payload json? (a plan, a second opinion or a weekly review); diagnosis_id → diagnoses set null ?; protocol_id → care_protocols set null ? (the rescue episode); actor_kind enum(ActorKind); member_id → users?; happened_at utc; recorded_at utc.
- `symptoms`: plant_id → plants cascade; kind enum(SymptomKind); note text?; observed_at utc; recorded_at utc; member_id → users; closed_at utc?; closed_recorded_at utc?; closed_by → users?.
- `diagnoses`: plant_id → plants cascade; analysis_id → analyses set null ?; issue_key enum(IssueKey); pest_type enum(PestType)?; content json (the `DiagnosisContent` of `services.md`); suggested_status enum(PlantStatus)?; follow_up_due_on date?; follow_up_observation enum(ObservationKind)?; recorded_at utc; superseded_by → diagnoses set null ?; closed_at utc?.
- `photo_comparisons`: plant_id → plants cascade; earlier_attachment_id → photo_attachments cascade; later_attachment_id → photo_attachments cascade; outcome enum(ComparisonOutcome) (never inconclusive); evidence text; analysis_id → analyses set null ?; recorded_at utc.
- `notes`: plant_id → plants cascade; text text; source text (`chat`, `card`); member_id → users; created_at utc.
- `task_occurrences`: plant_id → plants cascade; kind enum(TaskKind); origin enum(TaskOrigin); state enum(TaskState); due_on date; earliest_on date; latest_on date; original_latest_on date; snoozed_until date?; source_ref text? (`reading:<id>`, `diagnosis:<id>`, `decision:<id>`, `risk:<id>`, `protocol:<id>`, `plan:<health_log id>`); observation enum(ObservationKind)?; payload json?; issue_key enum(IssueKey)?; predecessor_id → task_occurrences set null ?; idempotency_key text unique; created_at utc; created_by_kind enum(ActorKind); resolved_at utc?; resolved_by → users?; resolved_via enum(ResolvedVia)?; response enum(TaskResponse)?; resolved_record text? (`care:<id>`, `reading:<id>`, `growth:<id>`, `attachment:<id>`, `fact:<name>`); batch_id text?; claimant_id → users?; claimed_at utc?; claim_expires_at utc?; claim_state enum(ClaimState)?; cancelled_by → users? (the member who cancelled it; null on a cancelled or superseded occurrence means the system did); cancel_reason text?.
- `operations`: key (operation_id text); method text (`Tasks.complete` or `Tasks.complete_bulk`); result json (the first call's result); created_at utc. Written in the same transaction as the write, so a repeated `operation_id` returns this result unchanged (`services.md` §1 rule 7). Care entries, readings, growth entries and attachments find their first result through their own `operation_id` column instead; the care entries of a bulk batch leave theirs null.

### weather (the light track: `weather/` and its `pipeline` sub-package)

- `weather_hourly`: key (location_id → locations cascade, hour_end utc); is_forecast bool; fetched_at utc; direct_radiation real? (W/m², horizontal beam, mean over the preceding hour); direct_normal_irradiance real?; diffuse_radiation real?; shortwave_radiation real?; cloud_cover real? (%); temperature_c real?; relative_humidity real? (%); precipitation_mm real?; wind_speed_ms real?; wind_gusts_ms real?; snow_depth_m real?.
- `weather_archive_hourly`: key (location_id → locations cascade, hour_end utc); beam_horizontal real; dni real; dhi real; ghi real; temperature_c real?; snow_depth_m real?.
- `sun_positions`: key (location_id → locations cascade, year int, scheme text, model_version text); data blob (compressed arrays: azimuth, apparent elevation, extraterrestrial normal irradiance per sub-step); created_at utc.
- `light_tables`: key (geometry_hash text, model_key text); plant_id → plants set null ?; data blob; built_at utc.
- `room_light_tables`: key (geometry_hash text, model_key text); room_id → rooms set null ?; data blob; built_at utc.
- `light_daily`: key (plant_id → plants cascade, local_date date); dli_level real; dli_tilted real; beam real; sky real; ground real; reflected real (mol/m²/day components on the level plane); direct_sun_hours real; peak_umol real; exceedance json (hours above 300, 500 and 800 µmol/m²/s); geometry_hashes json; model_key text; computed_at utc.
- `light_monthly`: key (geometry_hash text, location_id → locations cascade, archive_revision int (the newest complete UTC year the location's archive holds), model_key text); months json (12 entries: dli_level, dli_tilted, sun_hours, exceedance, max_peak); computed_at utc.
- `heatmaps`: room_id → rooms cascade; key text (room geometry, plant positions, location, archive revision as in `light_monthly`, model key); state enum(HeatmapState); rerun_queued bool; result blob?; requested_at utc; started_at utc?; finished_at utc?. Unique (room_id, key).

### engine (core track: `engine/`)

- `decisions`: plant_id → plants cascade; local_date date (the date it was made for); made_at utc; source enum(DecisionSource); action enum(DecisionAction) (after guards); proposed_action enum(DecisionAction)? (before guards); due_on date; urgency enum(Urgency); amount_ml int?; technique_hint text?; reason text; confidence real?; review_on date; extra_tasks json; status_suggestion enum(PlantStatus)?; question text?; input_hash text; plant_revision int; care_state_revision int; guard_overrides json; clamped_fields json; failure_kind text?; superseded_at utc?. Index (plant_id, local_date).
- `evaluation_progress`: key (local_date date, plant_id → plants cascade); state enum(EvalState); attempts int; updated_at utc.
- `job_runs`: job text; run_key text unique; scheduled_for utc; started_at utc; finished_at utc?; outcome enum(JobOutcome); attempts int; note text?.
- `nudges`: kind enum(NudgeKind); local_date date; idempotency_key text unique; plant_id → plants cascade ? (single-plant alerts and claim questions); content json; release_at utc; state enum(NudgeState); cancel_reason enum(DeliveryReason)?; acknowledged_at utc?; acknowledged_by → users?; created_at utc.
- `nudge_pages`: nudge_id → nudges cascade; member_id → users; page_no int; chat_id int; message_id int; occurrence_ids json; sent_at utc. Only sent pages are recorded. Unique (nudge_id, member_id, page_no); index (chat_id, message_id).
- `deliveries`: nudge_id → nudges cascade; member_id → users; state enum(DeliveryState); reason enum(DeliveryReason)?; attempts int; last_attempt_at utc?; sent_at utc?. Unique (nudge_id, member_id).

### care (core track: `care/`)

- `standing_risks`: plant_id → plants cascade; kind enum(StandingRiskKind); trigger json (the facts that opened it); opened_at utc; closed_at utc?; close_reason enum(RiskCloseReason)?; close_note text? (the admin's dismissal reason); closed_by → users?; fix_occurrence_id → task_occurrences set null ?; source_diagnosis_id → diagnoses set null ?. Partial unique (plant_id, kind) where closed_at is null.
- `care_protocols`: plant_id → plants cascade; kind enum(ProtocolKind); pest_type enum(PestType)?; state enum(ProtocolState); started_at utc; ended_at utc?; data json (rounds, inspections, stall clock, rescue plan requested, upgrade suggestion); source_diagnosis_id → diagnoses set null ?. A recovery protocol is a rescue episode; its id is the `episode_id` of `ai-routes.md`.

### ai (`ai/`)

- `species_profiles`: species_key text; version int; is_current bool; level enum(ProfileLevel); source enum(ProfileSource); profile json (the `SpeciesProfile` of `ai-routes.md`); light_class enum(LightClass); sun_tolerance enum(SunTolerance); watering_sensitivity enum(WateringSensitivity); reviewed bool; flags json; prompt_version_shared text?; prompt_version_route text?; schema_hash text?; model text?; admin_note text?; created_at utc; superseded_at utc?. Unique (species_key, version); partial unique (species_key) where is_current.
- `species_synonyms`: key (synonym text); species_key text; source text.
- `analyses`: cache_key text unique; route enum(Route); model text; served_model text; effort enum(Effort); prompt_version_shared text; prompt_version_route text; schema_hash text; image_hashes json (ordered); caption_hash text?; extra_key json?; plant_id → plants cascade ?; plant_revision int?; result json; applied bool; superseded bool; created_at utc. Index on plant_id.
- `dossiers`: key (plant_id → plants cascade); text text; text_hash text; standing_instructions text?; health_digest text?; inputs_hash text; built_at utc.
- `conversations`: member_id → users; plant_id → plants cascade ?; rolling_summary text?; summary_updated_at utc?; session_id text?; session json? (the snapshot of A, R, B, S and the opening G, dossier hash, care-state revision, started_at); last_activity_at utc?; created_at utc. Partial unique (member_id) where plant_id is null; partial unique (member_id, plant_id) where plant_id is not null.
- `chat_messages`: conversation_id → conversations cascade; session_id text; role enum(ChatRole); text text; image_refs json?; served_model text?; refused bool; replay bool default 1; ai_call_id → ai_calls set null ?; created_at utc. (PLAN 4.4's `messages`.)
- `chat_suggestions`: conversation_id → conversations cascade; member_id → users; plant_id → plants cascade ?; kind enum(SuggestionKind); payload json; fingerprint text; state enum(SuggestionState); created_at utc; resolved_at utc?.
- `ai_calls`: route enum(Route); requested_model text; served_model text?; fallback_served bool; effort enum(Effort); is_batch bool; batch_custom_id text?; prompt_version_shared text; prompt_version_route text; schema_hash text?; input_tokens int; output_tokens int; cache_write_5m_tokens int; cache_write_1h_tokens int; cache_read_tokens int; cost_micros int; cost_unknown bool; latency_ms int?; ttft_ms int?; stop_reason text?; refusal_category text?; error_kind text?; response_id text?; clamped_fields json; diagnostics json?; plant_id → plants set null ?; member_id → users set null ?; conversation_id → conversations set null ?; session_id text?; started_at utc. Indexes on started_at and (route, started_at).
- `translations` (`i18n.md` §5; migration 0004): language enum(Language); source_hash text; glossary_version int; source text; text text?; model text?; attempts int default 0; created_at utc; translated_at utc?. Unique (language, source_hash, glossary_version).

### render, art, bot

- `render_cache` (render): key text primary key; renderer enum(RenderKind); path text (relative to `DATA_DIR`); plant_id int? (a plain integer with no foreign key, so the row outlives a purge until Render's `plant_purged` subscriber removes it and its file); attachment_ids json default `[]` (the attachments the input used); telegram_file_id text?; created_at utc; last_used_at utc.
- `art_assets` (art): key text; version int; kind enum(ArtKind); style_version text; state enum(ArtState); path text? (relative to `DATA_DIR`; null for failed and rejected rows); sha256 text?; prompt_hash text; cost_usd text (a decimal string, like `spend_soft_threshold_usd`); telegram_file_id text?; created_at utc; decided_by → users?; decided_at utc?. Unique (key, version); partial unique (key) where state = 'pending'.
- `fsm_state` (bot): key (bot_id int, chat_id int, user_id int, thread_id int default 0, business_connection_id text default '', destiny text); state text?; data json; updated_at utc. Index on chat_id. Destinies: `default` (aiogram flow state), `nav` (screen record and back stack), `out` (the per-chat `TelegramOut` record); data shapes in `bot-framework.md` §11.

### Indexes for the morning reads

`task_occurrences (plant_id, state)`; `soil_readings (plant_id, happened_at)`; `care_events (plant_id, happened_at)`; `decisions (plant_id, local_date)`; `plant_placements (plant_id, effective_from)`.

### Purge

Purging a plant (admin, `Inventory.purge`) deletes the plant row; every row that names the plant goes with it through `cascade` above, across owners. Services deletes unreferenced blobs itself (`photo_blobs` is `restrict`). Each owner also receives `plant_purged` (`events.md`) to clean anything it keeps outside the database (files, `package_state` keys).

## 8. Where state lives (the list T02 confirms)

| State | Home |
|---|---|
| Flow state and data | `fsm_state` (bot), destiny `default` |
| Navigation screen record and back stack | `fsm_state` (bot), destiny `nav` |
| `TelegramOut` per-chat record (latest message ID, messages with keyboards) | `fsm_state` (bot), destiny `out` |
| Evaluation progress per date | `evaluation_progress` |
| Job runs with run keys | `job_runs` |
| Pest and recovery protocol state | `care_protocols` |
| Rescue episode | `care_protocols` (kind recovery) |
| Risk dismissal reason | `standing_risks.close_note` |
| Notes | `notes` |
| Growth entries | `growth_entries` |
| Window "opens for airing" | `windows.opens_for_airing` |
| Intake photos not yet linked to a plant | `photo_attachments` with `plant_id` null |
| Served model per AI call | `ai_calls.served_model` |
| Urgent alert already sent | `nudges.idempotency_key` (one nudge per alert key) |
| Claim holder and expiry | `task_occurrences.claimant_id`, `claim_expires_at`, `claim_state` |
| Snooze-until and original latest day | `task_occurrences.snoozed_until`, `original_latest_on` |
| Who cancelled an occurrence | `task_occurrences.cancelled_by` |
| First result of a task completion or bulk completion, by `operation_id` | `operations` |
| Batch IDs for bulk completion | `care_events.batch_id`, `task_occurrences.batch_id` |
| Lazy-fact answers and "I don't know" | `plant_facts` |
| Render cache entries per plant and attachment | `render_cache.plant_id`, `render_cache.attachment_ids` |
| Stranger refusal day; group notice sent; callback throttle times, text queues, album parts, render queue; open action sheet per (chat_id, message_id) | process memory only (bot); no table holds them |

The estimator's learned factor and calibration count are derived from history, never stored.

**`package_state` keys.** Every key a package keeps in `package_state` (`app.md` §1, `StateHandle`). A key with a placeholder exists once per value. The owning contract gives the full value shape where this table abbreviates it.

| Package | Key | Value | Contract |
|---|---|---|---|
| `ai` | `router_stages:<YYYY-MM>` | `{"1": n, …, "6": n}`: one count per routed message at the stage that produced the outcome | `ai-routes.md` §12 |
| `ai` | `spend_notice:<YYYY-MM>` | `{"emitted_at", "threshold_usd", "spend_usd"}`: the spend-threshold notice for that month was emitted | `ai-routes.md` §12 |
| `ai` | `cache_warning:<YYYY-MM>:<route>` | `{"calls", "ratio", "at"}` | `ai-routes.md` §12 |
| `ai` | `chat_invariant:<YYYY-MM>` | `{"checked": n, "violations": n}` | `ai-routes.md` §12 |
| `ai` | `fence_truncations:<YYYY-MM>` | `{"<label>": n}` | `ai-routes.md` §12 |
| `ai` | `weekly_review_batch` | the open weekly-review batch; absent with no open batch | `ai-routes.md` §12 |
| `bot` | `active_plant:<member_id>` | `{"plant_id": int}` | `bot-framework.md` §11 |
| `bot` | `card_opened:<plant_id>` | `{"opened_at": <UTC ISO>}` | `bot-framework.md` §11 |
| `bot` | `cadence_answered:<plant_id>:<kind>` | the answer a member gave to that plant's cadence question; removed when the plant is purged (QA round 3 fixes, 2026-12-15) | `nudges.md` §7 rule 9 |
| `bot` | `cadence_pages:<nudge_id>:<member_id>` | the cadence questions planned on each page of that member's copy, so a retry sends only what is missing (QA round 3 fixes, 2026-12-15) | `nudges.md` §7 rule 9 |
| `care` | `report:<YYYY-MM>` | the `MonthlyReport` | `care-advisor.md` §11 |
| `care` | `report_announced:<YYYY-MM>` | `{"at": <UTC ISO>}` | `care-advisor.md` §11 |
| `care` | `report_seen:<YYYY-MM>:<member_id>` | `{"at": <UTC ISO>}` | `care-advisor.md` §11 |
| `care` | `dismissed:<plant_id>:<kind>` | `{"risk_id": <id>}`: a dismissal hold | `care-advisor.md` §11 |
| `care` | `weather_alert:<key>` | `{"at": <UTC ISO>}`: the `weather_alert` event for this key was written | `care-advisor.md` §11 |
| `engine` | `reeval:<plant_id>` | the queued re-evaluation of that plant | `engine.md` §3 rule 8 |
| `engine` | `clamps:<YYYY-MM>` | `{"<field>": n}`: the month's clamp count per decision field | `engine.md` §3 |
| `engine` | `cadence:<plant_id>:<kind>` | `"half"` or `"stopped"`; absent for normal | `engine.md` §1 rule 13 |
| `engine` | `cadence_asked:<plant_id>:<kind>` | the cadence question was delivered or answered | `engine.md` §1 rule 13 |
| `engine` | `cadence_chosen:<plant_id>:<kind>` | a member answered that plant's cadence question (any `set_chore_cadence`, Keep included); it is never asked again (owner decision 2026-12-15, QA round 3 choices) | `engine.md` §1 rule 13 |
| `engine` | `cadence_pending:<plant_id>:<kind>` | `{"since": <date>}`: a cadence question waiting for a care message | `engine.md` §1 rule 13 |
| `engine` | `cadence_resume:<plant_id>:<kind>` | a counter that makes each back-to-normal's chore key unique; removed when the plant is purged (QA round 3 fixes, 2026-12-15) | `engine.md` §1 rule 13 |
| `engine` | `lapse_since` | `{"local_date": "<YYYY-MM-DD>"}`: the cut-over day of the lapse rule (QA round 3 fixes, 2026-12-15) | `care-rules.md` §7 rule 11 |
| `engine` | `started:<YYYY-MM-DD>`, `completed:<YYYY-MM-DD>` | the morning evaluation of that local date began, and its `evaluation_completed` was written | `engine.md` §3 |
| `engine` | `cw:chore:…`, `cw:intake:…`, `cw:calib:…` | care-windows markers for chores, intake questions and calibration (shapes in `engine/care_windows/constants.py`) | `engine.md` |
| `engine` | `spring:<year>`, `spring:<year>:woken` | the spring wake-up marker, and the plant IDs already woken until it is written | `engine.md` Spring wake-up |
| `engine` | `no_recipient_since` | `{"since": <UTC ISO> \| null}`: the instant the recipient list last became empty; null while it is not empty | `nudges.md` §7 rule 6 |
| `foundation` | `subscriber_from:<name>` | `{"outbox_id": <int>}`: the highest outbox ID when the dispatcher first saw that subscriber; older rows get no delivery for it | `events.md` §1 rule 2 |
| `foundation` | `backup_last_date` | `{"local_date": "<YYYY-MM-DD>"}`: the household-local date of the minimal runner's last `foundation.backup` run | `app.md` §5 rule 1 |
| `weather` | `heating_season` | the last heating-season flag and mean, per location | `light-weather.md` |
| `weather` | `last_sync` | the location ID and time of the last successful sync | `light-weather.md` |
| `weather` | `archive_retry_after` | the UTC instant before which no archive request is made after a failed one | `light-weather.md` |
| `seed` | `demo` | the demo-data marker | — |

## 9. Canonical JSON (`plantnurse.domain.canonical`)

`canonical_json(value) -> bytes`: UTF-8; keys sorted at every depth; separators `,` and `:` with no whitespace; enums by value; aware datetimes as ISO 8601 in UTC with a `Z` suffix (naive refused); `date` as `YYYY-MM-DD`; `time` as `HH:MM:SS`; `Decimal` as its string; floats in shortest round-trip form with `-0.0` written as `0.0`; NaN and infinity refused; tuples and lists as arrays; pydantic models through `model_dump(mode="python")` then the same rules, so a datetime nested in a model is also written in UTC with `Z` and a naive one is refused. `content_hash(value) -> str`: SHA-256 hex of `canonical_json(value)`. Every cache key and input hash in the project uses these two functions.

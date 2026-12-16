# Engine

Code: `plantnurse.domain.engine` (DTOs and protocols). Provider: the `engine` package: T30 (`engine/`: runner, estimator, guards, evaluation, decision store, `CareGuard`), T35 (`engine/care_windows/`: windows, occurrences, calibration, recurrence, snooze limits, Upcoming, Attention), T37 (`engine/nudge_planning/`: care days, release, reminders, escalation, the nudge store; `nudges.md`). Rules: `care-rules.md`. Owned tables: "engine" in `domain.md` §7.

Consumers: services (`CareGuard`), bot, web, care, ai (`guarded_advice`, `EvaluationState`), the foundation's tick loop (`JobRunner`).

## 1. DTOs

Display texts in these DTOs are composed in the language the caller passes (`lang`, `i18n.md` §4); English by default.

```python
class Hold(BaseModel):
    kind: Literal["water", "feed"]
    reason: str                          # display-ready
    evidence: tuple[Evidence, ...]

class AdviceAlert(BaseModel):
    kind: Literal["urgent", "pest"]      # urgent: an open urgent alert (weather alerts included); pest: an active pest protocol
    summary: str                         # display-ready; stays visible beside a check request

class GuardedAdvice(BaseModel):
    plant_id: PlantId
    computed_at: datetime
    plant_revision: int
    care_state_revision: int
    action: DecisionAction               # what may be advised now
    next_on: date | None                 # expected next watering or check day (an estimate unless a task fixes it)
    amount_ml: int | None
    amount_range_ml: tuple[int, int] | None   # Technique.amount_min_ml, amount_max_ml; None when the technique has none
    technique: str | None                # display-ready: CareAdvisor.technique_for(plant_id).text, guarded
    check_kind: CheckKind | None         # when action is check_first
    feed: FeedAdvice                     # full, half or held
    holds: tuple[Hold, ...]              # active holds on watering and feeding
    evidence: tuple[Evidence, ...]       # facts (is_estimate False)
    estimates: tuple[Evidence, ...]      # estimates (is_estimate True)
    estimate_flags: tuple[EstimateFlag, ...]
    alerts: tuple[AdviceAlert, ...]
    decision_id: DecisionId | None
    decision_source: DecisionSource | None

class CareWindow(BaseModel):
    earliest_on: date
    latest_on: date

class EstimatorOutput(BaseModel):
    interval_days: float                 # current estimate, learned factor applied
    unlearned_interval_days: float
    ready_on: date | None                # estimated dry/ready day; None: water culture
    learned_factor: float                # 0.5-2.0; 1.0 without history
    factors: Mapping[str, float]         # name -> factor applied
    season: GrowthSeason
    calibration_cycles_completed: int
    no_cycle_yet: bool
    is_estimate: bool                    # always True; kept explicit for display

class CycleEstimate(BaseModel):          # per past cycle, for the health rules
    watering_id: CareEntryId             # the cycle-starting watering (joins Care.cycles)
    cycle_started_at: datetime
    estimated_ready_on: date
    interval_days: float
    first_ready_reading_at: datetime | None
    reading_at_due: ReadingMeaning | None   # the latest reading on the estimated ready day, if any

class ExtraTask(BaseModel):
    kind: TaskKind                       # must be in CHORE_KINDS (plantnurse.domain.enums); a validator rejects any other kind
    due_in_days: int
    note: str

class GuardOverride(BaseModel):
    guard: str                           # stable guard name, e.g. "wet_veto", "check_first_trouble", "twelve_hours"
    from_action: DecisionAction
    to_action: DecisionAction
    reason: str

class Decision(BaseModel):
    id: DecisionId
    plant_id: PlantId
    local_date: date
    made_at: datetime
    source: DecisionSource
    action: DecisionAction               # after guards
    proposed_action: DecisionAction | None
    due_on: date
    urgency: Urgency
    amount_ml: int | None
    technique_hint: str | None
    reason: str                          # built from the guarded outcome
    confidence: float | None
    review_on: date
    extra_tasks: tuple[ExtraTask, ...]
    status_suggestion: PlantStatus | None
    question: str | None
    input_hash: str
    plant_revision: int
    care_state_revision: int
    guard_overrides: tuple[GuardOverride, ...]
    clamped_fields: tuple[str, ...]
    failure_kind: str | None
    superseded_at: datetime | None

class UpcomingDay(BaseModel):
    day: date
    is_care_day: bool
    plant_ids: tuple[PlantId, ...]
    occurrence_ids: tuple[OccurrenceId, ...]

class PlantUpcoming(BaseModel):
    plant_id: PlantId
    next_kind: TaskKind | None
    next_on: date | None
    occurrence_id: OccurrenceId | None   # None when the date comes from the estimator
    is_estimate: bool

class Upcoming(BaseModel):
    from_date: date
    days: tuple[UpcomingDay, ...]        # from_date .. from_date + days - 1
    next_care_day: date | None
    next_care_day_plant_count: int
    plants: tuple[PlantUpcoming, ...]    # every active plant, by next_on (None last), then plant ID

class AttentionItem(BaseModel):
    plant_id: PlantId
    rank: int                            # 1 = most severe
    status: PlantStatus
    overdue_count: int
    open_urgent_alerts: int
    open_risks: int
    reasons: tuple[AttentionReason, ...]
```

`Evidence`, `CompletionCheck` (`Fine | AlreadyResolved | AdviceChanged`) are defined in `services.md`. Enums `FeedAdvice`, `EstimateFlag`, `AttentionReason`: `domain.md`.

```python
def guard_action(proposed: DecisionAction, advice: GuardedAdvice) -> DecisionAction: ...
```

Sync and pure, in `plantnurse.domain.engine` (T02b builds it). It returns `advice.action` when `proposed` is `water` and `advice.action` is not `water`; otherwise it returns `proposed`. Whoever applies the guards to a proposed action outside `guarded_advice` uses it (the decision engine, T30; the reference replay, T51).

## 2. Evaluation state

The compact per-plant input to the decision advisor (`ai-routes.md`, `DecisionAdvisor.advise`). Built by T30.

```python
class ReadingSummary(BaseModel):
    check_kind: CheckKind
    level: ReadingLevel
    meaning: ReadingMeaning
    happened_at: datetime
    hours_ago: float
    in_current_cycle: bool

class WateringSummary(BaseModel):
    kind: CareKind
    happened_at: datetime
    days_ago: float
    approximate: bool
    origin: CareOrigin

class LightSummary(BaseModel):          # from Light.light_verdict (light-weather.md); every value None when it raises NotAvailable
    band: LightBand | None               # LightVerdict.band; None: not available
    growing_season_dli: float | None     # LightVerdict.growing_season_dli
    survival_min: float | None           # LightVerdict.thresholds.survival_min
    good_growth_min: float | None        # LightVerdict.thresholds.good_growth_min
    direct_sun_hours: float | None       # LightVerdict.current_month_sun_hours
    scorch: bool                         # LightVerdict.scorch_risk; False when not available
    unavailable_reason: UnavailableReason | None   # the NotAvailable reason; None when available

class EvaluationState(BaseModel):
    plant_id: PlantId
    local_date: date
    plant_revision: int
    care_state_revision: int
    species_key: SpeciesKey | None
    species_name: str | None
    profile_source: ProfileSource
    profile_reviewed: bool
    medium: GrowingMedium
    watering_sensitivity: WateringSensitivity | None   # None: unknown class (Engine rule 12)
    light_class: LightClass | None
    sun_tolerance: SunTolerance | None
    misting_helps: bool | None
    humidity_need: HumidityNeed | None    # the profile's humidity need; None: unknown class (owner decision 2026-12-15, QA round 3 choices)
    feeding_months: tuple[int, ...]
    dormant_now: bool
    status: PlantStatus
    status_trend: ReviewTrend             # the trend of Health.latest_review(plant_id) when it is at most 14 days old, else unclear
    recently_upgraded: bool
    new: bool
    calibrating: bool
    days_since_watering: float | None     # None: unknown
    current_reading: ReadingSummary | None
    recent_waterings: tuple[WateringSummary, ...]   # last 5, newest first
    recent_readings: tuple[ReadingSummary, ...]     # last 5, newest first
    estimate: EstimatorOutput
    light: LightSummary
    outdoor: bool
    rain_exposed: bool
    rain_in_last_24h: bool
    outdoor_weather: WeatherSummary | None          # Weather.summary(local_date), light-weather.md; outdoor plants only; None when it raises NotAvailable
    heating_season: bool | None                     # Weather.heating_season().on; None when it raises NotAvailable
    open_symptoms: tuple[SymptomKind, ...]
    open_issue: IssueKey | None
    nutrient_deficiency: bool
    standing_risks: tuple[StandingRiskKind, ...]
    technique_method: str | None
    amount_range_ml: tuple[int, int] | None
    pot_size: PotSize
    drainage: Drainage
    notes: tuple[str, ...]                # the 5 newest user-written notes for the plant (Notes.list), newest first; the advisor fences them as data
    guards: GuardedAdvice                 # what the guards allow right now
```

The **input hash** is `content_hash` of the state with the whole `guards` field removed, and with `local_date`, every `hours_ago` and `days_ago`, `days_since_watering` and `estimate.ready_on` removed (fields that change only because time passed), and with `humidity_need` removed (read by chore planning only, never sent to the advisor) (owner decision 2026-12-15, QA round 3 choices); the review's `status_trend` is hashed as the review gave it, never as aged to `unclear` after 14 days, so a review only ageing changes no hash (QA round 6, 2026-12-16). A plant whose inputs did not change has the same hash from one day to the next.

## Protocol: Engine

```python
class Engine(Protocol):
    async def guarded_advice(self, plant_id: PlantId, *, lang: Language = Language.en) -> GuardedAdvice: ...  # i18n.md §4
    async def can_complete(self, occurrence_id: OccurrenceId, seen_care_revision: int, *, lang: Language = Language.en) -> CompletionCheck: ...  # lang: the evidence of AdviceChanged (i18n.md §4)
    async def window_for(self, kind: TaskKind, origin: TaskOrigin, plant_id: PlantId, due_on: date) -> CareWindow: ...
    async def snooze_limit(self, occurrence_id: OccurrenceId) -> date | None: ...
    async def next_check_in_days(self, plant_id: PlantId, meaning: ReadingMeaning) -> int: ...
    async def estimate(self, plant_id: PlantId) -> EstimatorOutput: ...
    async def cycle_estimates(self, plant_id: PlantId, *, limit: int = 6) -> tuple[CycleEstimate, ...]: ...
    async def evaluation_state(self, plant_id: PlantId) -> EvaluationState: ...
    async def upcoming(self, from_date: date, days: int = 14) -> Upcoming: ...
    async def attention(self) -> tuple[AttentionItem, ...]: ...
    async def evaluate_now(self, plant_id: PlantId) -> Decision: ...
    async def chore_cadences(self, plant_id: PlantId) -> dict[TaskKind, ChoreCadence]: ...
    async def cadence_answered(self, plant_id: PlantId, kind: TaskKind) -> bool: ...
    async def set_chore_cadence(self, actor: Actor, plant_id: PlantId, kind: TaskKind, cadence: ChoreCadence) -> None: ...
```

1. `guarded_advice` follows `care-rules.md` §4–§5 on live facts (it never uses a cached decision's action without re-applying the guards). Action `alert` comes only from the plant's current decision (`DecisionStore.current`) and no guard changes it. It writes nothing. Archived plant: `NotFound`. A pest alert and a check request for the same plant are both returned. `alerts` holds one `urgent` entry per nudge in `NudgeStore.open_alerts(today, plant_id)` (`nudges.md` NudgeStore rule 16), then one `pest` entry whose summary is `CareAdvisor.active_pest_protocol(plant_id).text` (`care-advisor.md`) when that is not None. Nothing else is an alert.
2. **Evidence wording.** The engine builds every `Evidence.summary` (in `GuardedAdvice`, holds and `AdviceChanged`) as display-ready English: the household time zone, member display names ("Soil reported wet today at 07:55 by Anna"), and estimates marked as such ("probably dry by Thursday (estimate)"). The bot and the Mini App show it as given, so both word evidence identically; there is no text-key catalogue.
3. `can_complete` follows `care-rules.md` §5.2: fine / already resolved (by, at) / advice changed (evidence: the records that moved the revision).
4. `window_for` follows `care-rules.md` §6. It is pure given the plant's status, class, medium and estimate.
5. `snooze_limit` follows `care-rules.md` §9.4: None when snooze is not offered (stressed or critical plants; follow-ups, rescue checkpoints, pest-protocol items, checks, reservoir checks, photo requests and intake questions), including when tomorrow is past the limit, and while the occurrence's window has not opened (today < `earliest_on`, in any state; a snoozed item's `earliest_on` is its `snoozed_until`) (owner decision 2026-12-13, QA round and final QA round). The bot and the Mini App offer snooze only from this answer.
6. `next_check_in_days`: after `not_ready` max(1, round(0.3 × interval)); after `veto` max(2, round(0.5 × interval)); after `ready` 0 (starting values). Interval is `estimate().interval_days`.
7. **Estimator** (T30; numbers in `engine/constants.py`, starting values): days until ready = base interval for the watering class and season × factors × learned factor. Base intervals (growing / rest months): moisture-loving 5 / 8; average 8 / 12; drought-tolerant 14 / 28; unknown class as average. A day counts as a rest-month day when `is_rest_day(day, dark_months)` (`light-weather.md` §2.12): its month is a rest month, or the day 14* days later falls in one, so intervals stretch two weeks before the dark months begin (owner decision 2026-12-13). Whether a cycle is a rest or a growing cycle is decided by `is_rest_day` on the cycle's start day, for the current estimate exactly as for `cycle_estimates`, so a due date never jumps when the lead window begins (owner decision 2026-12-13, QA round). Rest months are `Weather.dark_months()`; when it raises `NotAvailable` (no location, or the archive is not complete), `fallback_dark_months(latitude)` (`light-weather.md` §2.12; October to March, April to September south of the equator), and the date is flagged an estimate. A species profile's own watering intervals reach the advisor only; the estimator uses this class table. Factors: light too dark ×1.3, low ×1.15, good ×1.0, very bright ×0.85; pot under 12 cm ×0.8, over 25 cm ×1.2; terracotta ×0.85; no drainage ×1.2; heating season (`Weather.heating_season().on`; ×1.0 when it raises `NotAvailable`) ×0.85; near a radiator in the heating season ×0.85; outdoor in a growing month ×0.7; unknown facts ×1.0 (flagged as estimate). The **learned factor** is recomputed from non-voided history each time (never stored): per cycle with a ready reading, observed = elapsed days at its first ready reading ÷ the unlearned estimate; with none but a not-ready reading at or after the unlearned estimate, (elapsed days at the latest such reading + 1) ÷ the unlearned estimate; geometric mean over the last 5 cycles that have one, clamped 0.5–2.0; 1.0 with none. Bark uses "light and silvery" as ready; clay pebbles learn the refill interval from "empty or low"; water culture has a fixed 7-day water change. An intake watering seeds the first estimated ready day of a plant with no cycle.
8. `cycle_estimates` returns one item per cycle-starting watering, newest first, at most `limit`: the estimate as it stood for that cycle, computed from the history before the cycle started.
9. `upcoming` applies the care-day rule (`care-rules.md` §7.1) to open occurrences over the range, with the same lapse, the same 2-per-message cap on intake questions and the same carried items (`care-rules.md` §7 rule 9: items carried from a message that missed the cut-off make that morning a care day) as planning (QA round 3 fixes, 2026-12-15); each active plant's next expected action comes from its earliest open occurrence, else from the estimator (`is_estimate` True).
10. `attention` (T35) lists active plants that need attention: status not healthy, an overdue must-do item, an open urgent alert (`NudgeStore.open_alerts(today)`, `nudges.md` NudgeStore rule 16), or an open standing risk (`CareAdvisor.open_risks()`). Ordered: critical before stressed before healthy; then more overdue items; then more open urgent alerts; then more open risks; then nickname; then ID. `rank` is the 1-based position. The bot's "needs attention" filter, Triage and the Mini App dashboard all use it.
11. `evaluate_now` runs one plant's evaluation at once (system actor) and returns the stored decision.
12. **Watering class.** A plant's watering class is the `watering_sensitivity` of `SpeciesKnowledge.get(plant.species_key)` when the plant has a species key and that returns a profile, else of `SpeciesKnowledge.generic_profile()` (`ai-routes.md`). A class taken from the generic profile is the **unknown class**: `EvaluationState.watering_sensitivity` is None for it, and every rule that names a class treats it as average. A stored profile whose `source` is `generic` counts as the generic profile (QA round 3 fixes, 2026-12-15).
13. **Chore cadence** (owner decision 2026-12-14, QA round 3) (`care-rules.md` §7 rule 11). `chore_cadences(plant_id)` returns the plant's chore kinds whose cadence is not `normal` (empty when none); unknown or archived plant: `NotFound`. `cadence_answered(plant_id, kind)` is true once any `set_chore_cadence` for that plant and kind was made, Keep included (the `cadence_chosen` key below), so a surface can tell a question already answered elsewhere (QA round 6, 2026-12-16); unknown or archived plant: `NotFound`. `set_chore_cadence`: admin or helper (else `PermissionDenied`); unknown or archived plant `NotFound`; a kind outside `CHORE_KINDS` is `ValidationFailed("kind", "not_a_chore")`. Stored in the engine's `package_state` (`cadence:<plant_id>:<kind>`, removed for `normal`); writes no event and changes no revision. `half`: the plant's interval for that kind is doubled from its next recurrence on, and the open occurrence of that kind is re-dated to its due day + one more interval, or superseded when its kind does not apply on that day (a feed outside the feeding months) (QA round 3 fixes, 2026-12-15). `stopped`: the plant's open occurrence of that kind is superseded by the system and none is created while stopped (also not by the spring round). Back to `normal` from `stopped`: the next one is created like a first chore of that kind, every time, even after several changes on one day (QA round 3 fixes, 2026-12-15); from `half`: the open occurrence moves back by the extra interval `half` gave it, never before today (owner confirmed 2026-12-15, QA round 3 fixes). Setting the cadence it already has changes no task (it still answers the question, below). Answering a cadence question with Keep is `set_chore_cadence(..., normal)`. Every `set_chore_cadence` for a plant and kind, from the question or the Chores screen, Keep included, answers that question: it is never asked again for that plant and kind, and a waiting one is dropped. A question delivered but never answered waits again the next time that plant's chore of that kind lapses (owner decision 2026-12-15, QA round 3 choices). The engine keeps, in `package_state`, `cadence_chosen:<plant_id>:<kind>` once answered (owner decision 2026-12-15, QA round 3 choices), `cadence_asked:<plant_id>:<kind>` once delivered or answered, and, until a care message carrying the question has a `sent` delivery, `cadence_pending:<plant_id>:<kind>`; the cut-over day of `care-rules.md` §7 rule 11 is `lapse_since`).

## Protocol: CareGuard

```python
class CareGuard(Protocol):
    async def can_complete(self, occurrence_id: OccurrenceId, seen_care_revision: int, *, lang: Language = Language.en) -> CompletionCheck: ...  # lang: the evidence of AdviceChanged (i18n.md §4)
    async def water_allowed(self, plant_id: PlantId, *, with_reading: Reading | None = None) -> bool: ...
```

The guard the engine hands to services (T30 provides it with `container.provide(CareGuard, ...)`; T14 consumes it). Services look it up with `container.get(CareGuard)` at call time, never at registration, because services register before the engine. `can_complete` equals `Engine.can_complete`. `water_allowed` is true exactly when `guarded_advice(plant_id).action` would be `water` (for clay pebbles: a refill), evaluated as if `with_reading` were already recorded. `Care.record_reading` passes the reading it is writing, because its transaction is not committed yet and the engine reads committed data only.

## Protocol: DecisionStore

```python
class DecisionStore(Protocol):
    async def current(self, plant_id: PlantId, on: date) -> Decision | None: ...
    async def history(self, plant_id: PlantId, *, limit: int = 20) -> tuple[Decision, ...]: ...
    async def for_date(self, on: date) -> tuple[Decision, ...]: ...
    async def all_covered(self, on: date) -> bool: ...
```

1. A decision is **current for date D** when it is not superseded and either it was made for D, or it was made earlier, its `review_on` is after D and the plant's input hash is unchanged. `current` returns the newest such decision.
2. `all_covered(D)`: every active plant has a current decision for D or a `failure_default` decision for D.
3. `history`: newest first, superseded included. Writes happen only inside the engine.

## Protocol: JobRunner

```python
class JobRunner(Protocol):
    async def run_due(self, now: datetime) -> None: ...
    async def next_due(self, now: datetime) -> datetime | None: ...
    async def run_now(self, name: str, now: datetime) -> JobOutcome: ...
```

The protocol class is defined in `plantnurse.container` (T01, so the tick loop can use it before the domain modules exist) and re-exported by `plantnurse.domain.engine`. T30 provides it (`container.provide(JobRunner, ...)`); the foundation's tick loop calls `run_due(now)` every `DEFAULTS.tick_seconds` (30 s; `app.md` §5). Until a runner is provided, the tick loop runs its built-in minimal runner (`foundation.backup` only).

1. Jobs come from the container's job registry (`app.md`): name, `Schedule`, `after`, coroutine `async def job(now: datetime) -> None`, optional `wake`.
2. **Run keys.** `Daily`, `Weekly`, `Monthly`: `<name>:<local date>`. `Interval(seconds)`: `<name>:<slot start as UTC ISO>` with slots aligned to the Unix epoch. `EveryTick` jobs run on every `run_due` and are not recorded in `job_runs`. A run key that has a run record is never run again, except one retry of a run left `running` by a restart (recorded `interrupted`, then retried once).
3. **Local-date jobs** run once per local date at their time in the household zone. A `SettingRef` time is read from `Household.settings()` at each check, so a changed setting applies the same day if its new time is still ahead. If the process was down at the scheduled time, the job runs as soon as `run_due` is called later that date (catch-up; late is never skipped). A time that does not exist on a clock-change day runs at the next valid minute; a time that occurs twice runs at its first occurrence only. `Monthly(day, at)` runs on that day of the month (the last day when the month is shorter).
4. **After.** A job with `after` waits until each named job has a run record (any outcome) for the same local date (for an `Interval` predecessor: a run that finished on that local date). If one is still missing 30 minutes after this job's scheduled time, it runs anyway and logs which and why. Names nobody registered are ignored.
5. One failing job is recorded `failed` (exception type logged) and never stops the runner or other jobs. `run_due` never raises.
6. `next_due(now)`: the earliest instant after `now` at which some job becomes due: scheduled times, interval slots, and each `EveryTick` job's `wake(now)` hint when it gives one (an `EveryTick` job without a hint contributes nothing). Test harnesses advance time to it instead of ticking every 30 seconds.
7. `run_now(name, now)`: runs that job immediately under its current run key if it has none yet (otherwise returns the recorded outcome), ignoring its schedule but honouring `after` without waiting.

## 3. Evaluation (T30)

1. **Morning order**, household zone: `weather.sync` → `light.yesterday` → `care.risks` → `engine.evaluate` (at the `evaluation_time` setting, after `light.yesterday` and `care.risks`, so it sees today's light and risks) → `engine.plan` (after `engine.evaluate`). Evaluation sends nothing.
2. **Selection.** Active plants whose review date has arrived (`review_on ≤ today`), whose input hash changed since their last decision, or that have no current decision. A due review always runs. Unchanged plants with a future review date make no advisor call.
3. **Calls.** One advisor call first, then the rest with concurrency 4 (`DEFAULTS.ai_decision_concurrency`).
4. **Applying a result** (the late rule). Re-load the plant when the answer returns. If the plant revision changed or the plant was archived meanwhile, store the result as superseded history and queue the plant again. Otherwise apply the guards to the facts as they are now, build the displayed reason and amount from the guarded outcome, clamp out-of-range values (due 0–60 days; review 1–14 days then capped at 3 for stressed and 1 for critical; confidence 0–1; reason ≤ 140 characters cut at a word with an ellipsis; at most 3 extra tasks; question ≤ 200 characters; amount within 0.5–1.5 × the technique's range) counting each clamp (in the decision's `clamped_fields` and in the monthly counter `package_state` (`engine`, `clamps:<YYYY-MM>`), value `{"<field>": n}`), store the decision (system actor) and write `decision_stored`. A decision's extra tasks, question and status suggestion are stored and shown on the plant card; they never create occurrences or change the status.
5. **Failures.** An `AdvisorFailure` result (`ai-routes.md` DecisionAdvisor; `advise` never raises `AIError`) uses the estimator: source `fallback`, guarded identically. Any other exception for a plant gives that plant a guarded "check first" decision with source `failure_default` and `failure_kind` set, logged with the plant ID; one failing plant never blocks the others.
6. **Progress and completion.** Per-plant progress for the date is kept in `evaluation_progress`; after a crash only the remaining plants are evaluated. When `all_covered(today)` first holds, write one `evaluation_completed` for that date.
7. **On demand.** A plant created after that day's evaluation is evaluated at once (on `plant_created`).
8. **Re-evaluation** (job `engine.reevaluate`, `EveryTick`). A care entry, reading (including one recorded by completing a task, which arrives as `occurrence_resolved` with a reading `record_ref` and no `reading_recorded`; care windows re-date the next check from it the same way), void, photo added or linked, health change (status, symptom, diagnosis), species or facts or placement change, environment event or `weather_alert` for a plant queues it; `species_profile_changed` queues every active plant of that species; snoozes and claims do not, nor do `light_updated` and `heating_season_changed` (the next morning's evaluation sees them through the input hash, after `light.yesterday`). If no evaluation of that plant started in the last 30 minutes (`DEFAULTS.reevaluation_collapse`) it runs at once; otherwise exactly one runs 30 minutes after the previous one started. The queue lives in `package_state` (`engine`, `reeval:<plant_id>`), value `{"run_at": <UTC ISO> | null, "last_started_at": <UTC ISO> | null}`: `run_at` is when the queued re-evaluation runs (null: none queued), `last_started_at` when the plant's latest evaluation (morning or re-evaluation) started. The engine deletes the key on `plant_purged`.

## 4. Occurrences, windows and planning inside the engine (T35, T37)

1. T35 subscribes to `decision_stored` and keeps each plant's `water`/`check` (or `refill`/`reservoir_check`) occurrence in line with its current decision (create, re-date, supersede), with `window_for`; creates first checks, calibration checks, chore recurrences, diagnosis follow-ups and intake questions (`care-rules.md` §10); and re-dates after not-ready and veto readings (`care-rules.md` §7.3). A skip decision that no guard made creates its watering or check from the earliest day of its window, and a decision older than the plant's latest watering creates none (`care-rules.md` §10, `decision` row) (owner decision 2026-12-15, combined care days). **Spring wake-up** (owner decision 2026-12-13): on the first evaluation on or after the year's growing start (`growing_start(today, dark_months)` reached from a dark month, `light-weather.md` §2.12) and no more than 14* days after it (a later first evaluation, such as a fresh install in summer, runs no round that year), once per year (marker `spring:<year>` in `package_state`), T35 re-dates to that day, for every active plant, the open `repot_check` due within the next 180* days and the first `feed` of the feeding season when the plant's feeding months include that month (an open recurrence `feed` is the first of the season only when the plant has no non-voided feed care entry since the first day of the dark months that just ended (owner decision 2026-12-13, QA round)), so they arrive together in one care message. Items already due on or before that day are left alone; the guards still decide whether feeding is allowed (`guarded_advice`). Each plant is handled on its own: an error for one plant is logged (identifiers and types only) and the round goes on with the others (owner decision 2026-12-13, QA round); the marker is written once every plant succeeded, and a retry within the window skips the plants already woken that year (their IDs are kept under `spring:<year>:woken` until the marker is written) (owner decision 2026-12-13, final QA round). It exposes, inside the engine package, an idempotent `reconcile_occurrences(local_date)` that brings every plant's occurrences in line with its current decision. The engine creates no occurrence for an archived plant; `Inventory.archive` cancels its open ones (`services.md` Inventory rule 7).
2. T37's planning (job `engine.plan`, after `engine.evaluate`, and again on `evaluation_completed`) first calls `reconcile_occurrences(today)`, then plans, so it never depends on event delivery order. Care days use the pure function `care_days(items, preferred_days, from_date, days, *, drought_waterings=frozenset(), healthy_plants=None, zone=None)` that T35 provides (`healthy_plants`: the plants whose must-do items back off, `care-rules.md` §7 rule 1, with one shared phase and each item's start day counting its creation day in the household `zone` (None ignores the creation day); None means none do; QA round and final QA round 2026-12-13) in `engine/care_windows/`, the same one `Engine.upcoming` uses.
3. Sub-packages are discovered by `engine.register`: `engine.care_windows` and `engine.nudge_planning` are imported and their `register(container)` called if they exist (`app.md` §2 rule 4).

### CareWindowsPart (internal seam)

```python
class CareWindowsPart(Protocol):
    async def window_for(self, kind: TaskKind, origin: TaskOrigin, plant_id: PlantId, due_on: date) -> CareWindow: ...
    async def snooze_limit(self, occurrence_id: OccurrenceId) -> date | None: ...
    async def upcoming(self, from_date: date, days: int = 14) -> Upcoming: ...
    async def attention(self) -> tuple[AttentionItem, ...]: ...
    async def chore_cadences(self, plant_id: PlantId) -> dict[TaskKind, ChoreCadence]: ...
    async def cadence_answered(self, plant_id: PlantId, kind: TaskKind) -> bool: ...
    async def set_chore_cadence(self, actor: Actor, plant_id: PlantId, kind: TaskKind, cadence: ChoreCadence) -> None: ...
```

A `typing.Protocol` in `plantnurse.domain.engine` that splits the Engine between T30 and T35; it has no fake and no suite of its own. `engine.care_windows.register` (T35) provides it with `container.provide(CareWindowsPart, ...)`. T30's `Engine` delegates `window_for`, `snooze_limit`, `upcoming`, `attention`, `chore_cadences`, `cadence_answered` and `set_chore_cadence` to `container.get(CareWindowsPart)` at call time, never at registration; while nothing provides it, those seven raise the container's `LookupError` (`app.md` §1). Other packages call the Engine, never this part.

## 5. Jobs the engine registers

| Name | Schedule | After | Task |
|---|---|---|---|
| `engine.evaluate` | `Daily(SettingRef("evaluation_time"))` | `light.yesterday`, `care.risks` | T30 |
| `engine.reevaluate` | `EveryTick` (wake: the next queued re-evaluation) | — | T30 |
| `engine.first_chores` | `Daily(time(5, 45))` | — | T35 |
| `engine.plan` | `Daily(SettingRef("evaluation_time"))` | `engine.evaluate` | T37 |
| `engine.release` | `EveryTick` (wake: the next planned release) | — | T37 |
| `engine.evening_reminder` | `Daily(SettingRef("evening_reminder_time"))` | — | T37 |
| `engine.expire_claims` | `EveryTick` (wake: the next claim expiry) | — | T37 (calls `Tasks.expire_claims`) |
| `engine.escalate` | `Daily(SettingRef("care_round_time"))` | `engine.plan` | T37 |
| `engine.quiet_week` | `Daily(SettingRef("care_round_time"))` | `engine.plan` | T37 |

## 6. Conformance suites

Suites in `tests/contracts/engine.py`, fakes in `tests/fakes/engine.py` (T03). The Engine has two suites, one per task that builds it:

- `EngineGuardsConformance` (T30): `guarded_advice` with the seven cases (`care-rules.md` §4), readings by medium and class (§1), `can_complete`'s three outcomes, `next_check_in_days` lower bounds, `estimate`.
- `EngineWindowsConformance` (T35): `window_for` every row, `snooze_limit`, `upcoming` and the care-day rule, `attention` ordering.

Further suites: `CareGuardConformance`, `DecisionStoreConformance` (currency rule, coverage), `JobRunnerConformance` (run keys, catch-up, both clock-change cases, `after` with the 30-minute fallback, failing job isolation, `next_due`). `FakeEngine` passes both Engine suites and the fakes pass the rest. From `tests/engine/`, T30 runs `EngineGuardsConformance`, `CareGuardConformance`, `DecisionStoreConformance` and `JobRunnerConformance` against the real code; T35 runs `EngineWindowsConformance` against the real Engine with `engine.care_windows` registered.

### Arrange hooks

`Subject.arrange` provides these hooks. A fake wiring writes its store directly; a real wiring goes through the real services and puts the profile that gives the class into `FakeSpeciesKnowledge` (`ai-routes.md` §13). Real services stamp `recorded_at` with the clock's now, so a real wiring sets the `ManualClock` to `recorded_at` for the write and back afterwards.

```python
class EngineArrange(Protocol):
    async def plant(self, *, medium: GrowingMedium, sensitivity: WateringSensitivity | None, status: PlantStatus, outdoor: bool = False) -> PlantId: ...
        # sensitivity None: no species key, so the generic profile and the unknown class (Engine rule 12)
    async def reading(self, plant_id: PlantId, check_kind: CheckKind, level: ReadingLevel, *, happened_at: datetime, recorded_at: datetime) -> ReadingId: ...
    async def watering(self, plant_id: PlantId, *, happened_at: datetime, recorded_at: datetime, origin: CareOrigin = CareOrigin.app) -> CareEntryId: ...
        # a water entry, or refill for clay pebbles and water_change for water culture

class JobRunnerArrange(Protocol):
    def add(self, name: str, schedule: Schedule, after: Sequence[str], fn: JobFn, *, wake: WakeFn | None = None) -> None: ...
        # registers a job as JobRegistry.add does (app.md §3)
    async def set_setting(self, name: str, value: time) -> None: ...   # a time field of HouseholdSettings, for SettingRef schedules
    async def set_time_zone(self, tz: str) -> None: ...                # the household time zone (an IANA name)

class DecisionStoreArrange(Protocol):
    async def store(self, decision: Decision) -> DecisionId: ...
        # stores the decision as the engine would (decision.id is ignored; the new ID is returned)

class CompletionArrange(EngineArrange, Protocol):   # CareGuardConformance and EngineWindowsConformance
    async def occurrence(self, plant_id: PlantId, kind: TaskKind, due_on: date, *, origin: TaskOrigin = TaskOrigin.decision) -> OccurrenceId: ...
        # an open occurrence of that kind, due that day, with the window the engine gives it
    async def resolve(self, occurrence_id: OccurrenceId) -> MemberId: ...
        # completes the occurrence as a member; returns who
```

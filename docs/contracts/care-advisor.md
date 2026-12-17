# Care advisor: standing risks, light advice, recovery, pests, technique, check wording, monthly report

Code: `plantnurse.domain.care_advisor` (protocol and DTOs, built by T02). Implementation: the `care` package (T34), constants in `care/constants.py`. Fake: `FakeCareAdvisor` in `tests/fakes/care_advisor.py`; suite: `CareAdvisorConformance` in `tests/contracts/care_advisor.py` (T03).

The care package works on why plants decline: it opens and closes standing risks, says where a plant would get enough light, runs recovery and pest protocols as dated task occurrences, says how to water and how to check each plant, and builds a monthly household report. All of it is plain code over stored facts. It calls the AI only for a rescue plan and a stalled-recovery second opinion. It owns the tables `standing_risks` and `care_protocols` (`domain.md` §7) and the `care` keys of `package_state` (§11 below).

## 1. The text rule

1. The advisor turns its own explanation keys into words. Every text field it returns is display-ready: short plain text in the language the caller passes (`lang`, English by default; `i18n.md` §4), no HTML, no Markdown, at most 200 characters, one sentence or a short phrase. Dates inside texts are household-local and written like "Thu 3 Dec"; months like "April".
2. Every text comes with a stable `key` (dotted lower-case, e.g. `risk.no_drainage`, `technique.soak_and_drain`, `spot.brightest_already`). Keys never change meaning once released; consumers may use them for icons, tests and the rich variant, never to build or replace wording.
3. Consumers (bot, web, render) show the texts verbatim, escaped through their own escape helper. They never write advice, check questions or answer labels of their own, and never append "estimate": a text whose content is an estimate already says so ("About 400–650 ml (estimate)"). The `is_estimate` flags exist for styling only.
4. The strings in §4 (check wording) and the outdoor `not_available` text of §5 are normative and identical in the fake and the real implementation. All other texts in this file are starting wording: T34 may refine them without a contract change; keys and the facts they state are normative.

## Protocol: CareAdvisor

Provided by `care` (T34) via `container.provide(CareAdvisor, ...)`. Consumed by: engine (T30: `standing_risks`, `open_risks`, `technique_for`, `active_pest_protocol`), nudge planning (T37: `report_ready`, `mark_announced`), bot (T13 `BotDeps`; T26: `check_wording`, `technique_for`, `recovery_episode`, `current_plan`; T40: `check_wording`, `technique_for`; T50: `standing_risks`, `dismiss_risk`, `best_spot`, `upgrade_suggestion`, `latest_report`, `report_unseen`, `mark_seen`, `check_wording_for`), web (T33: `standing_risks`, `best_spot`, `check_wording`), render (T32: `standing_risks`), ai (T25: `recovery_episode`, the episode and its start for a second opinion, `ai-routes.md`), the demo seed and e2e suites (T52, T53), and the bot's plant card and Today screen (H3: `room_patterns`, `Technique.amount_note`; owner decision 2026-12-13)

```python
from datetime import date, datetime
from typing import Protocol

from plantnurse.domain.actor import Actor
from plantnurse.domain.enums import GrowingMedium, Language, WateringSensitivity
from plantnurse.domain.ids import MemberId, PlantId, RiskId, RoomId


class CareAdvisor(Protocol):
    # Standing risks (§2)
    async def standing_risks(self, plant_id: PlantId, *, lang: Language = Language.en) -> tuple[StandingRisk, ...]: ...
    async def open_risks(self, *, lang: Language = Language.en) -> tuple[StandingRisk, ...]: ...
    async def evaluate_risks(self, plant_id: PlantId) -> tuple[StandingRisk, ...]: ...
    async def dismiss_risk(self, actor: Actor, risk_id: RiskId, reason: str) -> StandingRisk: ...
    async def room_patterns(self, room_id: RoomId | None = None, *, lang: Language = Language.en) -> tuple[RoomPattern, ...]: ...  # §2.3

    # Technique and check wording (§3, §4)
    async def technique_for(self, plant_id: PlantId, *, lang: Language = Language.en) -> Technique: ...
    async def check_wording(self, plant_id: PlantId, *, lang: Language = Language.en) -> CheckWording | None: ...
    def check_wording_for(
        self,
        medium: GrowingMedium,
        sensitivity: WateringSensitivity | None,
        *,
        pot_diameter_cm: float | None = None,
        lang: Language = Language.en,
    ) -> CheckWording | None: ...

    # Light advice (§5)
    async def best_spot(self, plant_id: PlantId, *, lang: Language = Language.en) -> BestSpotAdvice: ...

    # Protocol state (§6, §7)
    async def active_pest_protocol(self, plant_id: PlantId, *, lang: Language = Language.en) -> PestProtocolView | None: ...
    async def recovery_episode(self, plant_id: PlantId, *, lang: Language = Language.en) -> RecoveryEpisode | None: ...
    async def upgrade_suggestion(self, plant_id: PlantId, *, lang: Language = Language.en) -> UpgradeSuggestion | None: ...
    async def current_plan(self, plant_id: PlantId, *, lang: Language = Language.en) -> PlanView | None: ...

    # Monthly report (§8)
    async def build_report(self, month: str) -> MonthlyReport: ...
    async def latest_report(self, *, lang: Language = Language.en) -> MonthlyReport | None: ...
    async def report_ready(self, *, lang: Language = Language.en) -> ReportNotice | None: ...
    async def mark_announced(self, month: str) -> None: ...
    async def report_unseen(self, member_id: MemberId) -> bool: ...
    async def mark_seen(self, member_id: MemberId) -> None: ...
```

General rules:

1. Every method taking a `PlantId` raises `NotFound("plant", id)` for an ID that does not exist (purged or never created). Archived plants are answered like active ones, except as stated in §2.2 rule 11.
2. Only `dismiss_risk` takes an `Actor`. Every other method is a query or a system-side operation with no actor; the care package acts as `SYSTEM` for every write it makes through other protocols.
3. A `month` argument is the string `YYYY-MM` of a household-local calendar month. Anything else raises `ValidationFailed("month", ...)`.
4. No method calls the AI. AI calls happen only in the care jobs of §9 (rescue plan, second opinion).

## 2. Standing risks

```python
from pydantic import BaseModel, ConfigDict
from plantnurse.domain.enums import RiskCloseReason, StandingRiskKind
from plantnurse.domain.ids import DiagnosisId, MemberId, OccurrenceId, PlantId, RiskId


class TriggerFact(BaseModel):
    model_config = ConfigDict(frozen=True)
    name: str          # e.g. "drainage", "pot_diameter_cm", "canopy_width_cm", "growing_season_dli"
    value: str         # canonical text of the value, e.g. "no", "30", "0.8"


class StandingRisk(BaseModel):
    model_config = ConfigDict(frozen=True)
    risk_id: RiskId
    plant_id: PlantId
    kind: StandingRiskKind
    key: str                                   # "risk.<kind>"
    explanation: str                           # why it matters, display-ready
    fix: str                                   # the one-time fix, display-ready
    trigger: tuple[TriggerFact, ...]           # the facts that opened it, sorted by name
    is_estimate: bool                          # see the table in 2.1
    opened_at: datetime
    fix_occurrence_id: OccurrenceId | None
    source_diagnosis_id: DiagnosisId | None    # set when a diagnosis opened it
    closed_at: datetime | None = None
    close_reason: RiskCloseReason | None = None
    closed_by: MemberId | None = None
    close_note: str | None = None              # the admin's dismissal reason (standing_risks.close_note)
```

### 2.1 Triggers

Starting values are marked `*` (not from the owner's defaults). "Known" means recorded by a person; a default or estimate is not known.

| Kind | Opens when (all conditions) | Media | Known false when (closes) | `is_estimate` |
|---|---|---|---|---|
| `no_drainage` | `plants.drainage = no` | soil, unknown, bark | drainage = yes | false |
| `pot_too_large` | pot diameter > 2 × canopy width* and pot diameter − canopy width ≥ 10 cm*. Pot diameter: `pot_diameter_cm`, else the `PotSize` nominal diameter (`domain.md` §5); canopy width: the current placement's `canopy_width_m` × 100. Both must be known: pot size `unknown` with no diameter, or no canopy width, never opens it | all | both known and the condition false | true |
| `too_dark` | the plant's growing-season light (mean level-plane daily light of its six brightest months) is below its light class's survival minimum: `too_dark` in `Light.light_risk_basis(...).risks`. Never judged on the current month | all | the light basis is available and `too_dark` is not in its risks | true |
| `scorch_risk` | `scorch_risk` in `Light.light_risk_basis(...).risks` (`light-weather.md` §3.6) | all | the light basis is available and `scorch_risk` is not in its risks | true |
| `radiator` | `plants.near_radiator` and `Weather.heating_season().on` | all | flag cleared, or heating season false | false |
| `cold_draught` | indoor plant with a known position; a window in the same room with `opens_for_airing` lies within 1.0 m* (horizontal distance from the canopy centre to the nearest point of the window opening, `Inventory.nearest_windows`); and the lowest non-null `temperature_c` of `Weather.forecast(36)` (the next 36 h) is at or below 0 °C*. Windows that do not open never count | all | no such window, or that forecast minimum is above 0 °C | true |
| `species_unknown` | `plants.species_key` is null | all | a species is set | false |
| `chronically_wet` | in each of the two most recent consecutive cycles that reached their estimated due day: a non-voided reading of level `wet` (not `moist`, not `still_moist`) that happened on or after the estimated due day and before the next cycle-starting watering | soil, unknown only | the most recent cycle that reached its due day has no such reading | true |
| `dries_too_fast` | in two different cycles among the last three: a `drooping` symptom observed before that cycle's estimated due day, or a ready reading that happened before 60%* of that cycle's estimated interval | soil, unknown, bark | fewer than two of the last three cycles qualify | true |
| `new_to_home` | `plants.new_to_home_on` is set and today < that date + 14 days | all | 14 days have passed, or the date is cleared | false |
| `outgrown_pot` (owner decision 2026-12-13) | `plants.plant_height_cm` is set and more than 3 times the pot diameter (`pot_diameter_cm`, else the `PotSize` nominal diameter); pot size `unknown` with no diameter never opens it | all except water culture | both known and the condition false; or a non-voided `repot` care entry that happened on or after the household-local day it opened (a repot logged with an earlier date does not count (owner decision 2026-12-14, QA round 3)), which closes it `resolved` whatever the trigger's state (known or unknown) and then holds it closed like a dismissal (§2.2 rule 6) while the trigger keeps holding (owner decision 2026-12-13, QA round); voiding that repot takes the hold away and the risk opens again while the trigger holds (QA round 3 fixes, 2026-12-15) | true |

Cycles come from `Engine.cycle_estimates(plant_id)` (`engine.md`), newest first: a cycle's start is `cycle_started_at`, its estimated due day `estimated_ready_on`, its estimated interval `interval_days`. Readings come from `Care.readings`; symptoms from `Health.symptoms(plant_id, since=..., include_closed=True)`. Bark and reservoir plants never get `chronically_wet`; reservoir and water-culture plants never get `dries_too_fast` or `no_drainage`.

**The plant's profile**, everywhere in this file: `SpeciesKnowledge.get(plant.species_key)`, or `SpeciesKnowledge.generic_profile()` when the plant has no species or no stored profile (`ai-routes.md`). Light queries take its `light_class` and `sun_tolerance`. When Light raises `NotAvailable` (no location, no placement, archive not complete), no light-based risk opens and none closes. When `Weather.heating_season()` raises `NotAvailable`, `radiator` neither opens nor closes; when `Weather.forecast` raises `NotAvailable` or returns no hour with a temperature, `cold_draught` neither opens nor closes.

### 2.2 Rules

1. **One open risk per plant and kind.** `evaluate_risks` opens a risk when its trigger holds and no open risk of that kind exists for the plant; it never duplicates (the table's partial unique index backs this). Running it any number of times with unchanged facts changes nothing and writes no event.
2. **Closing.** An open risk closes when its "known false" condition holds. Unknown never closes a risk (a drainage fact changed from `no` to `unknown` leaves `no_drainage` open). Close reason: `resolved` when the risk's fix occurrence was completed before the condition went away, otherwise `condition_gone`. `closed_by` is null for both.
3. **Fix occurrence.** Opening a risk creates exactly one occurrence through `Tasks.create`: kind `risk_fix`, origin `risk_fix`, due today, window from `Engine.window_for`, `source_ref` `risk:<risk_id>`, payload `{"risk_kind": kind, "text": fix}`, idempotency key `care:risk_fix:<risk_id>`, actor `SYSTEM`. Exception: `new_to_home` creates no `risk_fix` occurrence; its fix is the pest watch (§7 rule 7) and `fix_occurrence_id` names the first pest-watch inspection. When a risk closes, its fix occurrence, if still open or snoozed, is cancelled (`Tasks.cancel(SYSTEM, ..., reason="risk_closed")`); when `new_to_home` closes, the pest watch ends `cancelled` and its open inspection is cancelled the same way (owner confirmed 2026-12-15, QA round 3 fixes). Completing the fix occurrence alone never closes the risk. Exception (owner decision 2026-12-13): the fix occurrence of `outgrown_pot` is due on `growing_start(today, dark_months)` (`light-weather.md` §2.12): today outside the dark months, else the first day after them, so repotting waits for spring.
4. **Diagnosis-noticed risks.** On `diagnosis_recorded`, each kind in `DiagnosisContent.risks_noticed` opens a risk with `source_diagnosis_id` set and trigger `(("diagnosis_id", "<id>"),)`, unless one of that kind is already open (then nothing changes). A kind with an active hold (rule 6, including the repot hold of `outgrown_pot`) is not opened from a diagnosis, and `outgrown_pot` is never opened from a diagnosis: it is measured only (owner decision 2026-12-13, QA round). Such a risk is `is_estimate = true` and closes only when the admin dismisses it or the table's "known false" condition holds (`chronically_wet` and `dries_too_fast` from a diagnosis close only by dismissal).
5. **Dismissal.** `dismiss_risk(actor, risk_id, reason)`: admin only (`PermissionDenied` for helper, stranger and system); `NotFound("risk", id)`; `reason` stripped must be 1–200 characters (the risk dismissal reason limit, `domain.md` §6), else `ValidationFailed("reason", ...)`. It closes the risk with `close_reason = dismissed`, `closed_by` = the admin, stores the reason in `standing_risks.close_note`, cancels the open fix occurrence, and writes one `risk_closed` event. Dismissing a risk that is already closed returns it unchanged and writes nothing (idempotent).
6. **A dismissal holds while the trigger holds.** After a dismissal, re-evaluation does not reopen that kind for that plant as long as its trigger keeps holding. The first evaluation that finds the trigger not holding ends the hold; a later trigger opens a new risk. A dismissal of a risk opened from a diagnosis (`source_diagnosis_id` set) instead holds for 90* days from the dismissal, whatever the measured trigger says, and while it holds neither a diagnosis nor a measured trigger opens that kind for that plant (owner decision 2026-12-13, final QA round). The hold is kept in `package_state` (`dismissed:<plant_id>:<kind>`).
7. **When evaluation runs.** `evaluate_risks(plant_id)` is the one evaluation entry point. The care subscribers call it for the affected plants on `plant_created`, `plant_facts_changed`, `species_set`, `species_profile_changed` (every plant of that key), `placement_changed`, `reading_recorded`, `occurrence_resolved` whose `record_ref` is a reading (a check done through its task records the reading with no `reading_recorded`, `events.md` §2), `voided` (each of its `plant_ids`), `care_logged`, `symptom_recorded`, `diagnosis_recorded`, `light_updated`, `heating_season_changed`, `weather_synced` (`cold_draught` for indoor plants in rooms with an airing window), `room_changed` (window `opens_for_airing` changes) and `plant_restored`. The daily job `care.risks` calls it for every active plant. It returns the plant's open risks after evaluation.
8. **Ordering.** `standing_risks(plant_id)` returns the plant's open risks ordered by the declaration order of `StandingRiskKind` in `domain.md`, then `opened_at`. `open_risks()` returns every open risk of every active (not archived) plant, ordered by `plant_id`, then as above.
9. **Events.** Opening writes one `risk_opened {risk_id, plant_id, kind}` event; closing writes one `risk_closed {risk_id, plant_id, kind, reason}` event (`events.md`).
10. **Texts.** Starting wording (key `risk.<kind>`):

    | Kind | Explanation | Fix |
    |---|---|---|
    | `no_drainage` | Water cannot drain out of this pot, so the roots can sit in water. | Repot into a pot with a drainage hole, or water in small measured amounts. |
    | `pot_too_large` | The pot is much larger than the plant, so the soil stays wet for long (estimate). | Repot into a pot about 2–5 cm wider than the root ball at the next repot. |
    | `too_dark` | Even in the brightest months this spot gets less light than the plant needs to survive (estimate). | Move it to a brighter spot; see Light for where. |
    | `scorch_risk` | Strong direct sun here can burn the leaves (estimate). | Move it back from the window or shade it at midday; see Light. |
    | `radiator` | It stands next to a radiator during the heating season: hot, dry air. | Move it at least a metre away from the radiator until spring. |
    | `cold_draught` | Frost is forecast and a window that is opened for airing is close by (estimate). | Keep that window closed or move the plant away from it while it is freezing. |
    | `species_unknown` | The species is unknown, so care uses cautious general rules. | Send a clear photo or type its name to identify it. |
    | `chronically_wet` | The soil was still wet at the due day in two cycles in a row (estimate). | Check drainage and pot size; water only when the check says dry. |
    | `dries_too_fast` | The soil dried out early twice in recent cycles (estimate). | Check whether the pot is too small or the spot too hot; a larger pot may help. |
    | `new_to_home` | New plants can bring pests with them. | Keep it a little apart and check it for pests at one and two weeks. |
    | `outgrown_pot` | The plant is more than three times as tall as its pot is wide, so the roots have likely filled the pot (estimate). | Repot into a pot about 2–5 cm wider in spring, when it starts growing again. |

11. **Archive and purge.** `Inventory.archive` cancels the plant's open occurrences (fix occurrences and protocol occurrences included) in its own transaction and lists them in `plant_archived.cancelled_occurrence_ids` (`services.md`, `events.md`); care cancels none of them. On `plant_archived`: open risks close with `condition_gone`; active protocols end with state `cancelled`. Care creates no occurrence for an archived plant. On `plant_restored`: `evaluate_risks`. On `plant_purged`: rows go by cascade; care deletes its `package_state` keys naming the plant and removes the plant's lines from stored reports (totals unchanged).

### 2.3 Room patterns (owner decision 2026-12-13)

```python
RoomPatternCause = Literal["radiator", "cold_draught", "too_dark", "scorch_risk", "dry_heated_air", "unknown"]


class RoomPattern(BaseModel):
    model_config = ConfigDict(frozen=True)
    room_id: RoomId
    plant_ids: tuple[PlantId, ...]     # the plants with a sign, ascending
    since: date                         # household-local date of the earliest sign counted
    cause: RoomPatternCause
    text: str                           # display-ready
```

1. **Sign.** An active indoor plant has a sign when, in the last 14* days (household-local today and the 13 days before), a symptom was observed (`Health.symptoms(plant_id, since=..., include_closed=True)`, by `observed_at`) or its status changed to `stressed` or `critical` (`Health.status_history(plant_id, since=...)`).
2. **Pattern.** A room has a pattern when 2* or more active plants whose current placement is in that room have a sign. `room_patterns(room_id)` returns that room's pattern or `()`; `room_patterns()` returns every room's, ordered by `room_id`. Outdoor rooms never have one. It is computed when asked: nothing is stored, and it writes no event, no occurrence and no message. An unknown `room_id` raises `NotFound("room", id)`.
3. **Cause.** Among the open risks of the plants with a sign, the kind among `radiator`, `cold_draught`, `too_dark`, `scorch_risk` that the most of them have is the cause (ties in that order). With none of those: `dry_heated_air` when `Weather.heating_season().on` (`NotAvailable` counts as off), else `unknown`.
4. **Texts** (starting wording):

    | Cause | Text |
    |---|---|
    | `radiator` | Several plants here show problems at once. The likely cause is the radiator: move them at least a metre away until spring. |
    | `cold_draught` | Several plants here show problems at once. The likely cause is cold air from the window: keep it closed while it is freezing. |
    | `too_dark` | Several plants here show problems at once. The likely cause is too little light: see Light for brighter spots. |
    | `scorch_risk` | Several plants here show problems at once. The likely cause is strong sun: move them back from the window at midday. |
    | `dry_heated_air` | Several plants here show problems at once. The likely cause is dry heated air: group them and raise the humidity. |
    | `unknown` | Several plants here show problems at once. Look for a shared cause: heating, draughts, light or pests. |

## 3. Technique

```python
from plantnurse.domain.enums import WateringMethod   # domain.md §2


class TechniqueNote(BaseModel):
    model_config = ConfigDict(frozen=True)
    key: str           # "technique.note.<name>"
    text: str


class Technique(BaseModel):
    model_config = ConfigDict(frozen=True)
    plant_id: PlantId
    method: WateringMethod
    key: str                       # "technique.<method>"
    amount_min_ml: int | None      # None for bark, reservoir and water culture
    amount_max_ml: int | None      # equal to amount_min_ml for measured small amounts
    amount_is_estimate: bool       # true when the pot size is unknown
    empty_saucer: bool
    text: str                      # one line: "About 400–650 ml, soak and drain."
    notes: tuple[TechniqueNote, ...]
    amount_factor: float = 1.0     # the learned factor a of rule 2b, 2 decimals (owner decision 2026-12-13)
    amount_note: str | None = None # "Amount tuned up 15%: it dried out early before.", or None
```

Rules (`technique_for(plant_id)`; medium `unknown` is treated as soil):

1. **Pot volume.** A cylinder: V = π · d² · h / 4 (cm³ = ml), d = `pot_diameter_cm`, else the `PotSize` nominal diameter; h = `pot_height_cm`, else d (as deep as it is wide) (owner decision 2026-12-12). With pot size unknown and no diameter, d = 15 cm* (the medium nominal) and `amount_is_estimate = true`; the text then says "(estimate)" after the amount.
2. **Rounding.** Amounts round half up to the nearest 50 ml, never below 50 ml.
2a. **Watering sensitivity** (owner decision 2026-12-12). The shares of V in rules 3 and 4 and in the drainage-unknown note are multiplied by a factor f from the plant's watering sensitivity (the same one the check wording uses): moisture-loving 1.2*, average 1.0*, drought-tolerant 0.8*; no profile 1.0. The sensitivity changes how much, the care cycle and readings still decide when.
2b. **Learned amount** (owner decision 2026-12-13). The shares of rules 3 and 4 are also multiplied by a, and the drainage-unknown note by min(a, 1.0) because a pot without drainage is never tuned up (owner decision 2026-12-13, QA round), where a = 1.15*^n_fast × 0.85*^n_wet, clamped to 0.5*–1.5*, where n_fast and n_wet count the plant's `dries_too_fast` and `chronically_wet` risks (open or closed, except `dismissed`) opened after its latest non-voided `repot` care entry (all of them when there is none). a is capped at 1.0 while an `outgrown_pot` risk is open (fix the cause first) and for `measured_small` (no drainage). It applies only to methods with an amount. `amount_factor` = a rounded to 2 decimals. With p = round half up of |a − 1| × 100: p ≥ 1 and a > 1 gives `amount_note` "Amount tuned up {p}%: it dried out early before."; p ≥ 1 and a < 1 gives "Amount tuned down {p}%: the soil stayed wet too long."; otherwise `None`. The engine's clamp of an AI-proposed amount (0.5–1.5×) is measured against this tuned range. The estimator still learns the interval from readings; amount and interval are not capped together, because a reading still decides every watering.
3. **Soil, drainage `yes` or `unknown`:** method `soak_and_drain`; or `bottom` when the plant's profile has `crown_rot_prone`. Amount 15–25% of V × f. Text `"About {min}–{max} ml, soak and drain."` or `"About {min}–{max} ml, water from below: stand the pot in water for 15 minutes, then drain."` With drainage `unknown` add note `technique.note.drainage_unknown`: "If the pot has no drainage hole, give only about {round(0.10 · f · V)} ml."
4. **Soil, drainage `no`:** method `measured_small`; amount ≈ 10% of V × f (`amount_min_ml = amount_max_ml`). Text `"About {n} ml, poured slowly in small amounts."`; note `technique.note.no_drainage`: "This pot has no drainage hole: see its standing risk."
5. **Saucer.** When `plants.saucer` is true and the method is `soak_and_drain`, `bottom` or `bark_soak`: `empty_saucer = true` and note `technique.note.saucer`: "Empty the saucer after 15 minutes."
6. **Bark:** method `bark_soak`, no amount. Text "Soak for 10–15 minutes, then drain, when the roots look light and silvery."
7. **Clay pebbles with a reservoir:** method `reservoir_refill`, no amount. Text "Refill the reservoir to a third with dilute nutrients; flush it monthly."
8. **Water culture:** method `water_change`, no amount. Text "Change or top up the water."
9. **Water quality.** When the plant's profile has `water_quality_sensitive`, note `technique.note.water_quality`: "Use rainwater or filtered water at room temperature."
10. **Fungus gnats.** While the plant has an active fungus-gnat protocol, note `technique.note.fungus_gnats`: "Fungus gnats: let the top 2–3 cm dry before watering."
11. Note order: drainage_unknown, no_drainage, saucer, water_quality, fungus_gnats.
12. The engine clamps a model-proposed amount to 0.5–1.5 × `[amount_min_ml, amount_max_ml]` (T30) and shows `text` and `notes` beside a watering; when it holds watering, it shows neither.

Worked amounts (drainage yes, starting values): small (10 cm) 100–200 ml; medium (15 cm) 400–650 ml; large (22 cm) 1,250–2,100 ml; extra large (30 cm) 3,200–5,300 ml; no drainage, medium pot: about 250 ml. Medium pot, moisture-loving: 500–800 ml; drought-tolerant: 300–550 ml. A pot 18 cm wide and 16 cm tall (V ≈ 4,070 ml), average: 600–1,000 ml.

## 4. Check wording

```python
from plantnurse.domain.enums import CheckKind, ReadingLevel, ReadingMeaning


class CheckAnswer(BaseModel):
    model_config = ConfigDict(frozen=True)
    level: ReadingLevel
    meaning: ReadingMeaning
    label: str                   # the button on a check: "Still moist"
    not_yet_label: str | None    # the button on a watering sheet; None for a ready answer


class CheckWording(BaseModel):
    model_config = ConfigDict(frozen=True)
    check_kind: CheckKind        # passed to Care.record_reading
    key: str                     # "check.<check_kind>"
    short: str                   # the check in short (Soil walk rows)
    question: str
    answers: tuple[CheckAnswer, CheckAnswer, CheckAnswer]   # always three, in the order below
    method_hint: str
    note: str | None = None      # the fungus-gnat note (check_wording only)
```

**Selection.** Water culture → `None` (not checked; its task is a water change or top-up). Otherwise medium `unknown` is treated as soil; soil uses the watering sensitivity (`None`, i.e. unknown class, is treated as `average`); bark and clay pebbles ignore sensitivity. `check_wording(plant_id)` takes medium, sensitivity (`watering_sensitivity` of the plant's profile, §2.1) and pot diameter from the plant; `check_wording_for` is pure and synchronous.

**The table (normative strings).** Labels are `label` / `not_yet_label`.

| Medium and class | `check_kind` | `short` | `question` | Answers: level (meaning) label / not_yet_label |
|---|---|---|---|---|
| Soil, moisture-loving | `top_2cm` | Top 2 cm | How does the top 2 cm of soil feel? | `dry` (ready) "Dry" / None · `still_moist` (not_ready) "Still moist" / "Not yet: still moist" · `wet` (veto) "Wet" / "Not yet: wet" |
| Soil, average | `finger_depth` | A finger deep | How does the soil feel a finger deep (the top third of the pot)? | `dry` (ready) "Dry" / None · `moist` (not_ready) "Moist" / "Not yet: moist" · `wet` (veto) "Wet" / "Not yet: wet" |
| Soil, drought-tolerant | `whole_pot` | Whole pot | Is the soil dry all the way to the bottom of the pot? | `dry_through` (ready) "Dry through" / None · `moist_below` (not_ready) "Moist below" / "Not yet: moist below" · `wet` (veto) "Wet" / "Not yet: wet" |
| Bark | `bark_weight` | Pot weight and roots | How heavy is the pot, and what colour are the roots? | `light_silvery` (ready) "Light and silvery" / None · `heavy_or_green` (not_ready) "Still heavy or green" / "Not yet: still heavy or green" · `wet` (veto) "Wet" / "Not yet: wet" |
| Clay pebbles with a reservoir | `reservoir` | Reservoir | How full is the reservoir? | `empty` (ready) "Empty" / None · `low` (ready) "Low" / None · `fine` (veto) "Fine" / "Not yet: reservoir fine" |

Levels and meanings must equal `care-rules.md` §1; if they ever differ, `care-rules.md` wins and this table is corrected.

**Method hint** (pot depth = pot diameter; thresholds are starting values):

| Check kind | Condition | `method_hint` |
|---|---|---|
| `top_2cm`, `finger_depth` | diameter < 12 cm | Use a finger. |
| `top_2cm`, `finger_depth` | 12 cm ≤ diameter ≤ 25 cm | Use a wooden skewer. |
| `top_2cm`, `finger_depth` | diameter > 25 cm | Use a wooden skewer, or lift the pot. |
| `top_2cm`, `finger_depth` | diameter unknown | Use a finger, or a wooden skewer in a deep pot. |
| `whole_pot` | always | Push a wooden skewer to the bottom, or lift the pot. |
| `bark_weight` | always | Lift the pot and look at the roots through the clear pot. |
| `reservoir` | always | Look at the water level indicator. |

**Note.** `check_wording(plant_id)` sets `note` to "Fungus gnats: let the top 2–3 cm dry before watering." while the plant has an active fungus-gnat protocol; otherwise `None`. `check_wording_for` always returns `note = None`.

## 5. Light advice: best spot

```python
from plantnurse.domain.enums import BestSpotOutcome, LightBand, UnavailableReason
from plantnurse.domain.ids import RoomId, WindowId


class SpotPlace(BaseModel):
    model_config = ConfigDict(frozen=True)
    room_id: RoomId
    x_m: float
    y_m: float
    height_m: float                  # canopy height of the candidate
    window_id: WindowId | None       # the window the words refer to
    words: str                       # "Living room: on the sill of the south window"
    band: LightBand | None           # None in compare-only results (dark months)
    growing_season_dli: float        # mol/m²/day, level plane; an estimate
    scorch: bool


class SteppedMove(BaseModel):
    model_config = ConfigDict(frozen=True)
    first: SpotPlace                 # the halfway spot
    days: int                        # 7 (starting value)
    text: str                        # "First 7 days here, then the final spot."


class SpotOption(BaseModel):
    model_config = ConfigDict(frozen=True)
    place: SpotPlace
    step: SteppedMove | None


class BestSpotAdvice(BaseModel):
    model_config = ConfigDict(frozen=True)
    plant_id: PlantId
    outcome: BestSpotOutcome
    key: str                          # "spot.<outcome>"
    text: str                         # the headline in words
    current_band: LightBand | None    # the plant's verdict; None when not available
    current_dli: float | None         # its growing-season light (estimate)
    spots: tuple[SpotOption, ...]     # 0–3, best first
    scorch_warning: str | None        # spring-scorch look-ahead, any outcome
    unavailable_reason: UnavailableReason | None = None
    is_estimate: bool = True
```

Outcomes (`BestSpotOutcome`, `domain.md` §2):

| Outcome | When | `spots` | Starting headline |
|---|---|---|---|
| `not_available` | the plant is outdoor (`outdoor`); Light raised `NotAvailable` (its reason); or no indoor room has a heatmap result yet (`computing`). `unavailable_reason` set | () | `outdoor`: Spot comparison is for indoor plants. Otherwise: Light advice is not available yet. |
| `fine` | verdict `good` or `very_bright` and no scorch flag; or scorch flagged and no candidate passes the filter (headline: "No spot in your home is shadier and still has enough light. Pull it back from the window around midday.", QA round 8) | () | This spot suits it. |
| `hold_in_place` | inside the first 14 days of a recovery episode, and the open diagnosis's issue key is not `low_light` or `scorch` | () | Keep it where it is for now: moving adds stress early in recovery. |
| `move` | scorch flagged (any month), or verdict `too_dark` or `low` outside a dark month, and candidates pass the filter | 1–3 | Better spots for this plant: |
| `compare_only` | dark month, verdict `too_dark` or `low`, and a brighter candidate exists | 1–3 | Brighter spots you have: |
| `brightest_already` | dark month, verdict `too_dark` or `low`, and no candidate is brighter than the current spot | () | This is the brightest spot you have. |
| `no_adequate_spot` | not a dark month, verdict `too_dark` or `low`, and no indoor candidate reaches the survival minimum | () | No spot in your home is bright enough for this plant. |

Rules:

1. **Candidates.** The `ranked` spots of `Light.compare_spots(plant_id, light_class, sun_tolerance=sun_tolerance)` (`light-weather.md`): the heatmap candidates (window sills, wall band, plant positions, three heights) of every indoor room with a heatmap result; Light requests heatmaps for the rooms in `rooms_without_heatmap`. The current spot's growing-season light is `current_dli`; the verdict and scorch flag are `Light.light_verdict`'s `band` and `scorch_risk`; thresholds are `SpotComparison.thresholds`. Outdoor rooms are never searched. An outdoor plant gets `not_available` with `unavailable_reason = outdoor` (`UnavailableReason`, `domain.md` §2) and Light is not called; its `text` is "Spot comparison is for indoor plants.", which every surface shows. A candidate within 0.5 m* of the plant's current position in the same room is the current spot, not a candidate.
2. **Filter.** Keep candidates whose growing-season light reaches the good-growth minimum; if none does, those reaching the survival minimum and brighter than the current spot. For a plant with the scorch flag, drop candidates whose `scorch_risk` is true.
3. **Rank.** Band `good` before `very_bright`, then growing-season light descending, then `room_id`, `x_m`, `y_m`. Candidates with identical `words` collapse to the best one. Return at most 3.
4. **Dark months** (`Weather.dark_months()`; when it raises `NotAvailable`, `fallback_dark_months(latitude)` of `plantnurse.domain.light_weather`). For `too_dark` and `low` plants the advisor never says a spot is inadequate: the outcome is `compare_only` (candidates brighter than the current spot, ranked by growing-season light, `band = None`) or `brightest_already`, never `move` or `no_adequate_spot`. The verdict itself is never judged on the current month (§2.1).
5. **Stepped move.** If an option's growing-season light is more than 2×* the current spot's, `step` names the candidate closest to the midpoint of the two values among candidates strictly between them, for 7* days, then the final spot. With no candidate between them, `step` is `None`.
6. **No invention.** `no_adequate_spot` returns no spots. No spot is described that is not a heatmap candidate.
7. **Words.** `"{Room name}: {position}"`. Position, relative to the nearest window of the candidate's room: a sill candidate → "on the sill of the {dir} window"; distance from the window's wall < 0.75 m → "right by the {dir} window"; < 1.25 m → "about a metre back from the {dir} window"; otherwise "about {d} metres back from the {dir} window" with d rounded to 0.5. Add ", to its left" or ", to its right" (seen from inside, facing the window) when the candidate lies more than 0.3 m beyond the window's edge along the wall. Non-sill candidates add " at floor level" (0.3 m), " at table height" (0.8 m) or " at shelf height" (1.2 m). {dir} is the window wall's outward azimuth (room rotation + wall offset) as the nearest of: north, north-east, east, south-east, south, south-west, west, north-west. Two or more windows of one room with the same {dir} are numbered left to right seen from inside: "south window 1". A room with no windows: "{Room name}: about {d} metres from wall {letter}".
8. **Spring-scorch warning.** When one of the next 3* months of `Light.outlook(plant_id, light_class, sun_tolerance)` has `spring_rise_scorch`: `scorch_warning` = "From {Month} this spot gets strong direct sun; move it back from the window before then." Otherwise `None`.
9. **Seasonal look-ahead** (the daily job, not this method): each month of `Light.outlook` for the plant's current spot whose `month_band` differs from the previous month's, or whose `spring_rise_scorch` is true, is a change. For each change, one occurrence: kind `seasonal_advice`, origin `seasonal_advice`, due 21 days before the first day of that month (created on the first daily run on or after that day and before the month starts), payload `{"month": "YYYY-MM", "band": band, "spring_scorch": bool, "text": ...}`, idempotency key `care:seasonal:<plant_id>:<year>:<season>`, where season is the meteorological season of the change month (DJF counted to the year of its January, MAM, JJA, SON). So at most one per season per plant; a flat profile creates none; a daily run over a simulated year creates no duplicates.

## 6. Recovery

```python
from plantnurse.domain.enums import (
    DiagnosisAction, ObservationKind, PlanKind, PlantStatus, PositiveSign, RescueState,
)
from plantnurse.domain.ids import HealthLogId, ProtocolId


class RecoveryEpisode(BaseModel):
    model_config = ConfigDict(frozen=True)
    episode_id: ProtocolId                 # the care_protocols row (kind recovery); ai-routes.md episode_id
    plant_id: PlantId
    started_at: datetime
    started_on: date
    hold_in_place_until: date              # started_on + 14 days
    rescue: RescueState
    rescue_plan_log_id: HealthLogId | None
    stall_clock_from: datetime
    stall_due_on: date
    second_opinion_requested_at: datetime | None


class UpgradeSuggestion(BaseModel):
    model_config = ConfigDict(frozen=True)
    plant_id: PlantId
    from_status: PlantStatus
    to_status: PlantStatus                 # exactly one level better
    positive_sign: PositiveSign
    positive_sign_at: datetime
    suggested_at: datetime
    key: str                               # "upgrade.<to_status>"
    text: str                              # "New growth on Tue 1 Dec and no new symptoms for 14 days: mark it stressed?"


class PlanStepView(BaseModel):
    model_config = ConfigDict(frozen=True)
    day_offset: int
    due_on: date
    action: DiagnosisAction
    wording: str                           # the plan's wording, or the replacement when held
    observation: ObservationKind | None
    held: bool
    held_reason: str | None
    occurrence_id: OccurrenceId | None


class PlanView(BaseModel):
    model_config = ConfigDict(frozen=True)
    plant_id: PlantId
    plan_kind: PlanKind
    health_log_id: HealthLogId | None      # None for a plan derived from diagnosis actions
    diagnosis_id: DiagnosisId | None
    starts_on: date
    steps: tuple[PlanStepView, ...]
    standing_instructions: str | None
```

Definitions: **episode** = from the status leaving `healthy` until it returns to `healthy`, one `care_protocols` row of kind `recovery`. **Positive sign** = a non-voided growth entry (`Health.growth`), or a recorded photo comparison with outcome `better` (`Health.photo_comparisons`; inconclusive comparisons are never recorded and count for nothing). **Dark month**: §5 rule 4.

Rules:

1. **Episodes.** On `status_changed` from `healthy` to `stressed` or `critical`: create the recovery protocol (state `active`, event `care_protocol_started`). On a change to `healthy`: set it `completed` (event `care_protocol_ended`) and cancel the plant's open `photo_request` occurrences of this episode. `recovery_episode(plant_id)` returns the active episode or `None`.
2. **Rescue plan.** When a status change moves a plant into `critical` and the episode's `rescue` is `not_requested`, set it `requested`; the job `care.ai_requests` then calls `PlantIntelligence.rescue_plan(plant_id, episode_id, SYSTEM)`. At most one request per episode: stressed → critical again inside the same episode requests nothing; a new episode after healthy requests again. A plan result sets `received`; an unavailable result or `AIUnavailable` sets `unavailable`, and the daily job retries while the plant stays critical, at most 3* attempts per episode in total. While `requested`, the bot shows "Being prepared; you will see it here."
3. **Stages to occurrences.** On `plan_recorded` (plan kind `rescue`, or `second_opinion` with a `revised_plan`; the plan is read with `Health.latest_plan`), and on `diagnosis_recorded` for a plant that is stressed or whose diagnosis suggests `stressed`, the plan's stages become occurrences, dated from the plan's record date (`starts_on`). A diagnosis without a staged plan is turned into one: each action other than `observe` at day 0, plus two checkpoints at day 7 and day 14 asking for the diagnosis's follow-up observation (else `new_growth`). Mapping per stage:
   - `water`, `withhold_water`, `feed`, `feed_half_strength`: no occurrence (waterings come from decisions; feeding follows the feed guard). Shown through `Engine.guarded_advice` in `current_plan`: a water or feed step the advice does not allow is `held`, wording "Check the soil first" (water) or "No feeding for now" (feed). A `feed` step while the advice allows feeding only at half strength is not held; its wording is "Feed at half strength" (QA round 8).
   - `isolate` → nothing when a pest protocol is active (the protocol has its own isolate item) (QA round 5, 2026-12-16), else kind `isolate`; `treat_pests` → nothing when a pest protocol is active (the protocol owns rounds), else kind `pest_treatment`; every other action, and any stage with an observation → kind `rescue_checkpoint`. All with origin `rescue_checkpoint`, observation set when the stage has one, payload `{"action": action, "wording": wording}`, `source_ref` `plan:<health_log_id>` or `diagnosis:<id>`, idempotency key `care:plan:<health_log_id>:<index>` or `care:diag:<diagnosis_id>:<index>`, window from `window_for`.
   - `repot` is kept only when the cause allows it: the diagnosis issue key is `pests` or `root_bound`; or it is `overwatering_or_root_rot` with an open `soft_stem` symptom (rot) or a current reading of level `wet` (waterlogged soil); or the plant has an open `no_drainage`, `pot_too_large`, `chronically_wet` or `outgrown_pot` (owner decision 2026-12-13) risk. Otherwise it is `held` with reason "Repotting adds stress to a struggling plant." and no occurrence.
   - `move` before `hold_in_place_until` is `held` with reason "Keep it in one place for the first two weeks." unless the issue key is `low_light` or `scorch`.
   - A replacement plan supersedes (`Tasks.supersede`) the open occurrences created from the previous plan of the same plant.
4. **current_plan(plant_id)** returns the latest rescue or second-opinion plan with stages, else the latest staged plan, else the plan derived from the latest diagnosis of the active episode, with every step's `held` state computed now; `None` when there is none.
5. **Episode photo.** While a plant is stressed or critical: one occurrence kind `photo_request`, origin `photo_request`, every 7 days while critical and every 14 days while stressed (owner decision 2026-12-13): the first is due on episode day 7 (critical) or 14 (stressed), each next one that many days, by the status on the day it is created, after the previous request's due day (created by the daily job on its due day), payload `{"view_type": <view type of the plant's latest photo, else "whole_plant">, "reference_attachment_id": <id or null>, "text": "Progress photo, same angle as last time."}`, idempotency key `care:photo:<episode_id>:<n>`. None once healthy.
5a. **Risk photo** (owner decision 2026-12-13). A healthy plant with an open risk whose effect shows on the leaves (`too_dark`, `scorch_risk`, `radiator`, `cold_draught`, `chronically_wet`, `dries_too_fast`) gets one `photo_request` every 30 days, the first due 30 days after the earliest such risk that is still open opened, created by the daily job on its due day; payload as rule 5 with the text "Monthly photo, same angle as last time, to see how it copes."; idempotency key `care:photo:risk:<plant_id>:<due date>`. None while the plant is stressed or critical (rule 5 applies), none for other risk kinds (`no_drainage`, `pot_too_large`, `species_unknown`, `new_to_home`, `outgrown_pot`), and an open one is cancelled when no such risk remains open. The bot compares the photo like any photo request (`ai-routes.md` PhotoComparison).
5b. **One photo request per plant** (owner decision 2026-12-13, QA round). A plant has at most one open `photo_request`: creating a new one (rule 5 or 5a) supersedes the plant's open ones (`Tasks.supersede`), and no risk photo is created while the plant has a recovery episode. A request created after its nominal due day is due on the day it is created; its idempotency key keeps the nominal date.
6. **Upgrade suggestion.** The daily job suggests an upgrade of exactly one level (critical → stressed, stressed → healthy, never two) when all hold: a positive sign after the latest symptom observation of the episode (or after the episode start when there is none); no symptom observed in the last `DEFAULTS.upgrade_clean_period` (14 days); the last status change is at least that long ago. One suggestion per current status (kept in the recovery protocol data, event `upgrade_suggested`); it disappears on any status change, and `upgrade_suggestion` returns None (withdrawn) once a symptom is observed or recorded (either time) or a check-in is answered `worse` after its `suggested_at`, checked when it is read; a later daily run may suggest again when the conditions hold anew. The admin confirms it through `Health.set_status`; nothing else acts on it. The engine keeps check-first for one more cycle after an upgrade; care does nothing for that. For this rule a `follow_up` or `rescue_checkpoint` answered `worse` (`care-rules.md` §8) counts as a symptom observation: a positive sign must follow it and it restarts the clean period. Answers `better` and `symptom_gone` are not positive signs here; `new_growth` is, through the growth entry it writes (owner decision, core-002).
7. **Stall.** The stall clock starts at the episode start and restarts at each positive sign and at each `follow_up` or `rescue_checkpoint` answered `better`, `new_growth` or `symptom_gone` (`care-rules.md` §8; owner decision, core-002). When `DEFAULTS.stall_after` (28 days) have passed since the clock start and the last of those days is not in a dark month, or `DEFAULTS.stall_after_dark` (56 days) have passed when it is, the job `care.ai_requests` calls `PlantIntelligence.second_opinion(plant_id, SecondOpinionReason.stalled_recovery, SYSTEM)`. At most one stall second opinion per episode (`care-rules.md` §11.5); `second_opinion_requested_at` records it. A call that gives no opinion (refused or unavailable) leaves it unset and is tried again on a later run, at most 3* attempts per episode (QA round 8).

## 7. Pests

```python
from plantnurse.domain.enums import PestPhase, PestType


class PestProtocolView(BaseModel):
    model_config = ConfigDict(frozen=True)
    protocol_id: ProtocolId
    plant_id: PlantId
    pest_type: PestType
    started_at: datetime
    phase: PestPhase                 # rounds, traps or inspections
    rounds_total: int                # 0 for fungus gnats
    rounds_done: int
    next_due_on: date | None
    clean_inspections: int           # 0, 1 or 2
    key: str                         # "pest.<pest_type>"
    text: str                        # "Spider mites: treatment round 2 of 3 due Thu 3 Dec. Keep it apart from other plants."
```

Series (starting values from PLAN section 18; `other` is a T34 starting value):

| Pest type | Rounds | Days apart (lower–upper) |
|---|---|---|
| `spider_mites` | 3 | 5–7 |
| `mealybug`, `scale` | 4 | 7–10 |
| `thrips` | 4 | 5–7 |
| `aphids` | 3 | 5–7 |
| `fungus_gnats` | none: let the top 2–3 cm dry before watering; one `set_traps` occurrence | — |
| `other` | 3 | 7–10 |

Rules (all occurrences: origin `pest_protocol`, `source_ref` `protocol:<id>`, actor `SYSTEM`, window from `window_for`):

1. **Start.** `diagnosis_recorded` with a `pest_type` starts a `care_protocols` row (kind `pest`, event `care_protocol_started`) for that plant, unless an active pest protocol exists for it (then nothing changes, whatever the pest type). It creates, due today: kind `isolate`; round 1 (kind `pest_treatment`), or for fungus gnats kind `set_traps`; and one `pest_inspection` for each neighbour (rule 3).
2. **Rounds.** Round k+1 is created when round k is completed, due on the local date of round k's care entry `happened_at` + the lower bound. With the window "the due day or one day late" it lands inside the interval.
3. **Neighbours.** A plant is a neighbour when it is not archived, is not the infested plant, and: (a) its current placement is in the same room within 1 m (horizontal distance between positions); or (b) both current placements have `height_preset = shelf`, same room, within 2 m; or (c) one of its placements and one of the infested plant's placements were in the same room within 1 m during an overlapping period inside the last 14 days, wherever it stands now. For (c), care reads the infested plant's placements with `Inventory.placements(plant_id)` and, for each room it stood in during those 14 days, the other plants' placements there with `Inventory.room_placements(room_id)`; a placement is in effect from its `effective_from` until the next placement of the same plant (`Inventory.placements`). A plant in the same room whose position, or the infested plant's, is unknown counts as a neighbour. Each neighbour gets one `pest_inspection` due today, payload `{"source_plant_id": id}`.
4. **Neighbour found something.** A neighbour inspection completed with response `found_something` starts that plant's own protocol with the same pest type (rule 1, its own neighbours included) and raises one urgent alert for that plant: `UrgentAlerts.raise_alert("pests_nearby:<plant_id>:<source_plant_id>", UrgentAlertKind.pests_nearby, (plant_id, source_plant_id), PestsNearbyPayload(pest_type, source_plant_id, occurrence_id))` (`nudges.md`; the subject plant first; `occurrence_id` is the inspection that found something). The key makes a repeat raise nothing new.
5. **End.** After the last round (or the traps) is completed, two clean inspections (kind `pest_inspection`) are due at +7 and +21 days from that completion's local date. Both answered `nothing_found` → state `completed` (event `care_protocol_ended`).
6. **Restart.** A finding (`found_something`) at any of the plant's own inspections restarts the series from today: open occurrences of the protocol are superseded and round 1 (or traps) is due today; the protocol row stays the same and its series number rises.
7. **Pest watch.** A plant with `new_to_home_on` set (plant created or plant facts changed) gets a `care_protocols` row of kind `pest_watch` and two occurrences of kind `pest_check`, origin `pest_protocol`, due `new_to_home_on` + 7 and + 14 days. A `found_something` answer starts a pest protocol of type `other` unless a diagnosis gives one first. Two `nothing_found` answers complete the watch.
8. **Idempotency keys:** `care:pest:<protocol_id>:<series>:isolate`, `…:round:<n>`, `…:traps`, `…:neighbour:<plant_id>`, `…:clean:<n>`; `care:pest_watch:<protocol_id>:<n>`.
9. `active_pest_protocol(plant_id)` returns the active kind-`pest` protocol or `None` (a pest watch is not returned). The engine shows its `text` as the alert beside a check request.

## 8. Monthly report

```python
from plantnurse.domain.enums import ReportTrend


class ReportPlant(BaseModel):
    model_config = ConfigDict(frozen=True)
    plant_id: PlantId
    name: str                        # nickname when the report was built
    trend: ReportTrend               # recovering, stable, declining
    status_start: PlantStatus
    status_end: PlantStatus
    declining_two_months: bool


class ReportStatusChange(BaseModel):
    model_config = ConfigDict(frozen=True)
    plant_id: PlantId
    old_status: PlantStatus
    new_status: PlantStatus
    happened_at: datetime


class ReportRisk(BaseModel):
    model_config = ConfigDict(frozen=True)
    risk_id: RiskId
    plant_id: PlantId
    kind: StandingRiskKind
    at: datetime                     # opened_at or closed_at
    close_reason: RiskCloseReason | None = None


class MonthlyReport(BaseModel):
    model_config = ConfigDict(frozen=True)
    month: str                       # "YYYY-MM"
    built_at: datetime
    plants: tuple[ReportPlant, ...]  # ordered by plant_id
    status_changes: tuple[ReportStatusChange, ...]
    risks_opened: tuple[ReportRisk, ...]
    risks_closed: tuple[ReportRisk, ...]
    done_on_time: int
    done_late: int
    skipped: int
    headline: str                    # "November: 3 recovering, 8 stable, 1 declining."


class ReportNotice(BaseModel):
    model_config = ConfigDict(frozen=True)
    month: str
    line: str                        # "Your monthly plant report is ready — open it from Home."
```

Rules (M = a household-local calendar month; "in M" = local date within M):

1. **Plants.** Every plant not archived at the end of M that existed at any time in M. `status_start` = status at the start of M (or at creation), `status_end` = at the end of M.
2. **Trend.** `recovering` if the status improved over M; else `declining` if it worsened; else `recovering` if a positive sign happened in M and no symptom was observed in M; else `declining` if a symptom was observed in M and no positive sign happened in M; else `stable`. `declining_two_months` = declining in M and in the stored report for M − 1 (false when there is none).
3. **Status changes, risks.** Every status change, risk opened and risk closed whose instant falls in M.
4. **Items.** Over occurrences of every kind (`Tasks.resolved_between` and `Tasks.with_latest_between` over M's first and last day): `done_on_time` = state `done`, resolved in M, resolved local date ≤ `original_latest_on`; `done_late` = state `done`, resolved in M, resolved local date > `original_latest_on`; `skipped` = `original_latest_on` in M and, at the end of M, not `done` and not cancelled or superseded by the system (cancelled by a member, `Occurrence.cancelled_by`, counts as skipped).
5. **Building.** The job `care.monthly_report` calls `build_report(previous month)` on the 1st at 06:30. `build_report(month)` builds and stores the report once; a second call for the same month returns the stored report and writes nothing. A month that has not ended in the household zone raises `Refused("month_not_over")`. Building writes one `health_report_built {month}` event. It never sends a message, plans a nudge or makes a care day.
6. **latest_report()** returns the stored report with the latest month, or `None`.
7. **Announcement.** `report_ready()` returns a `ReportNotice` for the latest report while it is not announced, else `None`. Nudge planning (T37) copies `month` and `line` into the next care message's content (`report_month`, `report_line`; `nudges.md` §3), and the release job calls `mark_announced(month)` when it releases that message; after that `report_ready()` returns `None` for that month. `mark_announced` is idempotent; a month with no stored report raises `NotFound("report", month)`.
8. **Badge.** `report_unseen(member_id)` is true while a latest report exists and that member has not called `mark_seen` since it was built; `mark_seen(member_id)` marks the latest report seen for that member (no-op without a report; idempotent). Both raise `NotFound("member", id)` for an unknown member. Seen is per member; announcement is per household.

## 9. Jobs, subscribers and events

Jobs (registered by `care.register(container)` on the container's job registry, `app.md`):

| Name | Schedule | After | Does |
|---|---|---|---|
| `care.risks` | `Daily(at=SettingRef("evaluation_time"))` | `light.yesterday` | `evaluate_risks` for every active plant; `engine.evaluate` runs after it (`engine.md` §5) |
| `care.daily` | `Daily(at=SettingRef("evaluation_time"))` | `care.risks` | episode and risk photo requests (§6 rules 5, 5a); upgrade suggestions; stall checks (queues second opinions); rescue retries; seasonal look-ahead; pest-watch start for plants missing one; prunes `weather_alert:*` keys older than 14 days* |
| `care.ai_requests` | `EveryTick` | — | makes queued rescue-plan and second-opinion calls, one plant at a time, so no subscriber waits on the AI |
| `care.monthly_report` | `Monthly(day=1, at=time(6, 30))` | — | `build_report` for the previous month |

Subscribers (`events.md`): `status_changed` (episodes, rescue); `diagnosis_recorded` (risks noticed, staged plan, pest start); `plan_recorded` (stages); `occurrence_resolved` (pest rounds, inspections, pest watch, risk-fix state; risks when its `record_ref` is a reading); `reading_recorded`, `voided` (each of its `plant_ids`), `care_logged` (risks); `voided` also (pest protocols take back an answer whose occurrence it reopened: its `handled`, `clean_done`, round and generated successors, and a `found_something` with no answer since; QA 2026-12-06); `symptom_recorded`, `growth_recorded`, `photo_compared` (risks, stall clock); `plant_created`, `plant_facts_changed`, `species_set`, `species_profile_changed`, `placement_changed`, `room_changed` (risks, pest watch); `light_updated`, `heating_season_changed` (risks); `weather_synced` (outdoor alerts, `cold_draught`); `plant_archived`, `plant_restored`, `plant_purged` (§2.2 rule 11). Every subscriber tolerates a repeat: occurrences use idempotency keys, protocol rows are checked before insert, events are written only on a change.

**Outdoor weather alerts (the `weather_alert` duty).** On `weather_synced`, for every active outdoor plant: call `Weather.outdoor_alerts(plant_id, profile.min_temperature_c)` (the plant's profile, §2.1), and for each `OutdoorAlert`: write one `weather_alert {plant_id, kind, urgent, key}` event the first time that `key` is seen (marker `weather_alert:<key>` in `package_state`); if `urgent`, call `UrgentAlerts.raise_alert(alert.key, alert.kind, (plant_id,), payload)` (`nudges.md`; idempotent per key) with payload `FrostPayload(forecast_min_c=value, species_min_c=<the profile's minimum, None for the generic profile>, first_cold_hour=first_hour_end)`, `HeatPayload(max_temp_c=value, first_hour=first_hour_end)` or `GustPayload(max_gust_ms=value, first_hour=first_hour_end)`. One continuing episode keeps one key: the weather key carries the household date of the first qualifying hour in the window, which moves past midnight while one cold night goes on. So when an alert's first qualifying hour has already begun (`first_hour_end` − 1 h ≤ now) and the plant has an episode record for that kind written at most 36 h ago (`weather_episode:<plant_id>:<kind>`, §11), care uses the recorded key in place of `alert.key` for the marker, the event and `raise_alert`; otherwise it uses `alert.key`. Two episodes that share a key are told apart (QA round 7): when care is about to use `alert.key` and the plant has no episode record for the kind (so a new episode begins) while a `weather_alert:<alert.key>` marker already exists from an earlier, ended episode, care uses `<alert.key>.2`, or `.3` and so on, the first one with no marker (a dot, since `#` is not allowed in an urgent-alert key, `nudges.md`). A record whose key is `alert.key` with such a suffix also counts as the record for `alert.key` while it lives, so one episode keeps one key. This way a second frost night whose first cold hour falls on the same household date sends its own warning. Each sync writes the key used and the time to the record, and a sync that finds no alert of a kind for the plant deletes that kind's record. The engine re-evaluates the plant on `weather_alert`. The thresholds belong to the weather package (`light-weather.md`, Weather rule 10): frost when a forecast hour within 36 h is at or below the minimum + `DEFAULTS.frost_margin_c` (2 °C), urgent when the first such hour is within `DEFAULTS.frost_urgent_within` (12 h).

Events care writes (`events.md`; one per change, in the same transaction as the change): `risk_opened {risk_id, plant_id, kind}`; `risk_closed {risk_id, plant_id, kind, reason}`; `care_protocol_started {protocol_id, plant_id, kind, pest_type}` (`pest_type` null except for kind `pest`); `care_protocol_ended {protocol_id, plant_id, kind, state}`; `upgrade_suggested {plant_id, from_status, to_status}`; `health_report_built {month}`; `weather_alert {plant_id, kind, urgent, key}`.

## 10. Constants (`care/constants.py`)

Shared numbers come from `DEFAULTS` (`config.md`): `upgrade_clean_period` (14 days), `stall_after` (28 days), `stall_after_dark` (56 days), `frost_margin_c` and `frost_urgent_within` (applied by Weather). Light classes and verdict thresholds are Light's (`Light.thresholds`); dark months are `Weather.dark_months()` (typical outdoor daily light under 40% of the yearly maximum), else `fallback_dark_months(latitude)` (`light-weather.md`). Owner defaults held in `care/constants.py` (PLAN section 18): pest neighbour radius 1 m; clean inspections +7 and +21 days; new to home 14 days; pest series of §7 and the shelf rule (both within 2 m, both on a shelf preset, same room) are marked `*` in PLAN and carry `# starting value`.

Starting values chosen here (T34 marks them `# starting value` and reports them): pot too large ratio 2.0 and margin 10 cm; cold draught radius 1.0 m, temperature 0 °C, horizon 36 h; dries-too-fast early fraction 0.6; stepped move ratio 2.0 and step 7 days; best-spot current-spot radius 0.5 m; spring-scorch warning horizon 3 months; seasonal advisory lead 21 days; staged checkpoints day 7 and 14; episode hold 14 days; weekly photo every 7 days; rescue attempts 3 per episode; amount 15–25% of pot volume, no drainage 10%, rounding 50 ml, unknown pot 15 cm; watering-sensitivity factors 1.2, 1.0 and 0.8; saucer 15 minutes; bark soak 10–15 minutes; method-hint depths 12 and 25 cm; `other` pest series 3 rounds 7–10 days; weather-alert marker retention 14 days; learned amount 1.15 per `dries_too_fast` and 0.85 per `chronically_wet`, clamped 0.5–1.5; room pattern window 14 days and 2 plants. Owner choices of 2026-12-13 (not starting values): outgrown pot ratio 3; photo every 7 days while critical, 14 while stressed, 30 for a risk photo.

## 11. `package_state` keys (package `care`)

| Key | Value |
|---|---|
| `report:<YYYY-MM>` | the `MonthlyReport` (`model_dump(mode="json")`) |
| `report_announced:<YYYY-MM>` | `{"at": <utc>}` |
| `report_seen:<YYYY-MM>:<member_id>` | `{"at": <utc>}` |
| `dismissed:<plant_id>:<kind>` | `{"risk_id": <id>}`: the dismissal hold of §2.2 rule 6 |
| `weather_alert:<key>` | `{"at": <utc>}`: the `weather_alert` event for this key was written |
| `weather_episode:<plant_id>:<kind>` | `{"key": <alert key, perhaps with a `.<n>` suffix (§9)>, "at": <utc>}`: the key the plant's current frost, heat or gust episode uses and the last sync that saw it (the `weather_alert` duty, §9); deleted when a sync finds no alert of that kind, and on purge |

Recovery, rescue, stall, upgrade and pest state lives in `care_protocols.data`, not in `package_state`.

## 12. Conformance (`CareAdvisorConformance`)

The suite tests through the protocol and the arrange helper only. A subject's `arrange` provides:

```python
class CareAdvisorArrange(Protocol):
    async def plant(
        self,
        *,
        medium: GrowingMedium = GrowingMedium.soil,
        sensitivity: WateringSensitivity | None = WateringSensitivity.average,
        pot_size: PotSize = PotSize.medium,
        pot_diameter_cm: float | None = None,
        drainage: Drainage = Drainage.yes,
        saucer: bool | None = None,
        canopy_width_m: float | None = None,
        crown_rot_prone: bool = False,
        water_quality_sensitive: bool = False,
        species_known: bool = True,
        new_to_home_on: date | None = None,
        status: PlantStatus = PlantStatus.healthy,
        outdoor: bool = False,
    ) -> PlantId: ...
    async def update_facts(self, plant_id: PlantId, **facts: object) -> None: ...
    async def set_status(self, plant_id: PlantId, status: PlantStatus) -> None: ...
    async def diagnose(
        self, plant_id: PlantId, *, issue_key: IssueKey, pest_type: PestType | None = None
    ) -> DiagnosisId: ...
    async def member(self, role: Role) -> Actor: ...
    async def archive(self, plant_id: PlantId) -> None: ...
    async def settle(self) -> None: ...          # deliver pending events to the advisor's subscribers
    def set_today(self, local_date: date) -> None: ...  # move the clock to 09:00 local on that date
```

Rules the suite checks (the fake and the real implementation both pass them):

1. Check wording: each of the five checked rows of §4 returns exactly the `check_kind`, `short`, `question`, levels, meanings, labels and not-yet labels shown, through both `check_wording` and `check_wording_for`; water culture returns `None`; unknown sensitivity returns the average row; unknown medium returns the soil row; each method-hint row of §4 for pot diameters 10, 15, 30 and unknown.
2. Technique: method and amounts for each pot size class with drainage yes (§3 worked amounts); drainage no gives `measured_small` with one amount; drainage unknown gives the drainage-unknown note; a saucer sets `empty_saucer`; crown-rot prone gives `bottom`; bark, clay pebbles and water culture give their methods with no amount; a water-quality-sensitive species gives the note; unknown pot size gives `amount_is_estimate` and "(estimate)" in `text`.
3. Risks: `no_drainage` opens for drainage no and not for yes or unknown; `pot_too_large` opens for a 30 cm pot with a 0.12 m canopy, not for 20 cm with 0.12 m, not with unknown canopy width; `species_unknown` opens without a species and closes with `condition_gone` when one is set; `new_to_home` opens within 14 days of the date and closes after. `evaluate_risks` twice returns the same risk IDs. Each open risk has exactly one fix occurrence (`new_to_home`: the pest watch).
4. Dismissal: a helper and the system get `PermissionDenied`; an unknown ID gets `NotFound`; an empty reason gets `ValidationFailed("reason")`; the admin closes it with `dismissed`, `closed_by` and `close_note`; a second dismissal returns it unchanged; re-evaluation with the trigger still holding does not reopen it; after the trigger lapses once and returns, a new risk opens.
5. `open_risks()` holds exactly the open risks of active plants, ordered as §2.2 rule 8; archiving a plant removes them.
6. Pests: a diagnosis with `spider_mites` (after `settle`) gives `active_pest_protocol` with `rounds_total = 3` and `phase = rounds`; `mealybug` gives 4; `fungus_gnats` gives 0 and `phase = traps`, and `check_wording` and `technique_for` then carry the fungus-gnat note.
7. Recovery: a status change healthy → stressed gives a `recovery_episode` with `hold_in_place_until = started_on + 14 days`; → critical sets `rescue` to a value other than `not_requested`; back to healthy gives `None`.
8. Report: `build_report` twice for one ended month returns equal reports; a month not ended raises `Refused("month_not_over")`; a malformed month raises `ValidationFailed("month")`; `report_ready()` returns the notice until `mark_announced(month)`, then `None`; `report_unseen(m)` is true for each member until that member's `mark_seen`; `mark_announced` for a month with no report raises `NotFound`.
9. `best_spot` for a plant in a household with no location returns `not_available` with `unavailable_reason = no_location` and no spots; for an outdoor plant it returns `not_available` with `unavailable_reason = outdoor`, no spots and `text` "Spot comparison is for indoor plants.".
10. Every plant-taking method raises `NotFound` for an unknown plant ID.
11. No method of the protocol calls the AI.

12. Owner decision 2026-12-13: `outgrown_pot` opens for a 15 cm pot after `update_facts(plant_height_cm=50)` and not with 40; it never opens with pot size `unknown` and no diameter; it has one fix occurrence. A plant with no risks has `amount_factor == 1.0` and `amount_note is None`. `room_patterns()` is `()` when no plant has a sign.

Behaviour that depends on light, weather, the estimator or the AI (learned amounts, room patterns, episode and risk photos, too dark, scorch, cold draught, chronically wet, dries too fast, best-spot ranking and words, stepped moves, look-ahead, rescue and stall calls, upgrades, neighbour inspections, outdoor alerts) is tested in `tests/care/` against the light, weather, intelligence and nudge fakes, per T34's acceptance criteria.

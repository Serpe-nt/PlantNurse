# T30 — Evaluation engine: scheduler, estimator, evaluation, guards

Track: core · Agent: dev-core · Order: 3 · Needs merged: T14 · Builds against fakes of: light and weather, species knowledge, decision advisor, care advisor

## Goal

The part that decides, silently, what each plant needs: the restart-safe job runner that the foundation's tick loop calls, a coded estimator whose learning is derived from history, the morning evaluation that asks the AI as little as possible and never lets one failing plant block the rest, the guards that limit advice everywhere it appears, and the store of decisions. Evaluation sends nothing. Turning decisions into dated windows and occurrences is T35's job, and care days and messages are T37's, not yours.

If this proves too large for one dev session, a Lead may split it into the job runner and the estimator (sections 1 and 2) and the guards, evaluation and decision store (sections 3 to 7).

## You own

- `engine/__init__.py` (exports `register(container)`)
- `engine/job_runner/**`, `engine/estimator/**`, `engine/evaluation/**`, `engine/guards/**`, `engine/decisions/**`, `engine/constants.py`
- `tests/engine/**` except `tests/engine/care_windows/**` (T35's) and `tests/engine/nudge_planning/**` (T37's), including `tests/engine/__init__.py` and `tests/engine/conftest.py`

T35 will own `engine/care_windows/**` and T37 `engine/nudge_planning/**`; do not create files there. Your `register(container)` registers those sub-packages when they exist, using the sub-module discovery that `app.md` defines, so they plug in without editing your files.

The scheduler tick loop (every 30 seconds), its heartbeat and the job registry on the container are built in the foundation (T01) and are not yours; you build the job runner that the tick loop calls.

You own these tables and no others: `decisions`, `evaluation_progress`, `job_runs`. Everything else goes through its owner's protocol: services (real, merged: T10 and T14), the light and weather queries, the species-knowledge protocol, the decision advisor and the care advisor (fakes). You do not edit `app.py`, `config.py`, `db/**`, `domain/**`, `tests/fakes/**`, `tests/contracts/**`, `tests/conftest.py` or `docs/contracts/**`; ask for changes under "Requests" in your report.

## Read first

`CLAUDE.md`; `docs/contracts/engine.md` (`guarded_advice`, `can_complete`, the completion-guard protocol injected into services, `next_check_in_days`, the job runner, the evaluation state, the decision store), `care-rules.md` (authoritative for cycles, readings, guards and the seven-case table), `services.md`, `domain.md`, `events.md`, `light-weather.md` (light verdicts, heating season, outdoor weather), `ai-routes.md` (the `DecisionAdvisor` protocol and decision schema; the species-knowledge protocol for class, sensitivity, feeding months and misting), `care-advisor.md` (standing risks and technique, which you include in the evaluation state), `config.md`, `app.md` (`register(container)`, sub-module discovery, the job registry on the container, the tick loop and its heartbeat).

## Build

All constants live in `engine/constants.py`, each with a one-line note. Values marked "starting value" are not in the owner's defaults: mark each as a starting value in the module and list every one in your report. The interface labels what depends on them as estimates.

### 1. Job runner

- **What exists already.** Packages add jobs to the job registry on the container from their own `register(container)` (`app.md`); the registry only stores them. A job has a unique name, a schedule (a local time in the household zone, or an interval), an optional list of jobs it runs after, and a coroutine. The foundation's tick loop calls your runner every 30 seconds and owns the heartbeat.
- **Your runner** (the job-runner entry in `engine.md`), called once per tick with the current time: decides which registered jobs are due, runs them, and records each run under a run key (job name plus local date, or plus interval slot) in `job_runs` with start, end and outcome. A run key that already has a run is never run again.
- **Local-date jobs** run once per local date. If the process was down at the scheduled time, the job runs as soon as the process is up that date. A configured time that does not exist on a clock-change day runs at the next valid minute; a time that occurs twice runs at its first occurrence only.
- **Ordering.** A job with "runs after" waits until each named job has a run record (any outcome) for the same local date; if a named job still has none 30 minutes after this job's scheduled time, it runs anyway and logs why. A job that names a job nobody registered ignores that name.
- One failing job is recorded as failed and never stops the runner or other jobs; the runner never raises into the tick loop. A run interrupted by a restart is retried once on the same date.

### 2. Estimator

- Days until ready = base interval for the plant's watering class and season × factors × the learned factor.
- **Base intervals** (starting values, days, growing months / dark months): moisture-loving 5 / 8; average 8 / 12; drought-tolerant 14 / 28; unknown class uses average. Dark months are those the light and weather queries mark as dark (months whose typical outdoor daily light is under 40% of the yearly maximum). Without a location, October to March count as dark months.
- **Factors** (starting values): light verdict too dark ×1.3, low ×1.15, good ×1.0, very bright ×0.85; pot diameter under 12 cm ×0.8, over 25 cm ×1.2; terracotta ×0.85; no drainage ×1.2; heating season ×0.85; near a radiator in the heating season ×0.85; outdoor in a growing month ×0.7. Unknown facts use factor 1.0 and mark the output as an estimate.
- **Learned factor, derived from history.** It is recomputed from non-voided waterings and readings each time it is needed and never stored as a running value, so voiding an entry removes its effect. For each completed or current cycle: if it has a ready reading, the observation is the elapsed days at its first ready reading ÷ the unlearned estimate; if it has none but a not-ready reading at or after the unlearned estimate, the observation is (elapsed days at the latest such reading + 1) ÷ the unlearned estimate. The learned factor is the geometric mean of the observations from the last five cycles that have one, clamped to 0.5–2.0; with none it is 1.0.
- **Media.** Bark uses the same rule with "light and silvery" as ready. Clay pebbles learn the refill interval the same way from "empty or low" readings. Water culture has no drying rate: a water change every 7 days (starting value).
- **Next check after a not-ready reading:** `next_check_in_days(plant, reading)` (listed in `engine.md`) returns max(1, round(0.3 × interval)) after a not-ready reading and max(2, round(0.5 × interval)) after a wet one, where interval is the current estimate (starting values). T35 uses it for the drying forecast.
- An intake watering seeds the estimate for a plant with no cycle: the first estimated dry day counts from it.
- **Calibration state.** A plant is calibrating while fewer than 3 cycles have completed (a cycle completes when the next cycle-starting watering is logged). Expose the count.
- A plant with no cycle gets the conservative generic estimate for its class and is marked "no cycle yet".

### 3. Guards (pure functions)

Implement `care-rules.md` exactly as pure functions over the plant's facts and ordered history. Readings, cycles and the current reading come from the Care service (T14 implements the cycle rule: a reading belongs to a cycle only if it happened after and was recorded after the cycle-starting watering; intake waterings, approximate entries with origin "intake", and inferred rain start no cycle; for a plant with no cycle the current reading is its latest non-voided reading).

**Checks by medium and class.** The check kind follows from the plant: soil or unknown medium uses the class (moisture-loving: top 2 cm; average: a finger deep; drought-tolerant: whole pot; unknown class: average); bark uses bark; clay pebbles use the reservoir; water culture has no check and no reading guards, and its only watering task is a water change on its interval. "Ready" means: dry (top 2 cm, finger), dry through (whole pot), light and silvery (bark), empty or low (reservoir). The veto level is wet (soil kinds and bark) and fine (reservoir).

**When "water" may be advised:**

- Stressed, critical, new (no cycle yet), calibrating, and recently upgraded plants (fewer than two cycle-starting waterings since the last status improvement): only with a current ready reading at most 24 hours old. Otherwise the advice is "check first". Every new plant's first watering-related action is a check.
- Healthy plants past calibration: allowed without a reading, but any non-voided not-ready reading in the last 24 hours blocks it.
- A veto-level reading (wet, or a "fine" reservoir) in the last 24 hours blocks it for every plant, even if a later reading says ready.
- Never within 12 hours of a cycle-starting watering.

**Seven cases** (critical soil plant, all within an hour unless stated), as a table-driven test:

| Events in order | "Water" allowed? |
|---|---|
| Ready reading | Yes |
| Ready reading, then Watered | No: new cycle, no reading yet |
| Ready, then not-ready | No: the latest reading wins |
| Ready, then wet | No |
| Wet, then ready | No: wet veto |
| No reading | No |
| Ready reading at 12:30, then a watering entered at 21:00 dated 08:00 | No: the reading does not belong to that cycle |

**Other guards.**

- Review at most 3 days out for stressed plants and 1 day for critical ones (a silent re-evaluation, not a message).
- No feeding for stressed, critical or dormant plants, except half-strength feeding when the latest open diagnosis names a nutrient deficiency and does not name root damage or rot, and the dilute nutrients a reservoir plant gets with every refill.
- An inferred rain event on an exposed outdoor pot postpones watering advice and asks for a check; it is never a reading and trains nothing.
- Every override records the guard and the reason.

### 4. `guarded_advice` and `can_complete`

- `guarded_advice(plant)` reads current facts and returns: the action allowed now (water, check first, skip, alert), the amount and technique hint (from the care advisor, guarded), the evidence behind it as facts with time and member in household time ("Soil reported wet today at 07:55 by Anna") separate from estimates ("probably dry by Thursday"), which parts are estimates (an unreviewed species profile, an unentered height, a generic profile), and any alert that must stay visible beside a check request. A pest alert and a check request for the same plant are both returned. Care messages, action sheets, the Mini App, plant chat, diagnoses and rescue plans all use it.
- `can_complete(occurrence, seen_care_revision)` returns exactly one of: **fine**; **already resolved** (by whom and when); **advice changed** (with the evidence). Advice changed applies only when the care-state revision has moved since `seen_care_revision` and `guarded_advice` no longer allows the occurrence's action (for a watering: water no longer allowed). A rotation, feed or other chore is fine whenever it is open. A check is always fine while open.
- Provide the real completion guard for services (the protocol in `engine.md`) by delegating to `can_complete`, and hand it to the services from `register(container)` as `app.md` describes.

### 5. Evaluation state

The compact per-plant input in `engine.md`: growing medium and watering class; the care cycle and current reading; days since the cycle-starting watering, or "unknown"; recent waterings and readings with ages; estimator output and learned factor; calibration count; light against the species thresholds (verdict, growing-season light and direct-sun hours from the light and weather queries); outdoor weather summary for outdoor plants; heating season; status and trend; open symptoms; standing risks and technique from the care advisor; notes since the last decision. Canonical JSON with sorted keys. Its SHA-256, excluding fields that change only because a day passed (ages, "days since"), is the decision input hash.

### 6. Morning evaluation

- **Order each morning:** weather sync, then light for yesterday (both registered by the weather package; your evaluation job runs after the light job, under the ordering rule), then evaluation at the evaluation time (default 06:00), then planning (T37 subscribes to your evaluation-completed event).
- **Catch-up.** It runs once per local date; late is never skipped. After a restart at 11:30 with the 06:00 run missed, it runs at once.
- **Selection.** Plants whose review date has arrived or whose input hash changed since their last decision. A due review always runs even with an unchanged hash. An unchanged plant with a future review date makes no advisor call.
- **Calls.** One advisor call first; when it returns, the rest with concurrency four.
- **Applying a result.** Re-load the plant when the answer returns. If the plant revision changed or the plant was archived while the request was in flight, store the result as superseded history and queue the plant again. Otherwise apply the guards to the facts as they are now (the care-state revision may have moved), build the displayed reason and amount from the guarded outcome (never the model's wording when a guard changed the action), and store the decision with its due date, review date, plant revision and care-state revision.
- **Clamping.** Out-of-range model values are clamped in code and each clamp is counted on the decision and in a counter: due in days 0–60; days to next review 1–14, then capped by status (3 stressed, 1 critical); confidence 0–1; reason at most 140 characters (cut at a word with an ellipsis); at most 3 extra care tasks; question at most 200 characters; amount within 0.5–1.5 × the technique's range.
- **Failures.** An advisor failure (`AIUnavailable`, refusal, invalid result, timeout) uses the estimator and marks the decision fallback; guards apply identically. Any other exception for a plant (a bug, missing data, the estimator failing) gives that plant a guarded default of "check first", flagged failed, logged with the plant ID; one failing plant never blocks the others.
- **Progress and resume.** Record per-plant progress for the date in `evaluation_progress`. After a crash part-way through, a restart evaluates only the remaining plants.
- **Completion.** When every active plant has a current decision or a failure default for the date, write one evaluation-completed event for that date. A decision is current for date D when it was made on D, or made earlier with a review date after D and an unchanged input hash.
- **On demand.** A plant created after that day's evaluation gets an evaluation at once (subscriber on the plant-created event).
- **Re-evaluation on input change.** A care entry, a reading, a void, a photo, a health change or a weather alert for a plant queues a re-evaluation. Snoozes and claims are not input changes. If no evaluation of that plant started in the last 30 minutes it runs at once; otherwise exactly one runs 30 minutes after the previous one started, however many changes arrived. `guarded_advice` reads live facts, so advice is correct in between.
- Every write uses the system actor. The engine never creates a care entry or a reading.
- Each stored decision writes one decision-stored event. You create no task occurrences: T35 does that from your decisions, and T37 plans messages after your evaluation-completed event.

### 7. Decision store

The `decisions` table and the decision-store protocol in `engine.md`: action, due date, urgency, amount and technique hint, guarded reason, confidence, review date, extra care tasks, optional status suggestion, optional question, input hash, plant revision, care-state revision, source (AI, fallback, failure default), guard overrides, clamped fields, superseded flag, created-at. Queries: the current decision for a plant and date; history for a plant; whether every active plant is covered for a date.

### 8. Registration and conformance

`register(container)` registers the morning evaluation job, the re-evaluation runner (every tick), the subscribers above, and the completion guard for services, then the optional `engine.care_windows` and `engine.nudge_planning` sub-packages. Wire the conformance suites in `tests/contracts/` for the engine protocol (`guarded_advice`, `can_complete`), the completion guard, the job runner and the decision store against your real implementations from `tests/engine/`.

## Acceptance criteria

- The conformance suites for the engine protocol, the completion guard, the job runner and the decision store pass against the real implementations, run from `tests/engine/`.
- The seven cases produce Yes, No, No, No, No, No, No for a critical soil plant, as a table-driven test.
- Readings by class and medium: a stressed fern is allowed water after "top 2 cm dry" 2 hours old; a stressed cactus is not allowed after "moist below" and is after "dry through"; a stressed orchid in bark is allowed after "light and silvery"; a reservoir plant is allowed a refill after "low" and blocked for 24 hours by "fine"; a water-culture plant gets a water change every 7 days and no check.
- A ready reading 25 hours old does not allow water for a critical plant; a wet reading 23 hours old blocks water for a healthy plant; a not-ready reading 2 hours old blocks water for a healthy plant past calibration; a healthy plant past calibration with no reading is allowed water; a watering 11 hours ago blocks water and 13 hours ago does not (other guards permitting).
- A new plant with no cycle and the advisor unavailable and no location set gets "check first" as its first watering-related action, never "water". A plant upgraded from stressed to healthy stays check-first until its second cycle-starting watering after the upgrade.
- Feeding: a critical plant is held; a stressed plant whose open diagnosis names a nutrient deficiency gets half-strength feeding; with root rot also named it is held; a reservoir refill carries nutrients for a stressed plant.
- Each guard has a test where the advisor says the opposite and the stored decision follows the guard, with the override recorded and the displayed reason matching the guarded action.
- A wet reading arriving while that plant's advisor request is in flight: the stored decision is "check first" or "skip", never "water". The same with the fallback.
- `can_complete`: after a not-ready reading moves the revision, a watering occurrence returns "advice changed" with that reading as evidence, while the same plant's open rotation returns "fine"; a done occurrence returns "already resolved" with the member's name.
- Clamping: a model reason of 300 characters is stored at most 140; a review of 8 days for a critical plant is stored as 1; confidence 1.4 is stored as 1.0; each is counted.
- One plant whose state builder raises an error gets a "check first" default flagged failed; the other plants get normal decisions; the evaluation-completed event is still written.
- A crash after half the plants are evaluated: on restart only the remaining plants are evaluated, and the evaluation-completed event is written once, after all are covered.
- Restart at 11:30 after a missed 06:00: evaluation runs at 11:30 and nothing is recorded as skipped.
- Europe/Lisbon with a job at 01:30: on 29 March 2026 it runs once at 02:00 local; on 25 October 2026 it runs once, at the first 01:30. Each local-date job runs exactly once per date across three simulated restarts.
- Ordering: evaluation registered to run after the light job waits for it; with the light job never registered, evaluation runs at 06:00; with the light job registered but not run by 06:30, evaluation runs at 06:30 and logs why.
- A failing job is recorded failed, the runner returns normally to the tick loop, and the next call runs the other jobs; calling the runner twice in the same tick slot runs nothing twice.
- `register(container)` works with and without `engine.care_windows` and `engine.nudge_planning` present.
- An unchanged plant with a future review date causes no advisor call; a new reading on it causes one. The first advisor call completes before any other starts; at most four run together. A due review with an unchanged hash still runs.
- Re-evaluation collapse: readings at 10:00, 10:05 and 10:20 cause advisor calls at 10:00 and 10:30 only. A snooze and a claim cause none.
- A plant created at 15:00, after that day's evaluation, gets a decision for that date within the same minute.
- A late result for a plant whose plant revision changed in flight is stored superseded and the plant is re-queued.
- Estimator: each factor moves the estimate the documented way; the learned factor moves down after a ready reading at day 4 of an 8-day estimate and up after a not-ready reading at day 9; it stays within 0.5–2.0 for ten extreme cycles; voiding the reading that moved it restores the previous value exactly; calibration count reaches 3 after three completed cycles.
- `next_check_in_days` returns at least 1 after not-ready and at least 2 after wet.
- An inferred rain event postpones an outdoor watering and asks for a check, changes no learned factor, and is absent from the guards' readings.
- Every engine write is attributed to the system actor; none creates a care entry, a reading or a task occurrence.
- `make check-scope PKG=engine` passes.

## Out of scope

Windows, occurrences, recurrence, snooze limits and Upcoming (T35); care days, nudge planning and deliveries (T37); standing risks, technique and check wording (T34, through the care advisor); prompt wording and the real advisor (T31); sending anything (T40).

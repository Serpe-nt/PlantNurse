# T36 — Decisions and reviews: the decision advisor, photo comparison, weekly review with Batch mode

Track: ai · Agent: dev-ai · Order: 4 (together with T31) · Needs merged: T25 · Builds against fakes of: services, engine

## Goal

The daily-judgement side of the AI layer: the decision advisor the engine calls each morning, photo comparison for stressed plants' weekly photos, and the weekly review of stressed and critical plants, optionally through the Batch API. T31 runs at the same time in the same worktree on separate files.

## You own

- `ai/wiring/decisions.py` (your `register(container)`)
- `ai/decision.py`, `ai/compare.py`, `ai/review.py`, `ai/schemas/decisions.py`
- `ai/prompts/decision_v1.md`, `ai/prompts/compare_v1.md`, `ai/prompts/review_v1.md`
- `tests/ai/decisions/**` (including its own `conftest.py`, `__init__.py` if the project's test layout needs it, `snapshots/`, `test_conformance_advisor.py` and `test_conformance_photo_comparison.py`), `tests/ai/live/test_decisions_live.py`

Source paths are relative to `src/plantnurse/`. Edit nothing else: not T12's, T21's or T25's files, and not T31's files (`ai/chat.py`, `ai/sessions.py`, `ai/conversations.py`, `ai/guard_check.py`, `ai/router.py`, `ai/summarise.py`, `ai/html.py`, `ai/schemas/chat.py`, its prompts, `ai/wiring/chat.py`, `tests/ai/chat/**`). If a shared file needs a change, ask under "Requests" in your report. This task writes `analyses` only through T21's module and owns no other table. Decisions, guards and evaluation belong to the engine; plants, photos and the health log to services. Reach them only through their protocols.

## Read first

- `CLAUDE.md`.
- `docs/contracts/ai-routes.md` (the `DecisionAdvisor` and `PhotoComparison` protocols, route schemas), `app.md` (the job registry on the container), `domain.md` (the decision shape, enums), `services.md` (Inventory, Photos including the stored copy for a given size, Health; the Actor rule), `engine.md` (`guarded_advice`, the evaluation state the advisor receives; the job registry itself is in `app.md`), `care-rules.md` (care cycle, current reading, when watering may be advised), `events.md`, `config.md` (the weekly-review Batch setting, the decision effort override).
- T12's gateway, layout, fence, clamp, ledger and fake client; T21's `ai/images.py` and `ai/analyses.py`; T25's `ai/dossier.py`, `ai/guard_context.py` and `ai/late.py`.
- The fakes in `tests/fakes/` for services and engine.
- Load the `claude-api` skill and re-read structured outputs, mid-conversation system messages, prompt caching, `python/claude-api/batches.md`, and the `refusal` stop reason (fallbacks are rejected on Batch requests).

## Build

### 1. Decision advisor (route `daily_decision`)

Implements `DecisionAdvisor`. The engine passes the compact state (growing medium and species class, care cycle and current reading, days since watering or unknown, estimator output, light against thresholds, weather for outdoor plants, heating season, status and trend, open symptoms, standing risks, technique, notes) and calls one plant first, then the rest with concurrency four, so the system block is cached for the rest.

- Request: system A + R with one 5-minute breakpoint; user: fenced dossier B and the state as fenced data; G as a `role: "system"` message after it, with today's facts and `guarded_advice` with its evidence.
- Output (decision shape in `domain.md`): action (water, check first, skip, alert), due in days (0 is today), urgency, amount in ml and technique hint, a one-line reason, confidence, days to next review, extra care tasks, optional status suggestion, optional question. The due day matters: messages go out only on the day care is needed, so the model estimates that day rather than "soon".
- Clamps in code, each counted in the ledger (starting values, marked and reported): reason to 140 characters (cut at a word, with an ellipsis), due in days 0–30, review in days 1–14, amount 0–5,000 ml, confidence 0–1, at most five extra tasks. The engine applies the guards and its own review limits afterwards.
- The prompt explains the settled care rules so the model does not fight them: only the latest reading in the current cycle counts; stressed, critical, new and calibrating plants are checked before watering; a wet reading in the last 24 hours blocks watering; never water within 12 hours of a watering.
- Effort is `low` from the route table and stays configurable; T51's live pack measures low against medium and the Chief chooses.
- Non-model path: a refusal, failure, truncation or invalid output returns the typed failure and the engine uses its estimator. This is what the design relies on, since server-side fallbacks cover few likely refusals.

### 2. Photo compare (route `photo_compare`)

Two dated photos of one plant (the stored 1568 px copies, byte for byte) → better, same, worse or inconclusive, with the visible evidence. "Same" claims stability and needs comparable views. When the views cannot be compared (a whole plant against a close-up of one leaf, lighting that hides the symptom), return inconclusive with a short reason and the retake to ask for. Inconclusive carries no status suggestion, changes nothing and is excluded from the trend; both photos stay on the timeline. Refusal or failure is inconclusive. Results go through the analyses cache with the ordered pair as the image key.

This is the `PhotoComparison` protocol in `ai-routes.md`. Every result other than inconclusive (better, same, worse, with its evidence and the two photo IDs) is recorded through the Health protocol, as the system actor, so the care track can read "better" as a positive sign for recovery. Inconclusive is returned to the caller and recorded nowhere.

### 3. Weekly review (route `weekly_review`)

Per stressed or critical plant: trend, what is working, what to change, status suggestion. Two modes behind a setting:

- **Direct:** ordinary calls with server-side fallbacks.
- **Batch:** one Message Batches request per run, with no `fallbacks` parameter and no fallback beta (the Batch API rejects them). Results are matched by `custom_id`, never by position. An item that comes back refused is retried as a direct call; an errored or expired item is retried directly once; an item that still fails is skipped this week and logged.

Each request is stamped with the plant revision and request time, and results go through T25's `ai/late.py`: if the plant's species, status or location changed, or it was archived, the result is stored as superseded history and updates nothing else; otherwise it updates the health log (through the Health protocol) and the dossier's health digest, once.

### 4. Registration and live tests

`ai/wiring/decisions.py` registers `DecisionAdvisor`, `PhotoComparison`, and the weekly-review job in the job registry on the container (defined in `app.md`). Live tests (marked `live`; write, do not run): one decision, one photo comparison, one weekly review in Batch mode. Expected cost about $0.10.

## Acceptance criteria

1. Decision: requests for the same plant on two different simulated days are byte-identical through the dossier; today's facts and the guarded advice appear only in the system message after the user message; a scripted response parses into the decision type.
2. Clamps: a 300-character reason, a due-in of 90 days and a confidence of 1.4 are clamped and each clamp is counted by route and field.
3. Refusal, `max_tokens`, invalid output and `AIUnavailable` each give the typed failure, with no exception.
4. Cache marker: `daily_decision` carries exactly one 5-minute marker on the system block and no top-level marker.
5. The `DecisionAdvisor` conformance suite from `tests/contracts/` passes against the real implementation, wired from `tests/ai/decisions/test_conformance_advisor.py`.
6. Photo compare: a whole-plant photo against a single-leaf close-up (scripted) yields inconclusive, no status suggestion and no Health record; a scripted "better" is recorded once through the Health protocol with its evidence; the bytes sent equal the stored 1568 px copies. The `PhotoComparison` conformance suite from `tests/contracts/` passes against the real implementation, wired from `tests/ai/decisions/test_conformance_photo_comparison.py`.
7. Weekly review in Batch mode sends no `fallbacks` and no fallback beta; results delivered in shuffled order map by `custom_id`; a refused batch item is retried as a direct call with fallbacks.
8. A review started before a species correction and delivered after it, twice, leaves the correction in the dossier and one superseded history entry.
9. Injection: hostile text in a note or the state stays inside its fence and does not change the system blocks, the route or the model.
10. Wire snapshots for `daily_decision`, `photo_compare` and `weekly_review` (direct, and the batch request body) are stored and pass, and for each of those routes T12's schema-walk helper finds no length or range limits in the real schema and the cache markers on the wire match the route table.
11. Every starting value you chose is marked as one and listed in your report.
12. The live tests exist, are marked `live` and skipped by default, and your report lists them with the expected cost.
13. `make check-scope PKG=ai` passes.

## Out of scope

Chat, guard check, router and summaries (T31). Scheduling evaluations, applying guards to decisions, and storing decisions (engine). Choosing the final effort for `daily_decision` (T51 measures; the Chief decides). Any Telegram code.

# T25 — Intelligence II: diagnosis, rescue plan and second opinion, dossier, late results, deletion

Track: ai · Agent: dev-ai · Order: 3 · Needs merged: T21 · Builds against fakes of: services, light and weather, engine

## Goal

Give a sick plant a typed diagnosis with an issue key, a structured follow-up, a pest type and a staged plan; give a critical or stalled plant an Opus rescue plan or second opinion; and build the per-plant dossier every later request reuses, with every user-written and model-written field fenced and capped. Apply late results only once and only to the plant they were built for, and discard derived data when photos or plants are deleted. Compose T21's identification with all of this into the `PlantIntelligence` protocol the bot and the care package call.

## You own

- `ai/wiring/intelligence.py` (your `register(container)`)
- `ai/diagnose.py`, `ai/rescue.py`, `ai/dossier.py`, `ai/late.py`, `ai/guard_context.py`, `ai/deletion.py`, `ai/intelligence.py`, `ai/schemas/diagnose.py`, `ai/schemas/rescue.py`
- `ai/prompts/diagnose_v1.md`, `ai/prompts/rescue_v1.md`
- `tests/ai/diagnosis/**` (including its own `conftest.py`, `__init__.py` if the project's test layout needs it, `snapshots/`, and `test_conformance_intelligence.py`), `tests/ai/live/test_diagnosis_live.py`

Source paths are relative to `src/plantnurse/`. Do not edit T12's or T21's files (gateway, layout, fence, clamp, ledger, fake client, `ai/images.py`, `ai/analyses.py`, `ai/identify.py`, `ai/species.py`, the registration files, `tests/ai/conftest.py`, `tests/ai/species/**`); if one needs a change, ask under "Requests" in your report. This task writes the ai table `dossiers`, and `analyses` through T21's module. Plants, photos, diagnoses, the health log and tasks belong to services; guarded advice belongs to the engine; light verdicts to the light track. Reach them only through their protocols. A column you need that does not exist goes in `package_state` and into your report.

## Read first

- `CLAUDE.md`.
- `docs/contracts/ai-routes.md` (`PlantIntelligence`, route schemas, the issue-key set), `domain.md` (enums: statuses, task origins, observation kinds, pest types, standing risks; the ai tables), `services.md` (Inventory, Photos including the stored copy for a given size, Health, Care, Notes; the Actor rule), `engine.md` (`guarded_advice`), `light-weather.md` (verdict queries take the light class and sun tolerance as arguments), `events.md` (photo deleted, plant purged), `config.md`.
- T12's gateway, layout, fence, clamp, date guard and fake client; T21's `ai/images.py`, `ai/analyses.py`, `ai/identify.py` and `ai/species.py`.
- The fakes in `tests/fakes/` for services, light and weather, and engine.
- Load the `claude-api` skill and re-read vision input, structured outputs, streaming, mid-conversation system messages and `stop_reason` handling before writing code.

## Build

### Rules every flow in this task follows

- Requests use T12's layout: system = shared A + route prompt R; the first user message holds the fenced dossier B, the input and the images; a `role: "system"` message G after it carries today's facts and `guarded_advice(plant)` with its evidence (`ai/guard_context.py` builds G; T31 and T36 reuse it). Every user-written or model-written field goes through `fence()` with its cap.
- **Images.** Use T21's helper for the stored 2576 px copy (diagnose, rescue plan) and send it byte for byte.
- **Analyses cache.** Use T21's analyses key and add a hash of the plant facts the result depends on (diagnose) or the episode ID (rescue plan). Fallback-served, refused, truncated and invalid results are never stored.
- **Clamping.** Schemas have no length or range limits. Code clamps (follow-up due 1–30 days, stage offsets 0–60 days, at most eight stages, at most five causes; starting values, marked and reported) and counts every clamp in the ledger.
- **Non-model paths.** Server-side fallbacks cover few likely refusals, so these paths carry the design: a refused or failed diagnosis returns "could not diagnose" with no actions and a request for a soil check; a refused or failed rescue plan or second opinion returns "unavailable", stores nothing, and the caller keeps its check-first default.

### 1. Diagnose (route `diagnose`)

Input: dossier, optional photos, the symptom checklist, the latest soil reading, recent care; G carries today's facts and the guarded advice. Output:

- ranked likely causes, each with its evidence;
- **typed actions** (water, withhold water, feed, feed at half strength, repot, move, isolate, prune, treat pests, improve drainage, adjust humidity, observe) with wording, so whoever shows them passes watering and feeding through `guarded_advice` without parsing prose;
- things not to do;
- an **issue key** from the closed set in `ai-routes.md` (for example overwatering or root rot, underwatering, low light, scorch, pests, nutrient deficiency, cold damage, low humidity, transplant shock, other, unknown), so a newer diagnosis supersedes only follow-ups for the same issue;
- a **structured follow-up**: due in days and the observation to collect, from the closed set in `domain.md` (including "new growth" and "symptom gone");
- the **pest type** when pests are a cause (spider mites, mealybug, scale, thrips, aphids, fungus gnats, other);
- standing risks it noticed (drainage, pot size, placement);
- a suggested status;
- for a stressed plant, or one the diagnosis would make stressed, a **staged plan**: stages with a day offset, a typed action and the observation that shows it is working.

The prompt tells the model to look for causes before adjusting watering. The typed diagnosis is handed to the Health protocol, which stores it. The core track creates the follow-up automatically from the resulting event; there is no "accept" step, and this package creates no tasks.

### 2. Rescue plan and second opinion (route `rescue_plan`, Opus, structured and streamed, no cache marker)

- `rescue_plan(plant, episode, actor)` is called by the care package when a plant becomes critical, once per episode; the episode ID is part of the analyses key, so a repeat call returns the stored plan. It is a one-shot request built from dossier text, the latest diagnosis and G, never a continuation of a Sonnet conversation and never carrying earlier assistant content. Output: a staged plan (day offset, typed action, observation per stage), stored in the health log through the Health protocol, plus a short standing-instructions digest for the dossier (model-written, so fenced and capped at 600 characters when it enters B).
- `second_opinion(plant, reason, actor)` uses the same route with a second kind of input: the plant's full history (diagnoses, plans, outcomes) and the plan that stalled, plus the reason (stalled recovery raised by the care package, or the admin's Second opinion button). Admin and system actors only. Output: whether the current diagnosis still holds, a revised cause if not, and a revised staged plan if needed. Stored the same way.

### 3. Dossier (`ai/dossier.py`)

Deterministic text of at most about 900 tokens, in fixed order: identity and confidence; species digest (classes, not numbers); room and light verdict band (from the light fake, passing the profile's light class and sun tolerance); pot and growing medium; health history digest; care pattern (typical interval, not "days since"); standing instructions. Every user-written and model-written field is fenced with its cap. No date relative to today, no weather, no clock time; only allow-listed stable dates, and it must pass T12's date guard. Store text and hash in `dossiers`; rebuild only on the events that change one of those facts (species, placement, pot or medium, status, a new diagnosis or plan, a change in the care pattern).

### 4. Late results (`ai/late.py`)

Every request about a plant carries the plant revision it was built from. A result is applied once, only if the revision still matches; otherwise, or if the plant was archived, it is kept as dated history marked superseded and changes neither the dossier nor the status. A result delivered twice is stored once. T36 reuses this module for weekly reviews.

### 5. Deletion (`ai/deletion.py`)

Subscribe to the photo-deleted and plant-purged events in `events.md`. A deleted photo's analyses are discarded (through T21's analyses module). A purged plant's dossier and analyses are deleted. Species profiles are shared knowledge and stay. Conversations are T31's concern.

### 6. Protocol and registration

`ai/intelligence.py` implements `PlantIntelligence` from `ai-routes.md`: identify (delegating to T21), diagnose, rescue plan, second opinion, dossier text. `ai/wiring/intelligence.py` registers it and the subscribers.

### 7. Live tests (marked `live`; write, do not run)

One diagnosis with a photo, one rescue plan, one second opinion. Expected cost about $0.70 (two Opus calls).

## Acceptance criteria

1. With the fake client, diagnose, rescue plan and second opinion send the expected route, images inside the user message, and G as a system message immediately after it, and parse a valid scripted response into their typed results; an invalid response, a refusal and `max_tokens` each become the typed non-model result with no exception.
2. Images: the bytes sent equal the stored 2576 px copy from the Photos fake, unchanged.
3. Diagnosis: actions carry types (a "water" action is found without parsing prose); the result carries an issue key from the closed set, a follow-up with due days and an observation kind, and a pest type for a pest case; out-of-range day offsets are clamped and counted.
4. A diagnosis for unchanged facts and images is served from the analyses cache; a changed reading (facts hash) causes a new call.
5. Rescue: uses the Opus route, carries no cache marker, sends no earlier assistant content, is stored once per episode (a second call for the same episode makes no API call), and writes both the health-log entry and the digest.
6. Second opinion: uses the `rescue_plan` route with the second-opinion input; refused for a helper actor, allowed for the admin and the system actor.
7. Late results: a diagnosis returned after the species was corrected is stored as superseded history and leaves the dossier and status unchanged; the same result delivered twice is stored once.
8. Dossier: byte-identical across two builds on different simulated days for unchanged facts; logging a watering does not change it unless the care pattern changes; moving the plant does; it passes the date guard and stays under 900 tokens by a stated proxy for a plant with long notes; a nickname or note containing instruction-like text appears only inside its fence, escaped, never in the system blocks.
9. Deletion: deleting a photo discards the analyses built on it; purging a plant deletes its dossier and analyses and leaves species profiles.
10. The `PlantIntelligence` conformance suite from `tests/contracts/` passes against the real implementation, wired from `tests/ai/diagnosis/test_conformance_intelligence.py`.
11. Wire snapshots for `diagnose` and `rescue_plan` (both input kinds) with canned inputs are stored and pass, and for each of those routes T12's schema-walk helper finds no length or range limits in the real schema and the cache markers on the wire match the route table.
12. Every starting value you chose is marked as one and listed in your report.
13. The live tests exist, are marked `live` and skipped by default, and your report lists them with the expected cost.
14. `make check-scope PKG=ai` passes.

## Out of scope

Identification, profiles and the analyses cache itself (T21). Chat, decisions, comparisons and reviews (T31, T36). Creating follow-ups and other tasks from diagnoses or plans (the core track, from the diagnosis event). Deciding when a plant becomes critical or has stalled (care). Any Telegram code (bot).

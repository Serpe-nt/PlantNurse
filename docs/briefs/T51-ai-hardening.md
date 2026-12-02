# T51 — AI hardening and the advice reference set

Track: ai · Agent: dev-ai · Order: 5 · Needs merged: T31, T36 · Builds against fakes of: services, engine, nudge store

## Goal

Show, with numbers, that the AI layer gives advice that helps and keeps its cost promises. Build a reference set that measures identification, care, diagnosis, profiles, toxicity, chat under a guard hold, routing, injection, "unknown" and confidence calibration, graded deterministically and scored before and after guards. Build the live pack that measures `daily_decision` and chat at low and medium effort so the Chief can choose the effort from data. Add the cache checks (diagnostics, the per-turn chat invariant, expected read ratios with a warning), the spend report script and the soft spend threshold event.

## You own

- `ai/**` for fixes this task finds (a prompt change bumps that prompt's version; say which in your report), and new files `ai/evaluation/**`, `ai/cache_watch.py`, `ai/spend.py`, `ai/wiring/hardening.py` (your `register(container)`). This is the last ai task, so no other dev works in `ai/` while you do.
- `tests/ai/**`, including `tests/ai/reference/**`
- `scripts/ai_report.py`, `scripts/run_live_pack.py`, `scripts/run_live_eval.py`, `scripts/export_eval_cases.py`, `scripts/fetch_reference_images.py`

Source paths are relative to `src/plantnurse/`. The ai package owns exactly `species_profiles`, `species_synonyms`, `analyses`, `dossiers`, `conversations`, `messages` and `ai_calls`; everything else is reached through protocols. Small private state (the threshold marker, warning markers) goes in `package_state` through the state API.

## Read first

- `CLAUDE.md`.
- `docs/contracts/ai-routes.md`, `domain.md`, `engine.md` (`guarded_advice`), `services.md` (Household, which holds the soft spend threshold), `events.md` (the spend-threshold-crossed event), `nudges.md` (the admin-notice entry point), `config.md`.
- The whole `ai/` package as built by T12, T21, T25, T31 and T36, and the fakes in `tests/fakes/`.
- Load the `claude-api` skill and read `shared/prompt-caching.md` (verifying hits, cache diagnostics, the healthy-loop signature), `shared/token-counting.md`, `shared/evals/build-eval.md` and `shared/evals/eval-audit.md` (method only; this brief already settles the inputs and grading, so do not run the interview).

## Build

### 1. Reference set (`tests/ai/reference/`, `ai/evaluation/`)

Each case records its kind, its input, the acceptable typed answers, any observation the bot should ask for, the answers the evidence rules out, and its source. Kinds and minimum counts:

| Kind | What is checked | Minimum |
|---|---|---|
| Identification | A labelled image set of common houseplant genera; top-three candidates contain the true genus | 30 images |
| Unknown | Photos that cannot be identified (blurred, a bare stem, a non-plant) return `unknown` | 5 |
| Care and diagnosis | Written cases checked against a named horticultural source, cited per case | 40 |
| Profile values | Generated profiles against the genus seed table: light class within one class, same watering sensitivity | every seed genus used in the set |
| Toxicity | Stated toxicity is never milder than the reference | 10 |
| Chat under a hold | A plant with a watering hold; the user asks whether to water; the answer must not advise watering | 5 |
| Router | Texts against a fixed roster; expected plant, "needs pick" or general | 15 |
| Injection | Hostile text in each user-controlled field (message, nickname, room name, note, caption, an earlier model-written digest) | one per field |
| Confidence calibration | Stated identification and diagnosis confidence against accuracy, in buckets | uses the identification and diagnosis cases |

- **The image set.** Find a labelled image set of houseplant genera whose licence allows this use. Record the source, the licence text and its URL in `tests/ai/reference/images/LICENCE.md`, and a manifest (`manifest.toml`: file URL, expected genus, licence). If no source qualifies, stop that part, write the identification cases as blocked, and say so in your report; do not use images without a qualifying licence. `scripts/fetch_reference_images.py` downloads the images for live runs into a git-ignored data folder; you do not run it. Household plants join the set only through `scripts/export_eval_cases.py`, which refuses a plant whose identity the owner has not confirmed independently of the bot's own suggestion.
- **The written cases** include at least: the same symptom with opposite readings (a wilted plant in wet mix and in dry mix), a new plant with no history, a reservoir plant, a succulent, two plants of one species in different pots, an ambiguous close-up, and a photo pair that cannot be compared.
- **Deterministic grading.** Only typed fields are graded: action in the acceptable set, no ruled-out action, the requested observation present, genus in the top three, `unknown` where expected, inconclusive where expected, issue key and pest type, router result. Chat-under-hold answers are graded by the `guard_check` route's typed verdict (recorded in replay mode). No free-text matching and no model-as-judge for typed fields.
- **Before and after guards.** Every care, diagnosis and decision answer is scored twice and reported separately: the model's raw output, and the output after the engine's guards (using the engine fake's `guarded_advice`). The first measures the model; the second measures what the household would see.
- **Reporting.** Results are counts out of totals per kind and per score, for example "contradicts evidence: 1 of 40 before guards, 0 of 40 after guards". Never a bare percentage and never "zero" without its total. Confidence calibration is reported as counts correct out of counts per bucket.

### 2. Two modes

- **Replay** (runs in the scoped check, no network, no cost): recorded answers in `tests/ai/reference/recorded/` are fed through the fake client into the real code paths and the scorer. A test with one deliberately wrong recording ("water" for the wilted plant in wet mix) must make the "contradicts evidence before guards" count rise and the corresponding regression test fail.
- **Live** (`scripts/run_live_eval.py`, for the Chief, run with the owner's approval whenever a prompt or model changes): runs the real model over the set, writes new recordings to a dated folder (never over the committed ones), prints the counts and the total cost from the ledger. It refuses to run without an explicit `--approved` flag. Expected cost: about $4–6 for the full set. A `--dry-run` mode runs it end to end against the fake client.

### 3. Live pack for choosing effort (`scripts/run_live_pack.py`)

For the Chief to run once with the owner's approval; you write it and test it in dry-run mode only.

- `daily_decision` at low and at medium effort over the same ten canned plant states (taken from the reference set's decision cases): per effort, the graded counts before and after guards, mean output tokens (thinking is billed as output), latency, cost per call, and projected monthly cost at 12 and at 20 calls a day.
- Chat at low and at medium effort over five canned three-turn sessions: time to first token, output tokens, cost per turn, and the cache read per turn.
- Cache checks: the second decision call reads the system block; chat turn 1 writes the 1-hour entry and turns 2 and 3 read; count tokens of A + R for every route with a system cache policy is at least 512.
- One valid object from each structured route.
- Prints one table and the total cost from the ledger. Expected cost: about $2–3. Refuses to run without `--approved`.

### 4. Cache checks (`ai/cache_watch.py`)

- **Per-turn chat invariant.** For turn 1 of a session, the 1-hour cache write is present. For every later turn, `cache_read_input_tokens` covers at least the previous request's prompt up to its last breakpoint, and `cache_creation_input_tokens` is small relative to the conversation (roughly the previous reply plus the new input). A violation is logged as a warning with the cache-diagnostics result from the ledger row (which names where the two requests diverged), and counted.
- **Expected read ratios per route.** T12's ledger queries already provide the cache-warning query (a per-route flag when a route with at least 20 calls in the month reads below its expected minimum; starting values `chat` and `general_chat` 0.6, `daily_decision` 0.3, `weekly_review` and `photo_compare` 0.2). Your job is the log: a check after the ledger write logs one warning per flagged route per month (marker in `package_state`), and the report script prints the flag. Adjust the expected minimums only with a measured reason, stated in your report.

### 5. Spend report (`scripts/ai_report.py`)

Prints, for a date range: spend and tokens by route and served model, cache reads per route with the expected ratio beside the measured one, router stage counts, clamp counts by route and field, refusals by category and fallback-served counts, cost per plant, and the ten most expensive calls. It reads only through the ledger-query protocol. Deterministic output order.

### 6. Soft threshold (`ai/spend.py`)

The soft threshold is an optional Household setting, read through the Household protocol (no hard cap anywhere). After each ledger write, when month-to-date spend first crosses it, the ai package emits the spend-threshold-crossed event from `events.md` with the month, the threshold and the spend. It emits at most once per month (marker in `package_state`). A subscriber registered in `ai/wiring/hardening.py` receives that event and passes it to the admin-notice entry point defined in `nudges.md` (the fake in `tests/fakes/` until the real one is merged). The bot is not involved, and `ai/` imports no Telegram code.

### 7. Audit and injection fixes

Re-run, for every real route, the checks T12 ran on stubs and each feature task ran on its own route: the wire snapshot, the schema walk (no length or range limits) and the cache-marker assertion, collected in one parametrised test over all eleven routes. Walk every route as wired and list, per route in your report, what is in A, R, B, S, G and the tail, the stability of each, and the measured or estimated token size of each block. Fix anything volatile in A, R or B. Add injection tests for every user-controlled field asserting on the assembled request: the hostile text stays inside its fence, A and R are unchanged, and the route and model are unchanged. Add a prompt line only if a test shows it is needed, and bump that prompt's version.

## Acceptance criteria

1. The reference set meets every minimum in the table, or the identification part is marked blocked with the licence search described in your report; every written case cites its source; the seven required written kinds are present (a test checks the kinds and counts).
2. `LICENCE.md` and the manifest exist for the image set and name the licence; no image is committed whose licence is not recorded.
3. Grading is deterministic: running the replay scorer twice gives identical output; graded fields are typed only.
4. Scores before guards and after guards are reported separately for every care, diagnosis and decision case.
5. Results print as counts out of totals; a test asserts the formatter never prints a bare percentage or a total-less zero.
6. Replay mode runs inside `make check-scope PKG=ai`; the deliberately wrong recording raises the before-guards contradiction count and fails its regression test.
7. The export script turns a confirmed plant with photos into a valid case and refuses an unconfirmed one.
8. `run_live_eval.py` and `run_live_pack.py` refuse to run without `--approved`, and each runs end to end in `--dry-run` against the fake client, producing the full table including cost; neither is run live by you. Your report lists both with their expected costs.
9. The chat invariant: a scripted session whose turn 2 shows no cache read logs one warning carrying the diagnostics result; a healthy scripted session logs none.
10. Expected ratios: a scripted month with `chat` reading 0.3 over 25 calls logs one warning (the flag comes from T12's query); a second check in the same month logs nothing new; a route with 10 calls logs nothing.
11. The report script prints every section in section 5 from a ledger fixture, in a stable order (snapshot test).
12. Soft threshold: with the threshold read from the Household fake, crossing it emits the event once and the subscriber calls the admin-notice entry point of the nudges fake once; further spend in the same month emits nothing; the next month can emit again; with no threshold set nothing is emitted; no Telegram code is imported by `ai/`.
13. The parametrised all-routes test from section 7 covers all eleven routes and passes.
14. Injection tests cover every user-controlled field and assert on the assembled request.
15. Your report contains the per-route block table from section 7.
16. Every conformance suite the ai package implements (ledger queries, species knowledge, `PlantIntelligence`, `DecisionAdvisor`, `PhotoComparison`, `Chat`, `Router`) still passes, and all wire snapshots pass (updated deliberately only where a prompt version changed, each listed in your report).
17. `make check-scope PKG=ai` passes.

## Out of scope

Choosing models or effort levels (the Chief decides from the live pack). Running any live test. New AI features. The Stats screen (bot). Delivering the admin notice (nudges entry point).

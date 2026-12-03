# ai track status

Track Lead: ai. Worktree `../plantnurse-ai`, branch `track/ai`. Owns `src/plantnurse/ai/` and its tests, `scripts/ai_report.py`, the evaluation scripts.

Order: T12 → T21 → T25 → T31 and T36 together → T51.

## Tasks

| Task | Dev agent ID | Dispatched (UTC) | Report received | Review | Ready to merge | Commit |
|---|---|---|---|---|---|---|
| T12 AI gateway, cache policy, ledger | ace11228d142b8f9a (dev-ai) | 2026-12-03T12:41:57Z | 2026-12-03T12:59Z; fixes 13:09Z, 13:15Z | PASS (round 3) | **yes** | aabe826 |
| T21 Intelligence I: identification, species knowledge | aa8dea7e4f967f48a (dev-ai) | 2026-12-03T13:20:14Z | 2026-12-03T13:41Z | PASS (round 1) | **yes** | 91153cc |
| T25 Intelligence II: diagnosis, rescue, dossier | aa7373633499fa0df (dev-ai) | 2026-12-03T13:46:59Z | 2026-12-03T17:33Z (after a usage-limit stop and resume) | round 1 PASS with defects, fixed; round 2 PASS | **yes** | 41248e0 |
| T12 follow-up (ai-002, ai-003 answers) | ace11228d142b8f9a (dev-ai) | 2026-12-03T13:46:59Z | 2026-12-03T13:48Z | PASS (round 1) | **yes** | 23d23a8 |
| T31 Chat: sessions, guard check, router, summaries | adf11cb0762e64155 (dev-ai) | 2026-12-03T17:43:10Z | 2026-12-03T18:01Z | round 1 FAIL, fixed; round 2 PASS | **yes** | 26761d6 |
| T36 Decisions and reviews | a772423ac6d7d4ff1 (dev-ai) | 2026-12-03T17:43:10Z | 2026-12-03T17:56Z | round 1 PASS; two small fixes done 18:03Z | **yes** | 6bc69b0 |
| T51 AI hardening and the advice reference set | aef68f7cdaa0e729b (dev-ai) | 2026-12-03T18:18:54Z | — | — | no | — |

## T12

- Started from `main` at bdda381 (merge: already up to date).
- Review: round 1 FAIL (criterion 10 untested; criterion 19 hard-coded timeouts; `usage.iterations` entry without a model priced as unknown; non-AI exceptions could escape `run`; refusal/fallback never parsed by the real SDK). Round 2 FAIL (transport and malformed-body exceptions escaped `run`/`stream`; one test file name outside owned paths). Round 3 PASS.
- Scoped check at commit: `make check-scope PKG=ai` exit 0, 240 passed, 4 live deselected; ledger-query conformance suite 9 passed against the real `SqlLedgerQueries`.
- Decision: criterion 19's "one constants block" is read as the modules `ai-routes.md` names (`routes.py`, `clamp.py`, `ledger_queries.py`); each starting value is marked there.
- Decision: fence caps follow `ai-routes.md` §3 rule 3 (nickname and room 40), not the brief's 60; the contract is the shared truth.
- Manifest (54 files): `src/plantnurse/ai/` — `__init__.py`, `register.py`, `wiring/__init__.py`, `gateway.py`, `routes.py`, `layout.py`, `fence.py`, `dateguard.py`, `clamp.py`, `structured.py`, `errors.py`, `ledger.py`, `ledger_queries.py`, `pricing.py`, `fake_client.py`, `probe.py`, `prompts/shared_v1.md`; `tests/ai/` — `__init__.py`, `conftest.py`, `stubs/__init__.py`, `snapshots/wire_<route>.json` (12), `test_gateway_routes.py`, `test_gateway_calls.py`, `test_gateway_batch.py`, `test_gateway_register.py`, `test_gateway_escapes.py`, `test_layout.py`, `test_fence.py`, `test_fence_untrusted_input.py`, `test_dateguard.py`, `test_clamp.py`, `test_structured.py`, `test_ledger.py`, `test_ledger_pricing.py`, `test_ledger_queries.py`, `test_wire_snapshots.py`, `test_wire_responses.py`, `test_wire_failures.py`, `test_conformance_ledger.py`, `test_probe.py`, `live/__init__.py`, `live/conftest.py`, `live/test_gateway_live.py`.
- Integrated against: shared `FakeClaudeClient` (tests/fakes) for gateway behaviour; real `AsyncAnthropic` over a mock transport (`ai/fake_client.py`) for wire snapshots and SSE; real `SqlLedgerQueries` on migrated SQLite against `LedgerQueriesConformance`. No other protocols used.
- Starting values chosen (dev): concurrency 4; batch retrieve timeout 60 s, batch results 120 s, count tokens 60 s; SDK max retries 2; `daily_decision` effort low; timeouts (s) identify 120, species_profile 300, diagnose 120, rescue_plan 300, daily_decision 90, chat and general_chat 180, guard_check 60, router 30, summarise 60, photo_compare 120, weekly_review 120; expected minimum cache-read ratios chat and general_chat 0.6, daily_decision 0.3, weekly_review and photo_compare 0.2, flagged only at 20+ calls a month; fence caps as `ai-routes.md` §3 rule 3 (nickname and room 40, not the brief's 60; the contract wins).

- Live tests written, not run (need the owner's approval and key): two one-shot calls with a cache read on the second (about $0.02); chat two turns, 1 h write then read (about $0.02); count tokens of A alone, at least 512 (free); mid-conversation system message with fallbacks on (about $0.01).
- Follow-ups for later ai tasks:
  - `Gateway.count_tokens` and `submit_batch` let a caller bug (unknown route, `None` parts) escape as `KeyError`/`AttributeError`; wrap the early build as `_flow` does (T36 uses batch; T51 hardening at the latest).
  - A fallback to `claude-sonnet-5` may reject a request carrying G (mid-conversation system message); the route's non-model path covers it. Confirm in T51's live pack.
  - A ledger write failure is logged and swallowed (`ai_call_id=None`); an abandoned stream writes no row; the semaphore slot is held while a stream is consumed; the fence truncation counter is process-global; date-guard month names are case-sensitive.
  - Wire tests build the client with `max_retries=0` but the gateway uses `with_options(max_retries=2)`; a new wire test on a 5xx would sleep through retries.

## T21

- Started after merging `main` (2a1f194: light T11, web-ops T23, backup fix; no ai contract change) into `track/ai`; ai scoped check still green (240 passed).
- Builds against T12's real gateway on this branch, and the services and photos fakes.
- Review: round 1 PASS. Scoped check at commit: 334 passed, 7 live deselected; species-knowledge conformance suite (7 tests) passes against the real `SqlSpeciesKnowledge`.
- Manifest (28 files): `src/plantnurse/ai/` — `analyses.py`, `identify.py`, `images.py`, `plantnet.py`, `species.py`, `species_bounds.py`, `species_seed.py`, `schemas/__init__.py`, `schemas/identify.py`, `schemas/species.py`, `wiring/species.py`, `prompts/identify_v1.md`, `prompts/species_v1.md`, `data/genus_seed.csv`, `data/synonyms.csv` (both force-added, ai-004); `tests/ai/species/` — `__init__.py`, `conftest.py`, `test_identify.py`, `test_species_knowledge.py`, `test_conformance_species.py`, `test_plantnet.py`, `test_seed.py`, `test_analyses.py`, `test_wire_species.py`, `test_wiring_species.py`, `snapshots/wire_identify.json`, `snapshots/wire_species_profile.json`; `tests/ai/live/test_species_live.py`.
- Integrated against: real T12 gateway and ledger; shared `FakeClaudeClient` and the wire fake; Photos from the services fake (real Pillow images); real `SqlSpeciesKnowledge` on SQLite; Pl@ntNet over a mock transport only; Household not wired (Pl@ntNet off in the wiring test).
- Starting values chosen (dev): bounds base interval 2–60 d, minimum temperature −20 to 20 °C, maximum 15–45 °C, feeding 7–120 d, repot 6–60 months; generic profile intervals 8 and 12 d, 10–30 °C, feeding every 30 d in months 4–9, repot 24 months; class-derived base intervals for seed fallbacks moisture-loving 5/8, average 8/12, drought-tolerant 14/30; current-profile fence cap 8,000; Pl@ntNet timeout 20 s, concurrency 2, 3 results, minimum score 0.1, language en.
- Decision: Pl@ntNet is asked only after Claude names at least one candidate, so it confirms or disputes, and never turns Claude's "unknown" into a guess. Allowed by `ai-routes.md` (key and switch are necessary conditions only). Revisit only if the owner turns Pl@ntNet on and wants it as a rescue source.
- Seed table: 44 rows, drafted from model knowledge citing RHS (care classes) and ASPCA (toxicity), not checked page by page; all `reviewed=false`. Owner review before release (`PLAN.md` §14). Check first: `sedum`, `strelitzia`, `tradescantia` and the cactus rows marked `unknown`, because a seed-fallback profile shows seed toxicity as stored.
- Pl@ntNet terms the owner should read before turning it on (dev's summary of my.plantnet.org, 2026-12-03): free tier 500 identifications a day per key, HTTP 429 beyond; commercial use beyond the free tier needs a contract; one free account per person; non-profit tier requires "Powered by Pl@ntNet"; returned data has no explicit licence; images held in memory only during identification, but a query history of times and image URLs is kept. Code is off by default (no key, household switch off).
- Live tests written, not run: identify on a canned photo about $0.05; Monstera profile about $0.04; Sansevieria synonym profile about $0.04.
- Follow-ups: wire snapshots mask image bytes to their length, which depends on the Pillow/libjpeg build (may break on another machine); two identical concurrent identify requests both call the API (no single-flight; contract allows); the live profile test's docstring says "medium effort" but the route runs at high.

## T25

- Started after merging `main` (899cbb5: Chief integration pass with T12 merged, requests ai-001 to ai-003 answered, `AiErrorKind` gains `transport` and `malformed_response`, `FakeClaudeClient` gains `diagnostics` and `finish_batch`). ai scoped check green after the merge (334 passed).
- Builds against the real T12 and T21 code on this branch, and the services, light and weather, and engine fakes.
- The dev's session hit the account usage limit mid-task (14:05Z) and was resumed with "continue from the existing files" after the reset (17:31Z). Before review I screened the partial work for network, environment and secret access; it was clean.
- Review: round 1 PASS with three problems fixed before commit (rescue keyed on image hashes, so a new photo or a fallback-served first answer gave a second Opus call and record for one episode; a vacuous assertion; a closed diagnosis passed as `diagnosis_id`). Round 2 PASS. Scoped check at commit: 408 passed, 10 live deselected; `PlantIntelligence` conformance suite (14 tests) passes against the real `SqlPlantIntelligence`.
- Manifest (25 files): `src/plantnurse/ai/` — `diagnose.py`, `rescue.py`, `dossier.py`, `guard_context.py`, `late.py`, `deletion.py`, `intelligence.py`, `schemas/diagnose.py`, `schemas/rescue.py`, `prompts/diagnose_v1.md`, `prompts/rescue_v1.md`, `wiring/intelligence.py`; `tests/ai/diagnosis/` — `__init__.py`, `conftest.py`, `test_diagnose.py`, `test_rescue.py`, `test_dossier.py`, `test_late_and_deletion.py`, `test_wire_diagnosis.py`, `test_wiring_intelligence.py`, `test_conformance_intelligence.py`, `snapshots/wire_diagnose.json`, `snapshots/wire_rescue_plan.json`, `snapshots/wire_second_opinion.json`; `tests/ai/live/test_diagnosis_live.py`.
- Integrated against: real gateway, ledger, analyses, `SqlSpeciesKnowledge` and `Identifier`; services fakes (Inventory, Photos, Health, Care, Notes, Household, Engine), with plants mirrored into the real `plants` table for foreign keys; light, weather and care-advisor fakes; `FakeClaudeClient` and the wire fake.
- Starting values chosen (dev): 14 days of care and readings sent with a diagnosis; 2,000 characters for an earlier diagnosis or plan; 3 newest notes in B at 500 characters each; 600 characters for digest and standing instructions; 6 past cycles for the typical interval; 2 latest photos with a rescue plan; 500 characters per history line; 28 days of history for a second opinion with no active episode. B cap 3,600 characters is T12's.
- Decisions (endorsed by both reviews; wording request ai-005): the diagnose facts hash excludes `open_issues`; dossier subscribers are named `ai.dossier.<event_type>`; `applied=True` is written with the stored result and a cache hit repairs a missing Health record without an API call; rescue returns the first plan of an episode even after new photos (a fresh plan needs a new episode).
- Live tests written, not run: diagnose about $0.06; rescue plan about $0.30; second opinion about $0.30 (about $0.70 in all).
- Follow-ups: after a fallback-served first rescue, a repeat returns an empty `summary` (Health does not keep it; callers must tolerate it); `register()` resolves other packages' protocols lazily, so a missing one raises `LookupError` in a bus handler (fine once every package is registered); engine-written evidence in G is fenced as `source="user"`.

## T31 and T36 (together)

- Started after merging `main` (Chief pass: T21 merged; `.gitignore` anchored to `/data/`, ai-004 accepted in fb9750c; `PlacementInput.height_preset` optional, no ai impact). ai scoped check green after the merge (408 passed).
- Two dev-ai agents in the same worktree on disjoint files, as the briefs' ownership lists allow. Both build on the real T12, T21 and T25 code and the services, engine and nudge fakes.
- T36 review: round 1 PASS; two small fixes made before commit (a test covering every weekly-review input section with hostile text fenced, because an error there would silently skip a plant for the week; `batch_canceller` maps any exception to `AIUnavailable`). Scoped check at commit: 581 passed, 17 live deselected. `DecisionAdvisor` and `PhotoComparison` conformance suites pass against the real implementations.
- T36 manifest (22 files): `src/plantnurse/ai/` — `decision.py`, `compare.py`, `review.py`, `schemas/decisions.py`, `wiring/decisions.py`, `prompts/decision_v1.md`, `prompts/compare_v1.md`, `prompts/review_v1.md`; `tests/ai/decisions/` — `__init__.py`, `conftest.py`, `test_conformance_advisor.py`, `test_conformance_photo_comparison.py`, `test_decision.py`, `test_compare.py`, `test_review.py`, `test_wire_decisions.py`, `test_wiring_decisions.py`, `snapshots/wire_daily_decision.json`, `snapshots/wire_photo_compare.json`, `snapshots/wire_weekly_review.json`, `snapshots/wire_weekly_review_batch.json`; `tests/ai/live/test_decisions_live.py`.
- T36 integrated against: real gateway, ledger, layout and `Analyses`; T25's `Late`, `Dossiers`, guard context and image fetch; services, engine, light, weather and species fakes (`FakeWorld`); `FakeClaudeClient` and the wire fake.
- T36 starting values (dev): reason 140 characters, question 200, due in 0–30 days, review in 1–14 days, amount 0–5,000 ml, at most 3 extra tasks due in 0–30 days, state note cap 500, model text cap 600, 200 earlier attachments searched for the automatic photo pair, weekly review mode `direct`, 7 days reviewed, batch cancelled after 24 h, weekly job Monday 05:00, collect job every 600 s.
- T36 decisions: extra tasks follow the contract (3, chore kinds only) over the brief (5); `AIRequestRejected` on `photo_compare` maps to inconclusive reason `unavailable`; the wiring builds its own `Analyses`, `Late` and `Dossiers` because `decisions` loads before `intelligence` (reviewer checked no shared lock is needed).
- T36 live tests written, not run: decision about $0.01; photo comparison about $0.03; Batch weekly review about $0.02.
- T36 follow-ups for T51: add `Gateway.cancel_batch` and drop `batch_canceller` in `wiring/decisions.py` (it calls the SDK directly today); a crash between storing and recording a weekly review loses that week (`Health.record_review` has no `analysis_id`); a fallback-served comparison is not cached, so a repeat makes a second record; a ledger-write failure gives `AiCallId(0)` on a proposal.
- T31 review: round 1 FAIL (criterion 13, purge idempotence through the event path, untested; roster lines could overflow the 3,000-character cap; a reading logged during a stream was never told to the model; `answer_text` served non-replayable drafts; the change note carried the whole dossier). Round 2 PASS. Scoped check at commit: 592 passed, 17 live deselected; `Chat` and `Router` conformance suites (17 tests) pass against the real implementations.
- T31 manifest (32 files): `src/plantnurse/ai/` — `html.py`, `conversations.py`, `summarise.py`, `guard_check.py`, `sessions.py`, `chat.py`, `router.py`, `schemas/chat.py`, `prompts/chat_v1.md`, `prompts/general_chat_v1.md`, `prompts/guard_check_v1.md`, `prompts/router_v1.md`, `prompts/summarise_v1.md`, `wiring/chat.py`; `tests/ai/chat/` — `__init__.py`, `conftest.py`, `test_conformance_chat.py`, `test_conformance_router.py`, `test_session_prefix.py`, `test_turns.py`, `test_router.py`, `test_conversations.py`, `test_html.py`, `test_wire_chat.py`, `test_wiring_chat.py`, `snapshots/wire_chat_turn1.json`, `snapshots/wire_chat_turn2.json`, `snapshots/wire_general_chat.json`, `snapshots/wire_guard_check.json`, `snapshots/wire_router.json`, `snapshots/wire_summarise.json`; `tests/ai/live/test_chat_live.py`.
- T31 integrated against: real gateway, ledger, dossiers and event bus (`build_app`); services, engine, light and weather fakes; `FakeClaudeClient` and the wire fake.
- T31 starting values (dev): fuzzy threshold 85.0, fuzzy minimum length 4, pick list 4, roster line 95 characters (30 lines fit 3,000), 3 summary attempts, idle-session job every 600 s, summary cut at 1,200 characters, at most 5 suggestions per summary.
- T31 decisions: session state lives in the conversation's JSON `session` column (it exists in the schema); change notes are stored as `system` rows so replay stays byte-identical; the change note names only the changed dossier lines (fenced) plus the guarded advice, per Chat rule 4, and diffs against the session-start B, so a second change repeats the first note's lines.
- T31 live tests written, not run: three chat turns about $0.05, guard-checked turn about $0.015, router call about $0.005, turn plus summary about $0.02 (about $0.09).
- T31 follow-ups for T51: (1) the change note diffs raw lines, so a multi-line user note that changes partly can put an unfenced, escaped fragment into the system message; diff whole fenced entries instead; (2) add `images` to `layout.Turn` (T12 file) and drop the `ChatGateway._body` shim in `sessions.py`; (3) the live cache test asserts too little (record the 1 h write on turn 1 and reads above 0 later); (4) tune fuzzy matching on real names ("water" matches "Walter" at 90.9).

## T51

- Started after merging `main` (ai-005 accepted in d2970ca); ai scoped check green after the merge (592 passed).
- Image set: `PLAN.md` §13.7 makes a labelled image set's licence the owner's decision. The dev only researches candidates and records them in `tests/ai/reference/images/LICENCE.md`; no source adopted, no image committed, identification cases blocked until the owner decides. The rest of the reference set goes ahead.
- Includes the follow-ups collected from T12, T31 and T36 reviews: `Gateway.cancel_batch`; typed errors on `count_tokens` and `submit_batch`; `images` on `layout.Turn` and removal of the chat shim; fence-aware change-note diff; a stronger live chat cache test.

## T12 follow-up

- From the Chief's answers: ai-003 accepted (set `error_kind` `transport` / `malformed_response` in `gateway.py`, `diagnostics` back to cache data only); ai-002 items 2 and 3 accepted (use `finish_batch(order=...)` in the batch test); ai-001 declined (keep `routes.with_overrides`, do not wire it; T51 may add a keyword-only effort to its replay).
- Sent to the T12 dev in parallel with T25; the two touch disjoint files.
- Manifest: `src/plantnurse/ai/gateway.py`, `tests/ai/test_wire_failures.py`, `tests/ai/test_gateway_batch.py`, `tests/ai/test_gateway_calls.py`. Review PASS; scoped check 334 passed.
- Decision recorded: `anthropic.APITimeoutError` stays `unavailable`; a mid-stream `httpx2.ReadTimeout` records `transport`. Any other non-SDK failure records `malformed_response` (catch-all). T51 to decide whether Stats groups timeouts.
- Follow-up for T51: no test asserts the error kind on a failed batch item (`_read_entry`).

## Requests

| File | Need | State |
|---|---|---|
| `docs/requests/ai-001.md` | Settings fields for per-route model and effort overrides (at least `daily_decision` effort) | declined by the Chief: effort stays a code constant; keep `with_overrides` unwired |
| `docs/requests/ai-003.md` | `AiErrorKind` values `transport` and `malformed_response` | accepted (e368fbe); done in 23d23a8 |
| `docs/requests/ai-004.md` | Anchor `data/` in `.gitignore` so `ai/data/*.csv` is tracked and ships in the wheel (needed before release) | accepted (fb9750c); CSVs now tracked normally |
| `docs/requests/ai-005.md` | `ai-routes.md` wording: diagnose facts hash without `open_issues`; per-event dossier subscriber names | accepted (d2970ca) |
| `docs/requests/ai-002.md` | Shared fake Claude client: raw-body capture, `diagnostics`, ordered batch results | items 2 and 3 accepted (e368fbe), item 1 declined; done in 23d23a8 |

Checked and not needed: `ai/prompts/*.md` already ships in the wheel (hatchling includes it; verified with `uv build --wheel`).

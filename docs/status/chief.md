# Chief Lead status

Updated 2026-12-06.

## What may start

The foundation is done and tagged `foundation` (commit 6f69b57). **All five tracks may start**: core, light, ai, bot and web-ops (`PLAN.md` §13.3), each in its own worktree on `track/<name>`, created from the `foundation` tag as `KICKOFF.md` describes. The integration track (T42, then T52 and T53) is the Chief's and starts once the tracks deliver.

Before starting each task, a Track Lead merges `main` into its branch to pick up contract changes.

`make` needs `uv` on the PATH (`KICKOFF.md` prerequisites).

## Merges done

| Commit | Task | Review |
|---|---|---|
| 74ba567 | Contracts (`docs/contracts/**`) and the T02b/T02c/T02d split of the domain task | Chief |
| 351c7cc | T01 foundation: project, config, clock, events, container, supervisor, health, state, logging, db engine, backup, migrate, 0001_core | accept |
| 12bacd2 | T02 schema: 53 tables, 0002_schema, `domain` ids, enums, actor, errors, presets, limits, tables, canonical | accept |
| e1908d1 | Fix: canonical JSON normalises datetimes inside models | Chief |
| 6fa4ef9, a7e97f7 | T02c light, weather, render and art domain types; aware datetimes and signature tests | accept |
| c639735 | T02b services, events, engine, nudges and care-advisor domain types | accept |
| 6fbf01c, 9cb8d9f | T02d AI and bot-framework domain types; key, size and screen-ref fixes | accept |
| 0a6758c | T03 core fakes and conformance suites, canonical household, test conftest | accept, then fixes |
| 6f69b57 | T04 edge fakes and suites, recording Telegram transport, fake Claude client | accept after one round of changes |

The full `make check` passes on the `foundation` commit.

### Integration passes

| Date | Merged | Also | `make check` on `main` |
|---|---|---|---|
| 2026-12-03 | light T11 (0b2583f), web-ops T23 (265ab6a) | `plantnurse.web` added to `PACKAGES`; backup fix 9953961 for web-ops-001 | green |
| 2026-12-03 | core T10 (f38b3cb, a40d321), light T11 follow-up and T15 (f934833, 495b2ac), ai T12 (aabe826), bot T13 (51fb889), web-ops T41 (04e49bd, 7df0b27) | `plantnurse.services`, `plantnurse.ai`, `plantnurse.bot` added to `PACKAGES` (9207e34); `build_app` with the full list builds; eight requests answered (e368fbe) | green (2139 passed) |
| 2026-12-03 | light T20 (14c9c26), ai T21 (91153cc), web-ops T24 (bf9f4ef) and T23 test fix (ef332bc) | `plantnurse.weather` added to `PACKAGES` and `/data/` anchored in `.gitignore` (fb9750c); placement change c9600dc, which also edits the core track's `services/inventory/service.py` on `main` | green (2462 passed) |
| 2026-12-03 | core T14 (1fd105c), ai T12 follow-up (23d23a8), bot T22 (ad35f9c) | web-ops T33a held: its Lead merges it together with T33b; request changes a5bd92e (real `care_tasks` code changed on `main`) | green (2720 passed) |
| 2026-12-03 | ai T25 (41248e0), bot T26 (b6b911b) | web-ops T33a still held for T33b; light's T20 test follow-up (1c454db) not yet marked ready; ai-005 answered (d2970ca) | green (2915 passed) |
| 2026-12-03 | light T27 (1f81eaa) and T20 test follow-up (1c454db), ai T36 (6bc69b0), bot T13 follow-up for bot-002 and bot-003 (123cb7f) | web-ops T33a still held for T33b; light-003 answered (446c670) | green (3034 passed) |
| 2026-12-03 | core T30 (17ffc9e), light T43 (aa0f5ec), ai T31 (26761d6) | `plantnurse.engine` and `plantnurse.art` added to `PACKAGES`; web-ops T33a still held for T33b; light-004 answered (54b6723; real `art` code changed on `main`) | green (3405 passed; after the art change the dev's run had one timing flake, below) |
| 2026-12-03 | light T32 (b17e91e; light track complete), bot T44 (5e1b88f) | `plantnurse.render` added to `PACKAGES`; core's T30 test commit (30dc3ca) not yet marked ready; web-ops T33a still held for T33b; light-005 and bot-006 answered (c1f3a46) | green (3592 passed) |
| 2026-12-03 | core T30 test follow-up (30dc3ca) and T35 (35804a8), bot T40 (4aa5abc) | hashed operation ID form set to T40's (2bb00be); web-ops T33a still held for T33b | green (3774 passed) |
| 2026-12-03 | ai T51 (d09d167; ai track complete) | first full check failed: `ai/reference.py` read the system clock (`test_only_clock_py_reads_the_system_clock`); fixed on `main` with an injected clock (3b24fcc); web-ops T33a still held for T33b | green after the fix (3888 passed) |
| 2026-12-03 | nothing ready (core T34, T37 and bot T50 in progress; web-ops T33a held for T33b) | bot-007 and bot-008 answered (7855f39); core-002 put to the owner | not run: no merge; for 7855f39 ruff, mypy on `src/` and `tests/foundation`, `tests/domain`, `tests/bot` green (1088 passed) |
| 2026-12-04 | core T34 (2c26032) | `plantnurse.care` added to `PACKAGES`; core-003 answered (730872f; real `care_tasks` changed on `main`); core-002 still with the owner; web-ops T33a held for T33b | green (4038 passed) |
| 2026-12-04 | bot T50 (cd482ff; bot track complete) | bot-009 and core-004 answered, bot-006 hash form set to the code's (6cf35da); bot-007/008 decisions written into their files; web-ops T33a held for T33b | green (4114 passed) |
| 2026-12-04 | core T37 (503f3ec; core track complete) | core-004 decision written into its file; web-ops T33a held for T33b | green (4206 passed), but the check took 24.6 minutes (below) |
| 2026-12-04 | core T30 performance follow-up (5579a2e) | coverage checked once per morning run; web-ops T33a held for T33b | green (4211 passed; check 20.0 minutes, was 24.6) |
| 2026-12-04 | web-ops T24 follow-up (8f3ebdf, cherry-picked as 6860ca8 because `track/web` also holds T33a) | core-002 decided by the owner (d73ba5a); web-ops T33a held for T33b (resumed 14:25) | green (4214 passed; web 159) |
| 2026-12-04 | core core-002 follow-up (fb44e8c), light T43 live-test follow-up (a3996bc), ai request ai-006 | light-006 and ai-006 answered: live tests get the network under `--run-live` (d0a821f); web-ops fa8c31f and 8b240f8 not yet marked ready, T33a held for T33b | green (4224 passed; web 159) |
| 2026-12-04 | bot Chief follow-ups (f08e632), web-ops T33 (a1393aa T33a + 8a73a8a T33b), T23 fa8c31f, T24 8b240f8 (web-ops track complete) | web-ops-003 answer written into its file; ai `66af50e` held (no review) | green (4377 passed; web 261) |
| 2026-12-04 | core snapshot speed-up (640bc96), bot status doc | `read_scope`/`read_session` written into `services.md` §1 rule 8 (ea837b5); ai `66af50e` and `5eb6775` held (no review) | green (4385 passed; check 18.2 minutes, was 20) |
| 2026-12-04 | light live-test update (2448aa4, test and status only) | ai `66af50e`, `5eb6775`, `285fdce` still unreviewed, held | not run (live test file only); `make check-scope PKG=art` green |
| 2026-12-05 | ai live-run follow-ups (66af50e, 5eb6775, 285fdce; reviewed by the Chief's reviewer: PASS, ai scoped 761 passed) | conflict in `ai/reference.py` resolved (keeps `clock` and `image_dir`); `ai-routes.md` chat rule 4 says how turn 2 is checked; every track's tasks are on `main` | green (4440 passed; web 261) |

### Release phase (2026-12-05)

`main` and the `foundation` tag were pushed to origin at 5228096. After that, the end-to-end tasks and the release fixes:

| Commit | Task | Review |
|---|---|---|
| 6c8f611, 2691aca | T53b-2 `docs/ACCEPTANCE.md` | PASS |
| 07f0008 | T53b-1 `scripts/seed_demo.py` | PASS |
| b3a5cae | R1 deploy fixes (`.dockerignore` hides nested `.env`, profile script in the image, restore test) | PASS; container check 31 PASS |
| 39f7c58 | R2 bot: plan steps from `current_plan`, upgrade suggestion line and button | PASS |
| d6894bb, 72c25b3, faa3cdf | R3: a superseded watering is "advice changed" and offers "I already watered it" (`care-rules.md` §5 rule 3) | PASS |
| 07e8333 | T42 e2e harness and first integration test | PASS |
| cc164ad, 937eaf0 | T53a2 system scenarios N, O, Q, R, X, Y, Z | PASS |
| 3aedddf | R4 deterministic ordering of Today, triage and history | PASS |
| a60a91b, f6fa4e6 | R6, R6b: an upgrade suggestion is withdrawn by a later symptom or a "worse" answer | PASS |
| 46ba9c1, b8465d3 | R7, R7b: a date-guard refusal never escapes an AI route | PASS |
| 8ea789f, 089ae69 | R5, R5b: a removed member's pages stay stubbed; alert lines deduplicated; the shared-completion test accepts either winner | PASS |
| e6075b7 | T53a1 system scenarios A, E, F, G, H, L | PASS |
| 2120b0a | R8: one urgent alert per weather episode; a check done through its task re-dates and re-evaluates; undo leaves one open item | PASS after missing tests were added |
| d266f6e | pytest-xdist; `make check` on 16 workers | owner-approved |
| 43a5644, a19bf16 | T42b-f harness: restart, albums, sun cache, determinism (bus wake off), no real-time job budget, waiting-job wake, release on failure | PASS |
| 8139c97 | T52a care and nudge scenarios B, C, D, I, J, K and T52b M, P, S, T, U, V, W | PASS (both halves) |
| (this commit) | Final QA: R9 wall-clock tests marked `timing` and run alone by `make check`; R10 the first integration test asserts exactly one requested observation | Chief (diffs are one marker line per test and two assertions) |

**Full check at 8139c97:** green. Lint and mypy are clean (856 files), `pytest -n 16` gave 4604 passed and 3 skipped in 6 minutes 7 seconds, and the web check is green. **E2E at a19bf16:** `pytest tests/e2e -n 16` passed three times in a row, 84 passed each run, about 6 minutes 25 seconds each (PLAN §16 item 1). **Container and Nginx at b4090bb:** `deploy/verify_container.sh` gave 32 PASS (image builds, UID 10001, offline `/healthz` green, a killed loop exits non-zero and Docker restarts it, a second instance refuses the lock, backup, restore and doctor in the image, no secret in the image or logs), and `deploy/verify_nginx.sh` gave 8 PASS (§16 items 2 and 3). All §16 items are met locally. `main` was pushed to origin on 2026-12-06 with the owner's confirmation; deploying waits for the owner.

**Final QA (2026-12-06).** An independent release reviewer judged all 14 items of §16 MET. It read every named test against each sub-clause and ran the deploy, AI audit, reference and about 40 e2e tests. Its gaps and what was done:

- The full check at 0e43bd7 failed once: the heatmap five-second test measured 5.67 s under 16 workers. Fix R9: the five wall-clock tests carry the `timing` marker, and `make check` runs them alone in one process after the parallel pass. The limits are unchanged.
- §16 item 8 did not assert exactly one requested observation. Fix R10: both places now assert one watering-related item, and it holds.
- §16 item 10: the month and onboarding scenarios drop six jobs by default. Run with every job kept (`E2E_KEEP_JOBS=1`): 2 passed in 10 minutes 41 seconds.
- §16 item 9 says an old button after a watering logged elsewhere offers "I already watered it". The contract (`care-rules.md` §5 rule 3) offers "I watered it too" there, and "I already watered it" for changed advice. The e2e test asserts both, so only the PLAN wording is loose. The late result in item 9 is tested in direct mode; the batch path is covered by unit tests in `tests/ai/decisions/test_review.py`.
- §16 item 10 "exactly one note" is one quiet-week note per member.

**Full check after the final QA fixes:** green. Lint and mypy are clean (856 files). The parallel pass gave 4601 passed and 3 skipped in 6 minutes 21 seconds, and the timing pass 5 passed. The web check gave 261 passed.

### Post-release QA round (2026-12-06)

The owner asked for QA agents to hunt bugs and for fixes to be applied. Six read-only hunters (core, bot, ai, web-ops, light, foundation) reported 27 confirmed defects, each reproduced by a probe or traced in the code. The probes are in the session scratchpad. Every fix went through a dev agent and a reviewer, and the contracts were amended first where a rule was missing.

| Commit | Fix | Review |
|---|---|---|
| 6388f83 | W1 web: ids and revisions above what SQLite holds gave 500, now 422; `amount_ml` at most 100,000; Mini App dates of instants use the household zone, not the UTC day (`web-api.md` §7 rule 5, §8) | PASS |
| a1348e6 | F-B foundation: `httpx`, `httpx2`, `httpcore`, `anthropic` and `aiohttp` capped at WARNING (Open-Meteo URLs with coordinates and the typed city leaked at INFO, chat text and photos at DEBUG); migrations transactional per revision; restore creates directories 700 | PASS |
| 7561c7d | L1 light: a newline or control character in a name crashed every render; weather sync skipped every other 3-hour slot; heatmap rows never pruned; sun times on the wrong date in zones 12 h or more from UTC; room-map caption overlap (renderer `map-3`) | PASS |
| fa07bdd, ebfde4c | F-A foundation: the tick drains the outbox in the background with a 20 s foreground budget, so a slow AI subscriber no longer stalls jobs and the heartbeat; a 30 min hang guard per handler; a new or renamed subscriber no longer receives the whole event history (`subscriber_from:<name>` floors; ebfde4c fixed the run-time subscriber case that broke `test_durability`); blank secrets and a username with `@` refused | PASS (second round each) |
| ca355aa | A1 ai: intake and approximate care labelled in the diagnose, second-opinion and weekly-review inputs; a weekly review whose apply failed is repaired with no second call (`applied=False` until applied); `sanitise` keeps line breaks and bullets, and an empty answer is unavailable, stored with replay=False; one identify call per key; one ledger row per batch item | PASS (second round) |
| 4246785 | B1 bot: a stale setup state swallowed the admin's next text and sent it to the geocoder; the bot now leaves a group even if the notice fails; `working()` no longer aborts a nearly full screen; a photo download failure no longer leaves Add plant stuck | PASS |
| 07fbc32 | C2 care: undoing a pest answer takes back its effects (handled list, counts, rounds, successors, a `found_something` with no answer since, a protocol that ended on it); a `voided` subscriber | PASS (third round) |
| 9eb61f2 | C1 engine: a not-ready reading supersedes the ready-reading must-do (no escalation on a wet plant); an item already due is not re-dated, so its window and snooze limit hold; feed chores superseded while feed is held; recheck keys carry the decision ID; a narrowing window still re-dates | PASS (third round) |

**Chief ruling (C1).** The first integration test expected the watering to stay in Today after Anna's not-ready reading, and to be overdue the next day. Under `care-rules.md` §4 (the latest reading wins) and §10 (an item that no longer applies is superseded), that was the old bug. The test now asserts that the watering advice changes and the item goes. PLAN §16 item 8 still holds. In the two-person run, "I already watered it" on a superseded watering records origin `app` (§5.3).

**Contract amendments this round:** `web-api.md` §7 rule 5 and §8; `app.md` §5 rule 1, §9 rules 4 and 7, §10; `events.md` §1 rule 2 and the `care_protocol_started` row; `config.md` (secrets, username, `outbox_handler_timeout`); `domain.md` §8 (`subscriber_from:<name>`); `light-weather.md` Weather rule 5 and Light rule 16; `care-advisor.md` §9 subscribers.

**Known limits left open (not blocking):**
- ai: if `mark_applied` fails after a successful apply, the review can be recorded twice; an overtaken review row stays unapplied rather than superseded; the batch id lives in `ai_calls.diagnostics` (a column would be cleaner).
- care: completed pest protocols keep an `ended_by` marker, read on each sync; protocols stored before this round cannot have an ending answer undone; reactivation writes the row directly instead of through a `Store.reactivate`.
- bot: `chat/photos.py` fetch may lack the same guard (reviewer note, unconfirmed); a group whose leaveChat keeps failing retries on every join event.
- web: `RoomGeometryIn.windows` has no length cap (admin only); a non-member's 403s are not rate limited (as the contract says).
- light: room-map overlaps remain in extreme rooms (very thin, or 30 or more plants); `docs/status/light.md` still names `map-2`.
- foundation: a migration can no longer run a PRAGMA that needs to be outside a transaction; a subscriber added in a startup hook on a restarted database gets floor 0.
- engine: undoing a not-ready reading does not reopen the superseded must-do; the planner recreates a check instead.

**Full check after the QA round (9eb61f2):** green. Lint and mypy are clean (864 files). The parallel pass gave 4731 passed and 3 skipped in 8 minutes 21 seconds; the timing pass 5 passed; the web check 262 passed. The whole e2e suite also ran on the committed fixes before C1 and C2 (one failure, `test_durability`, fixed by ebfde4c) and is part of this full check. `main` was pushed with the owner's standing approval for pushes.

**Parallel tests.** The owner approved pytest-xdist on 2026-12-05 (MIT, test only). `make check` runs `pytest -n $(PYTEST_WORKERS) --dist worksteal -m 'not live and not timing'` (16 by default; `PYTEST_WORKERS=0` runs in one process), then the tests marked `timing` alone. A new test that asserts a wall-clock limit gets `@pytest.mark.timing`. A trial at the R5b commit ran 4536 tests in about 4.5 minutes, against 18 serially. Two e2e tests hung there because that commit lacked the harness restart fix.

**E2E time budget.** The briefs' "under 2 minutes per suite" is replaced by: no single e2e test over 5 minutes, and the suite runs under xdist. The longest are scenario I's onboarding (about 276 s at `-n 6`) and healthy month (about 218 s); watch them.

**Harness determinism.** The harness switches off the event bus's background wake, so events are dispatched only when the harness drains, in outbox order. This made the 30-day month's traffic identical across runs. A test that calls a service directly must `await h.settle()` before it expects subscribers to have run.

All are in `main` at the `foundation` tag, so tracks start with them.

| Change | Tracks affected |
|---|---|
| `domain.md` §9: pydantic models go through `model_dump(mode="python")`, so a datetime nested in a model is written in UTC with `Z` and a naive one is refused. | all that hash or cache DTOs (core, ai, light) |
| `README.md`: every `datetime` in a DTO code block is `pydantic.AwareDatetime`. | all |
| `engine.md` §6: `CompletionArrange` (`occurrence`, `resolve`) is part of the arrange hooks for `CareGuardConformance` and `EngineWindowsConformance`. | core (T30, T35) |
| `services.md` Care rule 1: `occurrence_id` on `log_care` is passed only by `Tasks.complete`, which resolves that occurrence itself. | core (T10), bot |
| `services.md` Notes: empty text is `ValidationFailed("text", "empty")`, over 2,000 characters `ValidationFailed("text", "too_long")`. | core (T10), bot |
| `services.md` Tasks rule 6: a snooze `until` not after today is `ValidationFailed("until", "not_after_today")`. | core (T10), bot |
| `bot-framework.md` BotRegistry rule 4: the post-finalize reason is `after_finalize`, matching §5 rule 1. | bot (T13) |
| `app.md` §9 rule 2: every directory inside a backup is mode 700; a file that disappears between listing and linking is skipped (${fixHash}). | web-ops (T41) |
| `app.md` data directory: the photo and art stores write their files with mode 600 (${fixHash}). | core (T10), light (T43) |
| `light-weather.md` §3.3 and package list: integration constants bump `INTEGRATION_VERSION`; `model_key()` in `light.integration.constants` joins `MODEL_VERSION`, `CONSTANTS_VERSION`, `INTEGRATION_VERSION` (e368fbe). | light |
| `ai-routes.md`: `AiErrorKind` gains `transport` and `malformed_response` (e368fbe). | ai |
| `ai-routes.md` §13: `FakeClaudeClient` `ok(..., diagnostics=None)` and `finish_batch(batch_id, order=...)` (e368fbe). | ai, and anyone using the fake |
| `bot-framework.md` §8.7, §12: with `TG_BUTTON_STYLES` on, an unavailable button is `disabled=DisabledButton()` with no callback (e368fbe). | bot |
| `bot-framework.md` §9.2 rule 2: leading-edge edit coalescing; ten edits in one window give at most two edits (e368fbe). | bot; e2e (T42, T52) must not count exactly one edit |
| `bot-framework.md` §16: `RecordingSession.pending_updates()`; the light fake's `arrange.plant` takes `plant_id` (e368fbe). | bot, and anyone using the fakes |
| `bot-framework.md`: `TodayAnnotationsEntry` lines are plain text; Today escapes them (e368fbe). | bot (T13, T40) |
| `services.md`: `PlacementInput.height_preset` may be None, which keeps the current height, preset and source; `placements(plant_id, since=)` follows the `room_placements` rule, oldest first (c9600dc). | core (Inventory, changed on `main`), web-ops, bot, light |
| `web-api.md` §10.9, §10.10: `PlacementIn.height_preset` and `OutdoorSpotIn.canopy_height_m` optional; None keeps the current height and source (c9600dc). | web-ops |
| `services.md` Tasks rule 4: an `observed` completion stores its answer in `payload["observed"]`; undo removes it (a5bd92e). | core (Tasks, changed on `main`; T34), bot, web-ops |
| `bot-framework.md` §11: admin onboarding progress in `fsm_state` destiny `onboarding` (a5bd92e). | bot |
| `web-api.md` §10.12: `PlantDetailOut.advice` is null for an archived plant (a5bd92e). | web-ops |
| Light fake: `FakeLightArrange.room(room_id=)` and `plant(height_source=)` (a5bd92e). | web-ops, bot |
| `ai-routes.md` §5: the `diagnose` `facts_hash` uses the dossier inputs hash without `open_issues`; dossier subscribers are `ai.dossier.<event_type>` (d2970ca). | ai |
| `light-weather.md` `LightArrange`: `room()` and `plant()` deliver no creation events; a real wiring stores `monthly_dli` as the plant's profile (446c670). | light |
| `art.md` rules 11, 12: results accepted by aspect ratio (1 %) and minimum size, resized to `ART_SIZES[kind]` as PNG unless already at size (54b6723). | light (art changed on `main`) |
| `render.md` rule 3: `LIBRARY_VERSIONS` = Pillow, FreeType, raqm (c1f3a46). | light (changed on `main`) |
| `bot-framework.md` §9.2: `TelegramOut.call(..., *, retry_after=True, timed=False)`; rule 8 and §13 rule 2 say how the nudge sink uses them (7855f39). | bot (T50 matches) |
| `bot-framework.md` §3, §8 rule 13: optional `Screen.on_open`, awaited once when `open` or `home` moves to a screen from another; default added to `domain/bot_framework.py` (7855f39). | bot (navigator, T50) |
| `events.md`: `resolved_occurrence_ids` on `occurrence_resolved` and `bulk_completed` for side-effect resolutions of a completion (730872f). | core (services changed on `main`; T37 planning may read it), bot (nudge handlers should read it) |
| `bot-framework.md` §5 rule 4 hash form `"tgh:" + sha256[:60]` (as the bot code); §9.6 slow renders; "Protocol: BotExtensions" card actions open with the target's params model; §16 rule 1 and `tests/fakes/telegram.py`: `sendRichMessage` stored as HTML (6cf35da). | bot |
| `nudges.md` §2 rule 2, §5 rules 1 and 4, §8: planning readiness is the engine's `completed:<D>` marker, not `all_covered` (6cf35da). | core (T37 matches) |
| `care-advisor.md` rules 6, 7 and `care-rules.md` §11.5: check-in answers in the health rules, owner decision (d73ba5a). | core (T34 code: "worse" blocks an upgrade) |
| `services.md` §1 rule 8: `plantnurse.services` exports `read_scope` and `read_session` (database helpers, no protocol) for the engine's snapshot reads (ea837b5). | core |
| `bot-framework.md` §5 rule 4: suffixed operation IDs for several writes on one message; past 64 characters `"tg:" + sha256[:40]` (c1f3a46, form amended 2bb00be). | bot (T40 matches) |
| `ai-routes.md` chat rule 4: turn 2 is checked only for a system-entry read and the write-share limit; from turn 3 every turn reads at least the previous turn's prefix (f661b08). | ai |
| `care-rules.md` §5 rule 3: a watering or refill occurrence the engine superseded counts as "advice changed"; the surface offers "I already watered it", a direct `Care.log_care` (d6894bb). | bot, web-ops |
| `care-advisor.md` §6 rule 6: an upgrade suggestion is withdrawn once a symptom is observed or recorded, or a check-in is answered `worse`, after its `suggested_at` (a60a91b, f6fa4e6). | core (care) |
| `ai-routes.md` rule 8: `dossier_text` logs a date-guard refusal and returns the stored dossier, or raises `NotAvailable`; `DateGuardViolation` never escapes (46ba9c1). | ai |
| `nudges.md` §8 rule 6: a page sent to a member since removed is never re-rendered (8ea789f). | bot |
| `care-advisor.md` §9 and §11, `nudges.md` key rule 5: one frost, heat or gust episode keeps its first key (`weather_episode:<plant_id>:<kind>`); `care-advisor.md` §2.2 rule 7, `engine.md` rule 8 and `events.md`: a reading recorded by completing a task arrives as `occurrence_resolved` with a reading `record_ref`, and the engine and care risks act on it (2120b0a). | core (care, engine) |

## Notes for tracks

- **web-ops:** `8f3ebdf` (T24 follow-up) is on `main` as `6860ca8`; git will see the same change when `track/web` merges. Your status lists web-ops-003 items 2 and 3 as open: they were decided in a5bd92e (row in "Requests" below: item 2 accepted, item 3 declined).

- **Conformance suites assert some details the contracts only imply** (T03): meter readings 1–3, 4–7 and 8–10 as dry, middle and wet; window row 4 as `max(3, round(0.2 * interval))`; delivery retry timing and quiet-hour release times. T30, T34 and T37: check these against your reading of the contract and file a request if one is wrong.
- **Extra arrange hooks** beyond the contracts: the AI arrange adds `actor("helper2")` and `ledger()`; the art and render arranges have their own hooks (T04). A real wiring must provide them.
- **The care-advisor fake models only part of the behaviour** (standing risks for the first four kinds, check wording, technique, pests, recovery, reports). `best_spot` is always `not_available` in the fake.
- **The JobRunner crash case** has no arrange hook; `FakeJobRunner.simulate_crash` exists on the fake only.
- **`RecordingSession`**: `getUpdates` ignores `offset`; `calls` grows with every empty poll, so filter `GetUpdates` in assertions; edits raise "message is not modified" like Telegram.
- **The BotRegistry suite** checks only `field="registry"` after finalize, not the reason code.
- **The bot registry fake** uses its own reason codes until the bot constants module exists (T13 owns it); `GROUP_NOTICE` is a literal in `tests/fakes/telegram.py` for the same reason.
- **`ScreenRef.params`** dumps subclass fields but loads as the base `ScreenParams`; store params separately, as the nav record does (T13).
- **`HealthTimelineInput.photos`** does not enforce `TIMELINE_MAX_PHOTOS`; T32's resolver must.
- **`PRICES`** keeps the contract's `claude-sonnet-5` fallback cache-read price of 0.20; T12 checks model IDs and prices against the `claude-api` skill before writing SDK code.
- **`Suggestion.payload`** is a plain union; if a payload gains an all-optional shape, set `extra="forbid"` on the payloads.
- **T52 brief**, scenario P now asserts the settings refusal (`evaluation_not_before_care_round`).

## Owner decisions needed before release

- **Reference images:** done by the owner 2026-12-04: 33 Wikimedia Commons files (18 genera) approved and the manifest adopted. The ai Lead downloads them to the git-ignored `data/reference_images/` and runs the live identification eval.
- **Live evaluation spend:** done 2026-12-04 with the owner's approval by the ai Lead: live tests 18 of 18, `run_live_pack.py` $0.39, `run_live_eval.py` $1.14 plus a $0.17 re-run. The `daily_decision` effort choice is in the ai status. Chief's pick (PLAN 9.7): `DAILY_DECISION_EFFORT` stays `low`. Both efforts scored 10 of 10 with no contradictions. The cost gap ($0.0058 against $0.0049 a call) comes from run order, and the guards make low effort safer. About $0.005 a call at 12 to 20 calls a day is about $2 to $3 a month for decisions. The authored reference recordings stay committed, because they pin the scorer, including its deliberate mistakes. The live runs stay git-ignored in `data/reference_runs/` as dated evidence.
- **Genus seed table review** (PLAN 14): done by the owner 2026-12-04: every row marked reviewed as it stands, with the five watering classes the live run flagged corrected first. Pl@ntNet stays off.
- **Bot profile photo:** `scripts/set_bot_profile.py` set the name, descriptions and commands live on 2026-12-04; run it again once an avatar is approved.
- **Meta art live check** (light-004): run by the owner 2026-12-04 ($0.01): the key works, and a 4:5 request returned 1408 × 1760, which the accept-and-resize rule (54b6723) now accepts. Portraits stay off until the owner turns art on.

## Open defects

- **ai track:** `docs/status/ai.md` line 93 still says the seed rows stay unreviewed; the later owner decision (all rows reviewed) supersedes it. Cosmetic.
- **e2e follow-ups (release phase):** the engine raises one alert per overdue occurrence on each evaluation, hidden at render only by R5's deduplication; a weather episode with a warm hour mid-night after midnight gets a second key (rare); the harness reads the private `ManualClock._sleepers`; scenario Z would like an `allow_notice_chat` harness option; standing instructions can be lost when the first `ensure` in `set_fields` refuses (very low risk); `CALIBRATING_MARK` in the bot is unused; a removed member who rejoins makes their stubbed pages eligible for re-render again (no "stubbed" marker).
- **core track:** the full check is down to about 18 minutes after the snapshot speed-up (640bc96: about 19 statements per plant snapshot, was about 48; `tests/engine/nudge_planning` 207 s, was 314). Further levers named by the core Lead, not done: `Household.time_zone` and `Inventory.plant` called outside any read scope in the T35 and T37 planners. Not blocking.

Chief-owned files, none blocking:

- T01: the minimal runner retries a failing nightly backup every tick (needs a retry gap); the outbox is never pruned and replay rescans it all; the supervisor takes the lock before logging is configured, so an unwritable `DATA_DIR` exits 1 unlogged; missing tests for `allowed_updates` after registration, a non-`getUpdates` 409 and a skipped local time; a `free_port` race in the subprocess tests.
- T02: no test asserts the required indexes by name; some plant-keyed tables (photo_attachments, notes, health_log, growth_entries) have no plant index (fine at household size); no `SpeciesKey` normaliser.
- The full `make check` takes about 18 minutes (4440 tests); see the core item above, and pytest warnings rose from 134 to 408 with this pass's merges; not yet looked into.
- `FakeInventory.place` does not carry over `canopy_width_m` when the input gives none; the real `Inventory.place` does.
- Tests: `tests/conftest.py` loads `plugin_edges` after import, so pytest warns it cannot rewrite its asserts.

## Requests

| Request | State |
|---|---|
| `docs/requests/web-ops-001.md` (backup gaps, `PLANTNURSE_TAG`) | answered (9953961); done in T41 |
| `docs/requests/light-001.md` (integration version) | accepted (e368fbe) |
| `docs/requests/ai-001.md` (effort override setting) | declined: effort is a code constant (`ai-routes.md` §3 rule 3); T51 may add a keyword-only effort to its replay |
| `docs/requests/ai-002.md` (fake Claude client) | items 2 and 3 accepted (e368fbe); item 1 declined |
| `docs/requests/ai-003.md` (error kinds) | accepted (e368fbe) |
| `docs/requests/bot-001.md` (DisabledButton) | accepted (e368fbe) |
| `docs/requests/bot-002.md` (leading-edge coalescing) | accepted (e368fbe); bot track changes `TelegramOut` |
| `docs/requests/bot-003.md` (fake test hooks) | accepted (e368fbe) |
| `docs/requests/bot-004.md` (annotation lines plain text) | accepted (e368fbe) |
| `docs/requests/light-002.md` (`placements` since) | accepted (c9600dc) |
| `docs/requests/ai-004.md` (`.gitignore` hides `ai/data`) | accepted (fb9750c); wheel checked |
| `docs/requests/web-ops-002.md` (keep an estimated height) | accepted (c9600dc); web-ops sends `height_preset` only when the member changed it |
| `docs/requests/core-001.md` (observed answer; brief wordings) | accepted, payload variant (a5bd92e); briefs aligned |
| `docs/requests/bot-005.md` (onboarding destiny) | accepted (a5bd92e) |
| `docs/requests/ai-005.md` (diagnose key, dossier subscriber names) | accepted (d2970ca) |
| `docs/requests/light-003.md` (Light suite vs contract) | accepted as contract statements (446c670) |
| `docs/requests/light-004.md` (Meta size is aspect only) | option (b) accepted (54b6723); live check not run (needs the owner's approval) |
| `docs/requests/light-005.md` (render key libraries) | accepted with FreeType and raqm (c1f3a46) |
| `docs/requests/bot-006.md` (suffixed operation IDs) | accepted (c1f3a46); hash form finally `tgh:` + 60 hex, as the bot code (6cf35da) |
| `docs/requests/bot-007.md` (call send rules) | accepted with T50's names `retry_after`, `timed` (7855f39); decision written into the file |
| `docs/requests/bot-008.md` (screen on-open hook) | accepted (7855f39); the navigator calls `on_open` per §8 rule 13; decision written into the file; navigator follow-up done (f08e632) |
| `docs/requests/core-002.md` (observed answers in the health rules) | owner decided 2026-12-04 (d73ba5a): stall clock as T34; a "worse" answer blocks an upgrade suggestion (done in fb44e8c) |
| `docs/requests/core-003.md` (side-effect resolutions of a completion) | accepted and widened to readings and bulk (730872f) |
| `docs/requests/bot-009.md` (rich sends in the fake; working state; card-action params) | accepted (6cf35da) |
| `docs/requests/core-004.md` (planning readiness wording) | accepted (6cf35da); decision written into the file |
| `docs/requests/light-006.md`, `docs/requests/ai-006.md` (live tests blocked by the network guard) | accepted (d0a821f) |
| `docs/requests/web-ops-003.md` | decided (a5bd92e): 1 accepted, `advice` null for archived plants; 2 accepted, light fake `room_id=` and `height_source=` (drop `mirror_into_light`); 3 declined, `value_error` with the field path stays. written into the file when `track/web` merged |


### Owner changes after deploy (2026-12-12)

The bot runs on the VPS (doctor 0 failed on 2026-12-10). `set_bot_profile.py` crashed on a real database (16a51b9, fixed and run). The owner then decided:

| Decision | Where |
|---|---|
| Add plant asks every fact right after the room, one screen each, with Skip and Finish later; skipped facts are asked later as before (A24 amended) | PLAN A24 and "Lazy facts"; ACCEPTANCE 5.6, 5.8 |
| Typed pot size ("18 x 16", or "30 x 20 x 25" for square pots as the equal-area width), new `plants.pot_height_cm` and `plant_height_cm` (migration 0003), plant width as canopy width | domain.md §5, §7; services.md Inventory rules 4, 9 |
| Watering amount from V = π·d²·h/4, shares × 1.2 / 1.0 / 0.8 by watering sensitivity (starting values) | care-advisor.md §3 rule 1, 2a; §10 |
| The dossier carries the pot's and the plant's sizes | ai-routes.md §6 |
| Identification shows Pl@ntNet's part ("Pl@ntNet agrees", "from Pl@ntNet", asked or did not answer) | ACCEPTANCE 5.8 |

Tasks S1 (core: models, migration, inventory, technique), S2 (bot: facts in Add plant, typed sizes, Pl@ntNet lines, card), S3 (web: Facts block), S4 (ai: dossier), S5 (core: fake create_plant parity, e2e) each passed review. Full check green: 4958 passed, 3 skipped; timing 5; web 264.

Left open: the e2e suite no longer taps a bark answer through the bot (S5 moved plant 1 to soil to check the volume rule; bark stays covered at service level); Back in the middle of the Add plant facts returns to a fresh Add plant screen (the plant is kept, facts asked later); the light model still uses the stand presets, not the plant's height. S6 (bot) added "📏 Height and size" to Edit for plants added before the change; review asked for the adder test, added.

### Owner choices for the next batch (2026-12-13)

The owner picked one option for each of fourteen ideas to make the bot more automatic, smarter about plant health and quieter. Not yet designed or built.

| # | Idea | Owner choice |
|---|---|---|
| 1 | A chore left untapped round after round | After 3 ignored rounds, ask once: keep it, halve how often, or stop this chore for this plant |
| 2 | One tap for a whole round | A "<room> done" button per room (no whole-round button) |
| 3 | Care-message time | Suggest a better time once, from when the member acts; the member accepts or not |
| 4 | Fewer care days | Auto-cluster: move flexible waterings (average, drought-tolerant) inside their safe windows so they share days |
| 5 | Weekly mode | One household setting: a Sunday plan, then only must-do items and urgent alerts |
| 6 | Vacation mode | Full: pre-trip watering, plants to move, at-risk list, and a temporary helper invite for the away dates |
| 7 | Indoor heat forecast | Silent: hot sunny days pull window plants' waterings a day earlier; a dull week stretches them |
| 8 | Hardware sensors | Keep out: A19 stays |
| 9 | Learned amount | From risks: "dries too fast" raises the plant's amount 15% per episode (at most 1.5x); "chronically wet" lowers it (at least 0.5x) |
| 10 | Outgrown pot | A "likely root-bound" risk on the card and a repot check placed in spring |
| 11 | Plant height in the light model | Use it: canopy height from the stand plus the plant height |
| 12 | Several plants in one room with symptoms within 2 weeks | One room-level message: the likely cause and one fix list |
| 13 | Monthly photo trend | At-risk plants only (stressed, critical or with an open risk); the owner accepts the vision spend |
| 14 | Seasons ahead | Both: stretch intervals 2 weeks before the dark months, and one spring wake-up round |

Follow-up choices (same day):

| # | Question | Owner choice |
|---|---|---|
| 15 | What a "<room> done" button covers | Waterings and chores in that room; checks still need their reading |
| 16 | Weekly plan day | Sunday, at the care-round time |
| 17 | Vacation sitter | A temporary helper invite for the away dates, removed automatically after |
| 18 | Hot day for pulling waterings earlier | Threshold from each plant's species profile |
| 19 | Telling the user about a tuned amount | A line on the plant card, such as "Amount tuned +15% (dries fast)" |
| 20 | When "likely root-bound" is raised | Plant height over 3 times the pot width |
| 21 | How the room pattern (12) is shown | On the plant cards and the Today screen only; no message (replaces "one room-level message" in 12) |
| 22 | Trend photo cadence (13) | By severity: weekly for critical, every 2 weeks for stressed, monthly for plants with an open risk |
| 23 | What starts the spring wake-up round | The end of the dark months for the location, from the weather data |
| 24 | Plain text such as "watered the kitchen plants" | Logs care at once with Undo for 10 minutes, no Confirm (conflicts with ai-routes.md §17 rule 17; to be settled before it is built) |
| 25 | Long-healthy plants | After 3 months healthy and on time: no checks, wider windows, chores less often; any symptom resets |
| 26 | Evening reminder | Keep as now |
| 27 | Build order | Health first (9 to 14), then the rest |

Health batch, built first (owner's order). Contracts amended first, marked "(owner decision 2026-12-13)": care-advisor.md (`outgrown_pot`, §2.3 room patterns, §3 rule 2b learned amount, §6 rules 5 and 5a photos, §10, §12 rule 12), engine.md (rest days from 14 days before the dark months; spring wake-up, at most 14 days after the growing start), light-weather.md §2.12 (`growing_start`, `is_rest_day`), services.md Inventory rule 5 (canopy height from the plant's height; `place` without a preset recomputes it), domain.md (risk kind, stand surface heights), care-rules.md §11.7, PLAN 8.6, ACCEPTANCE 7.7 and 7.12–7.17. The owner confirmed stressed plants get a photo every 2 weeks (was weekly).

| Task | Agent | Result |
|---|---|---|
| H1a care: learned amount, `outgrown_pot`, room patterns, photo cadence, risk photos | dev-core | PASS (care 231) |
| H1b engine: rest days, spring wake-up round | dev-core | PASS after the 14-day cap (engine 410) |
| H2 inventory: canopy height from plant height | dev-core | PASS (services 493) |
| H3 bot: amount note and shared-cause lines, photo wording, Diagnose after "Worse" | dev-bot | PASS (bot 659) |

The permission system refused dev agents' edits to `domain/**` and `tests/fakes/**` (Chief-only in CLAUDE.md), so the Chief made them: the risk kind, the two season helpers with tests, the `Technique` fields, `RoomPattern` and the protocol method, `FakeCareAdvisor` parity (learned amount, `outgrown_pot`, arranged room patterns) and conformance rule 12. The diagnose wire snapshots now list `outgrown_pot` (a diagnosis may notice it); one e2e assertion now looks for the new photo wording. Full check green: 5022 passed, 3 skipped; timing 5; web 264.

Left open (from the reviews): a risk photo opened before a plant turned stressed is not cancelled until it is healthy again, so it can sit beside the episode photo; a first critical photo can be created already overdue; the spring round also moves an open mid-season feed (only inside its 14-day window) and sets its marker even with no plants; plants whose height was entered earlier get the new canopy height at their next size or placement write; a Today pattern line whose plants are all archived shows "()"; no test for `cold_draught` as a room-pattern cause or for Weather-provided dark months in the spring round.

Not started (the noise batch, ideas 1–7 and 15–26): before building, #24 needs the owner to settle its conflict with ai-routes.md §17 rule 17 and the CLAUDE.md Actors rule (an AI parse writing care without a member's confirmation); #18 needs a heat-tolerance field in the species profile, which changes the species route; #7 must exempt drought-tolerant plants ("never early").

### QA round (2026-12-13)

The owner asked for QA agents to find bugs and issues (find only; fixes to be decided). Six read-only hunters (care and engine, services and database, bot, AI, web and ops, noise simulation) looked at 19ec196..623d167. The Chief re-ran the key probes; they reproduce. Probes are in the session scratchpad under `qa-<area>/`. The tree stayed clean.

| # | Severity | Finding | Where | Status |
|---|---|---|---|---|
| Q1 | high | `outgrown_pot` has no label: the card image fails (KeyError, image skipped) and the Health report screen crashes for a month that holds it | `render/theme.py` RISK_LABEL, `bot/insights/health_report.py` RISK_WORD | confirmed |
| Q2 | medium | The spring round pulls the next feed forward: a plant fed 1–3 days before the growing start is fed again on it (10 of 11 plants in the simulation) | `engine/care_windows/planner.py` spring_wake_up | confirmed |
| Q3 | medium | Ignored progress photo requests pile up: 4–5 open requests for one plant, all listed in each care message (older code did the same) | `care/recovery.py` _progress_photo | confirmed |
| Q4 | medium | A diagnosis-noticed `outgrown_pot` on a plant with no height never closes, even after a repot; the amount stays capped at 1.0. The diagnose prompt does not list the kind although the schema allows it | `care/risks.py` evaluate, `ai/prompts/diagnose_v1.md` | confirmed |
| Q5 | medium | Add plant result screen: Done and Back reopen the last fact question; its "Not now" can turn an answered fact into skipped | `bot/plants/lazy.py` end_add, `bot/ui/nav.py` | confirmed |
| Q6 | medium | Skip or "I don't know" on a later screen of a fact discards earlier answers of that fact (typed pot size, spot distance) | `bot/plants/lazy.py` answer, _settle | confirmed |
| Q7 | medium | Edit, Height and size: "Not now" or "I don't know" on the stand turns an answered height fact into skipped or unknown, so it is asked again | `bot/plants/lazy.py`, `services/inventory/service.py` set_fact_state | confirmed |
| Q8 | medium | Snooze on a future-dated item (the spring repot fix) pulls it earlier: earliest_on becomes tomorrow | `services/care_tasks/tasks.py` snooze, `web/screen_models.py` snooze_to, bot snooze_row | confirmed |
| Q9 | medium | A member who does every listed chore rotates about weekly and does humidity care about every 4 days; care messages reach 29–32 items and 4–5 pages | care-rules §6 rows 11–12, §7.2 | confirmed (design; noise batch) |
| Q10 | low | A repeat diagnosis re-opens `outgrown_pot` right after a repot (noticed risks ignore holds; same hole for dismissals) | `care/risks.py` open_noticed | confirmed |
| Q11 | low | Risk photos are created up to 29 days overdue (first run after deploy, re-anchoring) | `care/recovery.py` risk_photos | confirmed |
| Q12 | low | A late repeat tap on an earlier fact question hijacks the Add loop; a stale Skip turns an answered fact into skipped | `bot/plants/lazy.py` live_flow, IqCb has no token | confirmed |
| Q13 | low | Typed sizes have no plausibility check: "1.5" (metres) is 1.5 cm, "1,000" is 1 cm | `bot/plants/sizes.py` | confirmed |
| Q14 | low | Diagnose from a "Worse" sheet, and Triage generally, opens for an archived plant (could spend a diagnosis) | `bot/nudges/sheets.py`, `bot/plants/triage.py` | confirmed |
| Q15 | low | Add plant asks the window distance in a room with no window; in a multi-window room the spot is accepted but no position stored | `bot/plants/lazy.py` _apply, _window_for | partly confirmed |
| Q16 | low | Overdue must-do waterings of healthy plants bring a care message and an evening reminder every day with no back-off | care-rules §7.5 | confirmed |
| Q17 | low | Optional photo requests and risk fixes make a care day on their latest day | `engine/care_windows/care_days.py` | traced (design) |
| Q18 | low | All first feeds land on the growing start; skipped intake questions return in batches of 7–11 | `planner.py` feed month gate, ensure_intake | confirmed |
| Q19 | low | "Pl@ntNet agrees" for a 2% hit; Pl@ntNet-only scores ranked with Claude confidences | `ai/identify.py` merge_plantnet | confirmed |
| Q20 | low | Rest-day boundary: the due date jumps 4 days at the 14-day lead point; risk triggers keep the old date | `engine/estimator/service.py` _season | confirmed |
| Q21 | low | The drainage-unknown note scales up with the learned factor, though a no-drainage pot is capped at 1.0 | `care/technique.py` (as written in §3 rule 2b) | traced |
| Q22 | low | Clearing the plant height leaves the derived canopy; a later size word keeps a stale typed diameter | `services/inventory/service.py` | confirmed |
| Q23 | low | The Add plant height answer writes two placements (set_height, then update_facts) | `bot/plants/lazy.py` _apply | traced |
| Q24 | low | Mini App rounds sizes to one decimal, hides a pot height without a diameter, and lists plant height last | `webapp/src/screens/plant/PlantDetail.tsx` | traced |
| Q25 | low | RUNBOOK §8 rollback step 2 can mislead after migration 0003 (old pre-migrate folders; the lighter rollback cannot start an old image) | `docs/RUNBOOK.md` | traced |
| Q26 | low | `technique_for` reads every care entry of the plant on each call; `spring_wake_up` runs unguarded first in reconcile, so one plant's error blocks planning for all | `care/technique.py`, `planner.py` | traced |
| Q27 | low | `FakeInventory.update_facts` writes an event on a no-op, unlike the real service (older) | `tests/fakes/services.py` | confirmed |
| Q28 | low | A slow Pl@ntNet can hold the identify lock well past 20 s (per-phase timeout) | `ai/plantnet.py` | traced |

Checked and fine (highlights): the care-message rules held over 61 simulated days with two members (at most one care message a day, none on non-care days, reminders and quiet hours correct across DST); the AI amount clamp uses the tuned range; migration 0003 up and down kept every row; restore of a 0002 backup migrates; size validation refuses 0, negatives, NaN and infinity; escaping and callback sizes of the new lines; Pl@ntNet gating and logging.

### QA fix round (2026-12-13)

Owner: "fix all". Q1 shipped first as a hotfix (68d80f3), with exhaustiveness tests for both risk-kind tables. The rest was fixed in one round, briefs F1–F9, each reviewed PASS (F8, docs only, checked by the Chief).

Owner decisions taken for this round (AskUserQuestion, 2026-12-13):
- Q9: a chore done early counts its next one from the due day (never shortens the interval).
- Q16: a healthy plant's ignored must-do item makes a care day on its latest day, the two days after, then every third day; its evening reminder only on its latest day. Stressed and critical plants unchanged.
- Q17: risk photos and risk fixes ride along; they never make a care day alone.
- Q18: at most 2 intake questions due per day across the household.

Chief defaults (no owner question needed):
- Q13: a comma with exactly 3 digits ("1,000") is refused with a hint; a plant height under 5 cm or a pot width under 4 cm asks to confirm.
- Q20: the current estimate takes the season from the cycle's start day, as `cycle_estimates` does.
- Q4/Q10: `outgrown_pot` is measured only and never opened from a diagnosis (no prompt change, no snapshot change); a diagnosis never reopens a held kind.
- Q6: a skipped spot side is stored as `centre` (the middle of the window) as the position estimate.
- Q26: the `Care.entries` kind filter was skipped (a protocol change for a low item); the spring round is isolated per plant instead.

Contracts amended (marked "QA round"): care-rules §7 rules 1, 4, 5 and the recurrence row; care-advisor §2.1 outgrown_pot, §2.2 rule 4, §3 rule 2b, §6 rule 5b; engine rule 7, Spring wake-up, windows rule 5, the care_days signature; services Inventory rules 4, 5, 8 and Tasks rule 6; ai-routes Identification rule 3 and the candidates comment. ACCEPTANCE 7.18 added.

Chief-only edits: fake care advisor (diagnosis skips outgrown_pot and held kinds; drainage note min(a, 1.0)); fake engine (care-day back-off and ride-along; snooze_limit None before the window opens) with two conformance expectations updated and one case added; domain/ai.py comment.

Left open: the intake spread relies on callers going in plant-ID order (event-driven creation for one plant takes the first day with room); TriReadCb/TriSymCb have no archived check (stale buttons only, no AI call); a room with no window shows the spot question in Edit with only "I don't know" and "Not now".

### Final QA round (2026-12-13 to 14)

**Summary.** Every finding is fixed except three:
- N2 is not fixed. Ignored chores and intake questions never lapse; that is feature work under owner choice 1.
- C4 and N3 are unchanged on purpose.

Tested and pushed as 45f7533: full check green with 5161 passed and 3 skipped; timing 5 passed; web 266 passed. Deploy 45f7533 to the VPS. If the VPS still runs 623d167, it has the Q1 crash: the card image and the Health report fail for a plant with `outgrown_pot`. 68d80f3 and later fix it.

**Defaults the Chief chose while the owner was away (please confirm or change).** The contracts mark each one "owner decision ... final QA round":
- A dismissal of a risk noticed by a diagnosis holds for 90 days.
- Setup (intake) questions ride along: they never bring a care message by themselves.
- A Pl@ntNet-only species pick stores no confidence and shows no "% sure".
- Edit hides "I don't know" on the first screen of a fact that is already answered.
- A skipped spot side is stored as `centre`.

**Intake starvation.** The 2-per-message cap always picks the earliest due questions, so two unanswered questions keep both slots and the others never show. Owner choice 1 covers chores, not this case. It needs its own choice, for example a lifetime for setup questions or rotation.

**Noise probe after the fixes.** The hunter's 60-day autumn run (11 plants, Pothos and AloeBig ignored) was re-run:
- Before: care messages on 59 of 60 days, 39 of them caused only by the ignored plants.
- After: care messages on 52 of 60 days, 7 of them caused only by the ignored plants. 14 days came only from the stressed fern, which is messaged daily by design.
- Messages still average 19 items, with a maximum of 27, because the stale items ride along in every message. That is N2.

The owner asked for one more QA round with every finding fixed, then a shutdown of the PC. Six read-only hunters (care, engine, services, bot, ai/web/ops, noise over 45–60 simulated days) checked 333011f. Findings went to briefs G1–G7, and each passed review (G5, G6 and G7 are small and the Chief checked their diffs). The Chief re-ran the hunters' care and engine probes after the fixes and read their output.

Fixed:
- **Engine (G1).** E1/N1, medium: the reminder back-off was per item, so 3 or more ignored items made every day a care day. Stale items of healthy plants now share one phase, and one item still gives L, L+1, L+2, L+5, L+8. E2: ride-along items are never in an evening reminder. E3: intake questions ride along, at most 2 per care message. E4: an item created already overdue starts on its creation day. E5: no snooze before the window opens, in any state. E6: a spring retry skips plants already woken.
- **Care (G2).** C1, medium: a dismissed diagnosis-noticed risk reopened after any evaluation; it now holds 90 days. C2: a risk photo is cancelled when its risk closes during an episode. C3: conformance cases for Q4, Q10, Q21 and C1, `risks_noticed` in the arrange protocol, and fake parity.
- **Services (G3).** S1: fake intake-question resolution now matches the real service. S2: the fact-state downgrade guard moved into `set_fact`, so `Tasks.complete(not_now)` is covered. S3: a snoozed item cannot be re-snoozed earlier. S5: a conformance case for the intake exception. Also `next_missing_fact` fake parity: an asked row counts as missing.
- **Bot (G4).** B1, medium: a leftover Add plant flow no longer takes over a later Edit or card question. B2: confirm a typed stand height and plant width under 5 cm. B3: a pending confirm accepts only Yes and Type again. B4: a returning height question asks only the stand when the plant height is known. B5: Edit hides "I don't know" for an answered fact. The 🌱 Add plant button on the result screen now works. One "Not now" puts off a task height question. Archived guards were added on the remaining triage callbacks. A test now covers the snooze not_open_yet refusal. W1: a Pl@ntNet-only pick stores no confidence. A photo sent for a superseded request now answers the plant's open request. The flaky card test was hardened.
- **Mini App (G5).** `not_open_yet` has a message.
- **AI (G6).** The 20 s Pl@ntNet bound covers the slot wait too.
- **Runbook (G7).** §8 step 2's listing shows the reason, the timing wording was fixed, and it prints a clear line when no folder exists.

Not defects:
- C4: a backdated repot closes `outgrown_pot` when it was recorded after the risk opened, as the contract says.
- N3: first feeds share the growing-start day. That fits owner choice 4, which clusters care to make fewer care days.
- Edit "Not now" on a later screen saves nothing, as brief F5 says.

Deferred (needs the noise batch, not a bug fix):
- N2: ignored chores and intake questions never lapse, so they ride in every care message that goes out, and the 2-question cap keeps showing the same unanswered questions. Owner choice 1 already specifies the remedy: after 3 ignored rounds, ask keep, halve or stop. Choice 25 covers long-healthy plants. Build them with the noise batch.

Contracts amended (marked "final QA round"): care-rules §7 rules 1, 4 and 5; engine windows rule 5, Spring wake-up retry and the care_days signature; services Inventory rule 8 (`asked` rows and the guard on every write) and Tasks rule 6; care-advisor §2.2 rule 6; ai-routes Identification rule 3; bot-framework §8 rule 13 (`reopen_arrives`, on_open for redirect targets).

**Next for the owner.** Update the VPS: no migration since 0003. In `/opt/plantnurse`, follow RUNBOOK §7 steps 1–6: backup, tag previous, `git pull`, `docker compose build`, `docker compose up -d`, then healthz and doctor. Then walk ACCEPTANCE 7.18. Still open from before: LICENSE, off-site backup (RUNBOOK §9), the noise batch (#24 needs the Actors decision first).

### QA round 3 (2026-12-14)

The owner asked to fix everything left open and then run another QA round.

Owner choices (AskUserQuestion, 2026-12-14; every one was the recommended option):
- **Ignored chores (N2, owner choice 1).** After 3 untouched care messages a chore lapses: it moves a full interval later and nothing is recorded as done. The first lapse for a plant and chore asks once: Keep, Half as often, or Stop for this plant. No answer means Keep.
- **Others.** Setup questions are withdrawn after 3 messages and asked again 2 weeks later, so other questions get their turn; this also fixes the intake starvation. Risk fixes move 30 days later. Risk photos are withdrawn until next month.
- **Undo.** A plant card line ("Chores changed: …") and Edit → Chores to set each chore back to normal.
- **Spring feeds (N3).** Keep them together on one day.

Silence on the five earlier defaults (90-day hold, setup questions riding along, no % for a Pl@ntNet-only pick, Edit hiding "I don't know", skipped side stored as centre) is taken as confirmation.

Noise baseline on 7660bc5, re-run from the recovered probe (`qa2-noise/probe.py` from the hunter's transcript; 60 autumn days, Pothos and AloeBig ignored): care messages on 52 of 60 days, 7 caused only by the ignored plants, 19.2 items per message on average, 27 at most.

Tasks: K1 care and services leftovers (C4 by `happened_at` local date, fake purge, room-pattern tests, `technique_for` reads narrowed, `_answer_facts` guard, fake size-validation parity) — PASS. K2 bot leftovers (photo wording, no Spot in Edit without a window, card "Not now" on Height, Cancel on typed screens checked, no "()" pattern line) — PASS. L1 engine lapse, cadence questions and `set_chore_cadence`; L2 bot cadence questions, card line and Edit → Chores.

Noise after L1 and L2 (same probe and scenario): care messages on 51 of 60 days, 9.7 items per message on average (was 19.2), 21 at most (was 27). Days caused only by the ignored plants went from 7 to 11: on each of them the only must-do item is an ignored plant's watering, which never lapses by owner decision; their chores, questions and risk fixes now lapse and leave the messages.

Domain (Chief): `ChoreCadence` enum, `NudgeStore.released_care_messages` (and the fake), `CadenceQuestion` and `CareMessageContent.cadence_questions`, `Engine` and `CareWindowsPart` methods `chore_cadences` and `set_chore_cadence`, minimal `FakeEngine` methods. Contracts: care-rules §7 rule 11, engine §1 rule 13 and the protocol, nudges content and §7 rule 9, domain enum table, care-advisor §2.1 (C4), ACCEPTANCE 7.19.

**Do not deploy 369d378 by itself** (superseded: deploy the QA round 3 fix commit that follows it). QA round 3 found that its first planning on a household with message history counts up to 90 days of stored care messages as ignored rounds. Every chore lapses at once (repot checks move a year), 36 to 44 cadence questions overflow the care-message keyboard (100 buttons), the delivery fails for both members and the questions are marked asked. The fix round after 369d378 must land before any VPS update.

### QA round 3 hunt (2026-12-14 to 15)

Six hunters, one per seam: fake vs real, bot flows on real services, navigation, engine, noise, documents. Probes and outputs are in the session scratchpad under `qa3/h1` to `qa3/h6` (not durable; the fix briefs ask for the decisive ones to be ported into repo tests).

Clear bugs, fixed in N1 (bot), N2 (care and services) and N3 (engine):
- **Deploy burst and lost questions** (crash, data loss; found by three hunters): the lapse counted stored history, and cadence questions had no cap, so one message could carry 36–44 questions, go over 100 buttons, fail for every member and still mark them asked. Fixed by a cut-over day (`lapse_since`), counting only messages with a `sent` delivery, at most 2 questions per message, and bot paging that never builds an unsendable page.
- **Wrong plant purged** (data loss): an Edit step survived Back and showed on another plant's Edit screen.
- **Watering done through a task not re-evaluated**: the stale morning decision made a new "water today" item and an evening reminder (11 of 41 evening reminders in 120 simulated days).
- Lapsed feeds re-dated into months without feeding; chores resolved as a side effect restarting as first chores; a repeated resume key; Upcoming ignoring carried items; undo reopening an occurrence of an archived plant; Back stuck on a dead stack entry; the Today setup-question redirect; stale setup-question items; the helper's first card open; the "waiting for check the soil" grammar; the doubled "(estimate)"; "already handled" for a cancelled item; the cadence-answer race; a purged plant's answer showing on the next plant with its ID; fake parity (atomicity, not_for_fact, helper fields, Household validation, outgrown_pot after an undone repot, next_chore applicability, Upcoming cap and lapse, canonical profile source); documents (package_state keys, the delegation list, rule 13 wording, bot-framework method blocks, PLAN recurrence, ACCEPTANCE order).

Defaults built on 2026-12-15 while the owner was away (asked 2026-12-14 22:00, no answer in 2 hours), each the recommended option; the owner confirmed all six on 2026-12-15:
1. A care message counts toward a lapse only on or after the item's due day (not from its window start).
2. The new-to-home pest watch lapses like a chore and ends when the new-to-home risk closes.
3. Seasonal advice rides along (never makes a care day by itself) and is withdrawn after 3 messages.
4. Back to normal from half moves the open chore back by the extra interval.
5. An archived plant's card shows no Log care and no Ask.
6. A helper gets a Chores button on the card to undo a chore they stopped.

Open product choices, asked on 2026-12-15 (answers below the list):
- A stressed plant's ride-along items and episode photos become urgent alerts after two days (nudges §7 rule 3 escalates any open item).
- Humidity care comes weekly in the heating season even for drought-tolerant plants (snake plant, aloe).
- Every page of a care message is its own notifying Telegram message; later pages could be sent silently.
- A household that does everything on time still gets care messages on 40 of 60 days: an estimator watering exists only from its due day, so neighbouring due dates are never combined.
- The first care message after setup lists every chore of every plant (53 items for 11 plants).
- A holiday uses up the one-time cadence questions (no vacation mode).

Owner answers (2026-12-15), built in P1 (engine) and P2 (bot) unless said otherwise:
1. Urgent alerts: photo requests (risk and episode photos), risk fixes, intake questions and seasonal advice never become urgent alerts. Chores and every other item of a stressed or critical plant still escalate after two days.
2. Humidity care: "humidity lovers, and the ones that should also be humidified for not to cause issues". The Chief's reading: humidity care goes to plants whose species profile's humidity need is medium or high, never to low-need plants (succulents, snake plant, aloe). A low-need plant's open humidity care item is superseded at the next planning. `humidity_need` joined `EvaluationState` and is left out of the input hash, so the update re-runs no decision.
3. Pages after the first page of a care message are sent silently.
4. Combining neighbouring care days: design first, shown to the owner before anything is built. Proposal: `docs/proposals/combine-care-days.md` (not a contract).
5. The first care message after setup stays as it is (not built).
6. Holiday: no holiday mode. A cadence question delivered but never answered is asked again the next time that chore lapses; any answer, Keep included, is final (`cadence_chosen`).

Owner decisions, 2026-12-15 evening:
- **VPS build:** the VPS still runs the first deployed release, so 369d378 never ran there. The owner's screenshot (seven items for one plant) and the "answered many questions, error, same questions again" report come from that build.
- **Per-plant cap** (owner): a plant shows at most 3 items in a care message or evening reminder, most important first; the rest sit behind one "More for <plant>" button (`nudges.md` §3 rule 11). The Chief's default, to report: an item behind More does not count as shown for the lapse rule. The cap also bounds the first message after setup, which otherwise stays as it is.
- **Combined care days** (owner): built as `docs/proposals/combine-care-days.md` proposes, with choice 2(b): early items only in care messages.
- **Go, dropped the same evening** (owner): first decided (spec, then the Telegram bot layer in Go), then dropped after the tap timing (`/tmp/claude-1000/s/757701967501/scratchpad/qa4/timing/`). Bot code is 3–19 ms of a tap; the wait is the Python core (`guarded_advice` 58 ms per call, every care-message item rendered twice, one database thread hop per statement), Telegram round trips and a 1 s wait when one tap edits the same message twice. A Go bot would save about 15 ms a tap and add a hop per core call. The bot stays Python; a speed round fixes the measured hot spots.
- **Test bot** (owner): live tests use a second Telegram bot whose token the owner keeps in `.env.gotest` (gitignored, mode 600; the Chief never opens it, only loads it into the app's environment). AI is off in those runs (a dummy Anthropic key, so no cost), and the household starts from the demo seed.

Results of the fix round (2026-12-15): N1 bot, N2 care and services, N3 engine all PASS on review, with follow-ups done; a new end-to-end test (`tests/e2e/test_qa3_lapse_flow.py`, not separately reviewed) runs the real engine, services and bot sink for 8 days after an upgrade: every care message is delivered to both members, no message carries more than 2 cadence questions, every page stays within 4,096 units and 100 buttons, and answers given through the bot reach the engine and the card. Its 30-day stored history does not by itself prove the cut-over (moving the cut-over into the past still passes it); the unit test `test_the_first_planning_after_the_upgrade_lapses_nothing` and the N3 review cover that. Full check green: 5306 passed, 3 skipped; web 266.

Noise after the fixes (same probe and scenario as before): care messages on 49 of 60 days, 11.6 items per message on average (19.2 before round 3; the 9.7 measured on 369d378 was partly chores lapsing before they were due), 21 at most; 9 days caused only by the ignored plants' waterings, which never lapse. Known: a household that ignores many chores at once drains its cadence questions at 2 per message, so they can take one or two weeks to all be asked.

QA round 6 (2026-12-16): 100 finders (the 50 areas of round 5 plus 50 new ones, many on the two languages), then independent verifiers in batches. 88 findings, 82 after merging; 49 confirmed, 30 refuted, 3 unclear.
- Confirmed, by package: bot 29 (insights 10, nudges 7, plants 5, core 7), engine 7, ai 4, services 3, webapp 2, scripts 1, and Chief 3 (fixed: a blank or whitespace-only META or PLANTNET key counts as unset; `PUBLIC_BASE_URL` must be https with a host; a backup whose photo or art file is removed between the database snapshot and the file links starts again once, because the snapshot may still name the file).
- Chief rulings and contract changes: `StatusSource.suggestion` (an accepted upgrade suggestion is stored in English and shown through `Translations.show`, domain.md, i18n.md); `Engine.cadence_answered` (a Keep given on the Chores screen also answers the cadence question, engine.md); `NextAction.medium` (a bark plant's check names the bark on the card, render.md); `snooze` keeps the window before the snooze in `payload.pre_snooze` and undo restores it (services.md); `ensure_admin` writes one `member_updated` per admin it demotes (services.md, events.md); the input hash uses the review's unaged trend (engine.md); an archived card shows no Second opinion (bot-framework.md); an expired, unconfirmed claim is never taken over by another member (fake and suite now agree); the summary prompt says English (`summarise_v2.md`).
- Full check green (2026-12-16, after QA round 6): 5910 passed, 3 skipped; timing 5; web 300.
- Fix briefs: `docs/briefs/Q6-*.md`, one per owning package, plus `Q6-bark.md` (a bark plant's check never says soil, across bot, nudges, render and care).
- Unclear, recorded and not fixed: the first diagnosis card of a Ukrainian member is English until its translation lands and is not redrawn (best effort, i18n.md); two identical pest follow-ups can fall on the same day (both are in the contracts); "Symptom gone" leaves sibling check items of the same diagnosis open (contract silent; owner question if it matters).
- Accepted: `NextAction` gained `medium`, so every cached plant card with a next action gets a new cache key and is drawn again once (local, no cost); this is the one exception to i18n.md's "English keys stay as they were".
- Recorded, not fixed: the nudge "a soil check" waiting line (`waiting.check`, bot/ui) and the soil walk, which is room-level, still say soil for a bark plant; care's risk and technique prose says soil for every medium. A stale "Undone." notice can no longer sit above a closed More list, but other page notices stay until the next tap on that page. Startup sends the English command and menu-button reset to every English member on every boot (two calls per member).

QA round 7 (2026-12-16 to 17): 500 Haiku finders (100 areas, each under 5 lenses; about 50 at a time), then independent Sonnet verifiers in batches; 538 agents in all. 380 findings, 260 after merging; 100 confirmed (1 high, 17 medium, 82 low), 156 refuted (26 of them duplicates), 4 unclear; about 90 distinct defects once duplicates by root cause were joined.
- Confirmed, by fix group: bot 52 (plants 12, insights 12, core 11, nudges 8 + 9), web 11, ai 10, engine 12 (care windows and job runner 6, guards 6), care 4, services 3, sun 2, and Chief 6 (fixed: the database, migrations, backup and doctor open a data directory whose path holds `#`, `?` or `%`, through `URL.create` and `sqlite_ro_uri`; a backup skips and a restore ignores leftover `.tmp` files; a manifest that is not a JSON object is treated as absent; a window length too large for millimetres fails validation instead of overflowing).
- Chief rulings and contract changes: a frost alert after a plant's earlier episode was closed gets the key `<alert.key>.2`, `.3` and so on, a dot because `#` is not allowed in an urgent-alert key (care-advisor.md §9, §11); `can_claim` is true when no other member holds a claim, and an expired, unconfirmed claim can be renewed by its claimant (web-api.md §11 rule 6); the web refuses a helper with 403 before validation (web-api.md §12.3 rule 3); light rounds half to even as Python does, `duplicate_window` is a reason, and a non-finite canopy height is `out_of_range` (light-weather.md §2.11); `photo_compare` evidence and retake hint are cut at 600 characters at a word (ai-routes.md §10); translation attempts: an outage costs none, a batch retried text by text costs a text at most one (i18n.md §5 rule 4); care queues the English it stores in a task payload for translation when it creates the task, and queues the open tasks' texts when a member switches to Ukrainian (i18n.md §5 rule 5).
- Also decided: a restricted (stressed, critical or dormant) clay-pebble plant gets no separate feed ("nutrients come only with a refill, diluted"), but care-rules.md §4 rule 8(a) still gives a half feed for a nutrient-deficiency diagnosis with sound roots; a clay-pebble plant's check says "reservoir" on the card, the triage card, the nudge sheet and the stale notice; English stats lose the thousands separator (i18n.md §2 rule 5 says none); Help shows the art disclosure (art.md §6). The bot imports `plantnurse.ai.html.sanitise` for chat drafts (accepted; a shared sanitiser would be cleaner).
- Full check green (2026-12-17, after QA round 7): 6065 passed, 3 skipped; timing 5; web 308.
- Fix briefs: `docs/briefs/Q7-*.md`, one per fix group, plus `Q7-care-queue.md`.
- Unclear, recorded and not fixed: a retried `member_removed` delivered after the member rejoined; the due-today count jumping from 2 to 23 after a language switch; a notice put in front of a page after its length check can push it past 4,096; a chat suggestion note that is not clamped in the AI schema (the bot now cuts it before saving).
- Recorded, not fixed: `species_name` has no length cap in `Inventory.set_species` (both bot paths cap it at 80); `SymptomPayload.note` is passed on uncut; the `reservoir_check` stale wording may still say soil in places; an album with several failed parts names only the last failure; the photo screen loads up to 10,000 attachments because `Photos` has no count call; an art regenerate tapped during a draw can race (an art service guard would close it); `_serve_fresh` in sun has no test of its own; after an undone watering the reopened item stays only until the next decision, which may again decide a skip.

**VPS update (owner runs it):** the usual update in `docs/RUNBOOK.md` §7 (pull, rebuild, restart). No migration: the new state lives in `package_state`. The first morning planning after the update writes the lapse cut-over day; lapses can start only after 3 delivered care messages after that.

Recorded, not fixed (QA round 3):
- The cadence question text says "3 times" literally (`bot/nudges/constants.py`); changing `LAPSE_AFTER_ROUNDS` would need the text changed too.
- `GENERIC_PROFILE` in `tests/fakes/engine.py` has `source=generic`; copies of it that carry a class must set `source=seed` (`tests/fakes/care_advisor.py:1500`, `tests/care/conftest.py`), or the fake engine reads them as unknown class. A class override in the fake care advisor masks this today.
- The fake care advisor creates both pest-watch inspections up front; the real one makes the second only after the first is answered.
- A cadence question can be asked twice: when its first message is still retrying at the next planning, or when it was carried just before an upgrade (does not apply: 369d378 never ran on the VPS, as far as the Chief knows). Since the re-ask change, a question answered on a build before it has no `cadence_chosen` and can be asked once more at its next lapse.
- A message planned before the bot's page record existed shows fewer questions on its last page after a redraw; the answers still count.
- An ignored setup question comes back about every 17 days (3 messages, then the 14-day gap), for as long as it is ignored.
- A household that ignores many chores at once drains its cadence questions at 2 per message, over one or two weeks.

Results of the owner-choices and speed round (2026-12-15 and 16), every task reviewed:
- P1 (engine: no escalation for ride-along items, humidity care only for medium or high need, re-ask after a lapse with `cadence_chosen`): PASS.
- P2 (bot: later pages silent for every nudge): PASS.
- P3 (engine: a decision older than the latest watering gives no item): PASS; its three gaps folded into P4.
- P4 (engine: per-plant cap of 3 with a More link, lapse counts only shown items, combined care days, withdrawal of chores known not to apply): FAIL, then PASS. The Chief ruled that an unknown heating season or species class withdraws nothing (`care-rules.md` §10 recurrence row). The first version withdrew Monstera's rotate chore because its class was unknown in the e2e world; that was the 9 e2e failures seen mid-round.
- P5 (bot: More button and list, shared Today filter): FAIL, then PASS.
- P6 (web: Today list without early items): PASS.
- P7a (engine: `guarded_advice` reads the state only when a carried decision needs its hash; reads asked once per snapshot): PASS. 64 to 40 ms per call, no cross-call cache.
- P7b (bot: render once, batched lookups, no 1 s coalescing wait, answer the callback without blocking, page 1 sent when drawn): FAIL, then PASS. The fix records the view of each message when its edit is queued, inside `TelegramOut.edit`, so a redraw back to the shown view is never skipped while another edit waits.
- P7c (care: faster `room_patterns`): PASS. About 84 to 48–57 ms.

Tap times after the whole round (ms, median, `tap_timing.py` on the 12-plant world, before to after): Home 38 to 38; Today 134 to 99; plant card 225 to 163; one care item 86 to 63; Watered, first change visible 251 to 167; Watered, every copy redrawn 915 to 408 (the 1 s wait is gone); a 3-page care message 554 to 169 (part of it the cap: half as many items); the last setup step 583 to 435. No tap has a coalescing wait any more. Telegram round trips come on top in real use.

Probe after P4 (60 days from 2027-10-12): the perfect run has care messages on 21 days (40 before), with no watering before its window, none early for a drought-tolerant or stressed plant, and no phantom or same-day second watering. The standard run (seed 0) has 41 care days (48 before) and at most 15 items a message (21 before).

Open requests from this round:
- **`Decision.facts_at`** (P4): the time the decision's facts were read. A watering back-dated into the AI call's run escapes the stale-decision hold today; the 12-hour guard catches a plain one.
- **A household data-version counter or an exported `scope_memo`** (P7a), for a cross-call advice cache.
- **A batch Health read** (P7c), for `room_patterns`.

Full check green (2026-12-16): 5423 passed, 3 skipped; web 266.

Recorded, not fixed (this round):
- In the standard probe run, 14 early waterings were done on days the plant was not in that day's message (23 in the prototype). Not investigated.
- A feed chore is withdrawn while feed is held, even for a short hold, and recreated when the hold lifts (as `_drop_stale` did before).
- Telegram does not promise that the callback answer arrives before the first edit, since they travel on separate connections; the answer is sent first.
- Edits sent through `out.call` with a raw `EditMessage*` method (chat suggestion keyboards) do not update the shown-view record; nudge pages never use that path.
- One event's redraw shares one read cache across every member's copy; a tap while an earlier copy waits on its edit can leave a later copy one state behind until the next redraw.
- No permanent test runs `guarded_advice` concurrently; the reviewer's probe of 90 concurrent calls matched the sequential reads.

QA round 5 (2026-12-16): 50 finders (Haiku), one per area, then independent verifiers (Sonnet) in batches of 7 grouped by file. 48 findings, 45 after merging the same file and line; 23 confirmed, 19 refuted (most were behaviour a contract states on purpose, or duplicates), 3 unclear. 12 finders found nothing. The language survey added one more: a species typed in Cyrillic fails (`ai/species.py` folds names to ASCII).
- Confirmed, by package: bot 13, care 2, services 1, engine 2, ai 1, render 1, web 1, webapp 1, and `clock.py` 1 (Chief, fixed: a local time in the spring-forward gap now maps to the next valid minute, as engine.md and nudges.md say; it mapped 30 minutes late).
- Chief rulings: Upcoming never names today and never repeats a plant already in today's list (bot-framework.md §11, web-api.md Today); `close_symptom` moves a close before the observation up to it (services.md); the bot calls `touch_profile`, so the admin is no longer "Admin" forever (services.md).
- Fix briefs: `docs/briefs/Q5-*-fixes.md`, one per owning package.
- Results: every confirmed finding fixed with a regression test that fails on the old code (web, ai, render, engine, care and services, bot: all PASS on review, most after one round of fixes). `undo-1` settled by a test: undoing the reading brings the watering back at the next re-evaluation tick (30-minute collapse), as a new occurrence. `care-windows-2` was intended (a watering at the decision's instant counts as later); only its docstring was wrong. New in the bot: Today pages (30 items or the text budget per page), a stale-callback middleware (any id above `MAX_ID` gets the stale-button line), and the admin's Telegram name replaces "Admin".
- Full check green (2026-12-16, after QA round 5): 5482 passed, 3 skipped; web 266.
- Recorded, not fixed (QA round 5): Today can read "No care day planned yet." just above an estimated watering line (the estimate is not a care day); the wording can change with the language work. Photos and New photo stay on an archived plant's card. A Cyrillic-named plant gets no species illustration (art keys stay ASCII). Request: constrain the id NewTypes in `domain/ids.py` to `MAX_ID` (the stale middleware covers callbacks meanwhile).
- Unclear, recorded and not fixed: a retry whose first new page fails to render leaves the rest of a care message unsent (needs a render exception on a stored page); pages already sent are sent again when the send path raises something other than a send result (a programming error); undoing a reading does not reopen the decision watering it superseded (the engine's re-evaluation on `voided` probably restores it).

Owner decisions, 2026-12-16 (after the live test on the test bot: "feels much better"):
- **QA round 5:** 50 QA finders, each on one area, with independent verification of every finding; then every confirmed finding is fixed.
- **Ukrainian, AI texts (owner, re-asked with the measured cost):** shared AI texts stay English as written today and are translated once by a small model when first needed, then reused; not written in both languages in one call (that was +60–90% output on diagnoses, rescue plans and reviews). Contract: `docs/contracts/i18n.md`.
- **Ukrainian** after the QA fixes.
- **Languages, foundation (Chief, 2026-12-16):** `plantnurse/i18n.py`, `Language`, migration `0004_languages` (`users.language`, `translations`), `Member.language`, `Users.set_language`, `ScreenContext.lang`, `BotDeps.translations`, the `Translations` protocol, `TranslateOutput`, `Route.translate` and the Haiku 5.5 price row, the `lang` keyword on `Engine.guarded_advice`, the `CareAdvisor` text methods and `Render`, fakes (`tests/fakes/lang.py` marks non-English text "[uk] "), conformance (`TranslationsConformance`, Users language test). Design change from the first draft: no `Localized` pair in the DTOs; methods take `lang` and compose in it, so no DTO and no stored row changes shape. Ruff allows Cyrillic letters (`allowed-confusables`).
- **Languages, done (2026-12-16):** round 1 (services, engine, care, render, ai, web, webapp, bot-core), the art disclosure, round 2 (bot plants and chat, bot nudges) and round 3 (e2e in two languages), each reviewed with its fixes applied. Every member picks English or Ukrainian (Settings → Language; helpers through My nudges → Language); a new member starts in English. The bot, the Mini App and the four images draw in the reader's language. Model-written text stays English in storage and is translated once to Ukrainian by `claude-haiku-5-5` (route `translate`, job `ai.translate` every 120 s, only while a member reads Ukrainian); chat answers in the asker's language. Shared rules added on the way: one apostrophe ʼ (U+02BC), enforced by `Catalog`; `month_of` date style; a sentence dot after an abbreviated Ukrainian date is not doubled. Next: the owner reads the Ukrainian on the test bot, then the 100-agent QA round.
- **Languages, rulings during round 1:** `can_complete` takes `lang`, and Tasks passes the acting member's language, so `AdviceChanged.evidence` reads in that member's language (web request). Names (plant, species, room, member) are never translated, since a species name may have been typed. Render: one English edge case changed on purpose (a legend row with no verdict and a name too wide for "light not available" now shows "no data" and the whole name); no version bump, old cached maps stay until redrawn. Ukrainian legend short word "без даних" (fits; glossary says "немає даних"). Follow-ups from review (rule 3.6, text edits kept so English stays byte-identical): the nudges estimate label is skipped by a text check because the engine pre-labels its estimates (better: engine exposes a code; nudges then label via `labelled_estimate` guarded by `estimate_flags`); `wording.short` lowercased and the chore word capitalised in nudges; art settings swaps the default approval note by comparing it to `APPROVAL_NOTE`. Follow-up: a health-log status reason stored by the bot from an upgrade suggestion is engine English and shows in English on the timeline for a Ukrainian member.

**VPS update (owner runs it):** the VPS still runs the first deployed release, where the "answered the questions, error, same questions again" loop happens (reproduced on that build, not on HEAD). Update with `docs/RUNBOOK.md` §7 straight to this round's commit, which also applies migrations 0003 and 0004 (languages). Do not stop at 369d378.

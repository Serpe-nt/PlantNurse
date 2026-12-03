# Core track status

Track Lead: core. Worktree `../plantnurse-core`, branch `track/core`. Tasks in order: T10 → T14 → T30 → T35 → T37 and T34 together (`PLAN.md` §13.3).

## Tasks

| Task | Dev agent | Dispatched | Report | Review | Ready to merge | Commit |
|---|---|---|---|---|---|---|
| T10 Services I | dev-core `a0d350508765e711c` | 2026-12-03T12:40:49Z | 2026-12-03T13:00Z | PASS, then PASS on one fix round (reviewer `a392bb591b407f2b4`) | **yes** | `f38b3cb`, `a40d321` |
| T14 Services II | dev-core `a8745fc1187447a77` | 2026-12-03T13:12:14Z | 2026-12-03T13:33Z | FAIL, then PASS after one fix round (reviewer `adf55b8c1809ba0e4`) | **yes** | `1fd105c` |
| T30 Evaluation engine | dev-core `aa68dfae77be0612c` | 2026-12-03T13:50:53Z | 2026-12-03T17:40Z (after one resume: dev stopped by a usage limit at about 14:00, resumed 17:31 from its partial files) | FAIL, then PASS after round 1, PASS after round 2 (reviewer `a92f4457e135bd2e8`) | **yes** | `17ffc9e`, `30dc3ca` |
| T35 Care windows and occurrences | dev-core `af7daecea6d30469b` | 2026-12-03T18:12:18Z | 2026-12-03T18:34Z | FAIL, then PASS after round 1; round 2 test verified by the Lead (reviewer `ab2b321e881753aa7`) | **yes** | `35804a8` |
| T37 Nudge planning | dev-core `a45ce396ae07586ad` | 2026-12-03T19:01:36Z | — | — | no | — |
| T34 Plant-health rules | dev-core `aa557a9ce026f5694` | 2026-12-03T19:01:36Z | — | — | no | — |

## T10 — Services I

- Merged `main` before start: branch already at `bdda381` (`main`), nothing to merge.
- Manifest: 34 files, all under `src/plantnurse/services/` and `tests/services/` (see commit).
- Integrated against: real Users, Household, Inventory, Photos, MessageMap. Care, Health, Notes, Tasks not built yet (T14): a failing stand-in plus a `set_status`-only Health stand-in in `tests/services/conftest.py`. Intake hooks: a test fake of the new `IntakeHooks` protocol in `services/common`.
- Starting values chosen (in `services/common/constants.py`): JPEG quality 90, 4:2:0 subsampling, PNG compression level 6, thumbnail long edge 320 px. Invite code 24 random bytes (32 characters), per `services.md`.
- Deviations from the brief, all following the contracts: registers the `services.photo_cleanup` job (`app.md`, `services.md` Photos rule 4); reads and writes `plant_facts` (services-owned, `services.md` Inventory rule 8); two Inventory conformance tests that need T14 Care and Tasks are overridden in `tests/services/test_conformance.py` with variants using a test archive hook and `bump_care_state_revision` — T14 must remove the overrides.

- Review: PASS. Lead sent one fix round after the PASS: a helper answering an intake question could change other fields in the same call (now refused, test added); register tests moved to the real `Container` with a real "without care_tasks" case; dead test code removed, helper-adder `set_species` window tested; `IntakeHooks.matches` docstring. Re-review PASS. `make check-scope PKG=services`: ruff, mypy clean, 204 passed.
- Carried to T14 (Lead additions to its dispatch): implement `IntakeHooks` and register it with `LifecycleHooks.set_intake` (`services.md` Inventory rule 9); run `InventoryConformance` against real Inventory, Care and Tasks from `tests/services/care_tasks/`, so the two tests T10 overrode run for real.

## T14 — Services II

- Merged `main` before start (merge commit on `track/core`): light T11, web-ops T23, backup fix, `app.md` changes. Services check still green after the merge (204 passed).
- Contract change picked up: `app.md` §11, photo files mode 600. T10 already writes `0o600` (`PHOTO_FILE_MODE`); T10 follow-up `a40d321` adds a test for it (originals and regenerated copies, permissive umask); services check 205 passed.
- Lead additions in the dispatch: A. implement `IntakeHooks` and `LifecycleHooks.set_intake`; B. full `InventoryConformance` with real Care and Tasks from `tests/services/care_tasks/`; C. hooks from `container.get(LifecycleHooks)`; D. use `services/common` helpers, never edit them.
- Manifest: 22 files, all under `src/plantnurse/services/care_tasks/` and `tests/services/care_tasks/` (see commit). No T10 file edited.
- Integrated against: real Inventory, Photos, Household, Users (T10). `CareGuard` and `Engine`: a test-only `RulesGuard` in `tests/services/care_tasks/guard.py` (the fake engine is bound to `FakeStore`). The services look the guard up lazily from the container.
- Starting values (in `services/care_tasks/constants.py` or from `DEFAULTS`): intake bands today 0, few days 3, about a week 7, longer 14 days; `happened_at` future slack 5 minutes; note at most 2,000 characters; meter 1–3 / 4–7 / 8–10; undo 10 minutes and claim 2 hours from `DEFAULTS`.
- Deviations, all following the contracts: a bulk list with a non-watering item skips it with `not_watering` (`services.md` Tasks rule 5; the brief says refuse); `photo_comparisons` newest first, as the fake; `expire_claims` writes one `claim_expired` event per the event shape; the admin may answer another member's claim (attributed to the claimant, admin as recorder).
- Review: round 1 FAIL — the `happened_at` half of the cycle rule had no failing test; the purge test covered 6 of 9 tables; the observed answer was dropped with no workaround. Fixed: new cycle case, purge test over all tables pinned to `_PURGED`, observed answer in `package_state` (`care_tasks` / `observation:<occurrence id>`), test for undoing a ready reading. Re-review PASS (mutations confirmed). `make check-scope PKG=services`: ruff, mypy clean, 389 passed.
- Request filed: `core-001` (observed-answer column; three brief wordings).
- For T30 (engine): must provide `CareGuard.can_complete`, `CareGuard.water_allowed(plant_id, with_reading=...)`, `Engine.snooze_limit`, `Engine.guarded_advice(plant).feed`; rerun `tests/services/care_tasks/` against the real engine once it exists. `RulesGuard` does not model rain or feed holds.
- For T35: an undo reopens a snoozed occurrence (that reconciliation resolved) as plain open, losing its snooze; `RulesGuard.snooze_limit` counts from `original_latest_on` — check against `care-rules.md`.
- For T34: the observed answer is readable only inside services until `core-001` is answered; T34 must not import `services.care_tasks` internals.
- Known gaps (not failures): clearing a stored observation on undo is untested; `can_complete` runs before the completion transaction opens (only the occurrence state is re-checked inside).

## T30 — Evaluation engine

- Merged `main` before start: Chief's second integration pass (T10 on `main`; light T15, T20; ai T12, T21; bot T13; web-ops T24, T41; answered requests). Services check after the merge: 389 passed.
- Not split up front. The dev builds sections 1 → 8 in order and stops at a section boundary if context runs low; the rest would go to a continuation (brief's split line: job runner and estimator / guards, evaluation, decision store).
- Lead notes in the dispatch: real services for the seven cases, readings and `can_complete`; provide `CareGuard` and `Engine` for the services' lazy lookups and test them through real services; `window_for` and `snooze_limit` go through the `CareWindowsPart` seam as `engine.md` §4 says; suite details per chief notes.
- Open requests from other tracks that touch core (Chief to answer): `web-ops-002` (keep an estimated height when a plant moves; `PlacementInput`), `light-002` (`Inventory.placements(since=)` wording; T10 already behaves as asked).

- Interrupted once: the dev stopped at a usage limit about 14:00 with sections partly written; resumed 17:31 from the existing files.
- Manifest: 30 files under `src/plantnurse/engine/` (`job_runner`, `estimator`, `evaluation`, `guards`, `decisions`, `constants.py`, `__init__.py`) and `tests/engine/`. Nothing under `engine/care_windows/` or `engine/nudge_planning/`.
- Integrated against: real Care, Health, Inventory, Tasks, Notes, Users, Household, event bus and outbox, `package_state`. Fakes: `FakeWeather`, `FakeLight`, `ProfileBook` (species knowledge); a scripted `DecisionAdvisor` stub and a `CareAdvisor` stub in `tests/engine/` (`FakeCareAdvisor` is bound to `FakeServices`). `NudgeStore` urgent-alert path written against the protocol, not tested (no criterion depends on it; T37 should cover it). `CareWindowsPart` absent: `window_for`, `snooze_limit`, `upcoming`, `attention` raise `LookupError` per `engine.md` §4 until T35, so a real `Tasks.snooze` fails until T35 is merged.
- Starting values (`engine/constants.py`): base intervals moisture-loving 5 / 8, average 8 / 12, drought-tolerant 14 / 28 days (growing / dark months); light factors too dark 1.3, low 1.15, good 1.0, very bright 0.85; pot under 12 cm 0.8, over 25 cm 1.2; terracotta 0.85; no drainage 1.2; heating season 0.85; radiator in heating season 0.85 extra; outdoor in a growing month 0.7; water change every 7 days; next check max(1, round(0.3 × interval)) after not-ready, max(2, round(0.5 × interval)) after wet; not-ready-after-estimate extra day 1; fallback review 7 days; failure-default review 1 day; job foreground budget 20 s; job ordering wait 30 min; job attempts 2.
- Deviations: a job past the 20 s foreground budget continues in the background under its run key (tick and heartbeat do not stall); `run_now` waits for an in-flight run; a retry records the first death in `job_runs.note`. Lead decision (beyond the brief, within `engine.md` §3): `evaluation_completed` for a date is written only once that date's `engine.evaluate` run has started, so a midnight re-evaluation cannot trigger planning before `light.yesterday` and `care.risks`.
- Review: round 1 FAIL — `run_now` could start a running key a second time; background continuation, Weather/Light/CareAdvisor paths, amount clamp, purge cleanup and the root-rot-with-unknown-roots case untested. Fixed with tests; re-review PASS. Round 2 (after PASS): run key left `_active` before the outcome was written (a tick in that window re-ran the job); fixed with a test, and the in-lock re-check of `run_now` now tested. Re-review PASS. Lead checks: `make check-scope PKG=engine` 170 passed; `make test PKG=services` 389 passed.
- Known, not failures: the heating factor also applies to outdoor plants (as the brief's text says); bus subscribers run a plant's evaluation inline; missed `Interval` slots are not replayed; the concurrency test uses about 2 s of real sleeps.
- Follow-up `30dc3ca` (after T35 landed in the tree): six T30 tests assumed `engine.care_windows` absent. Test-only fix by the T30 dev: a `bare_world` fixture hides both optional sub-packages, so T30's tests hold with or without T35 and T37; register tests' fake `find_spec` no longer falls back to the real lookup. Reviewer PASS (mutations still caught). `make check-scope PKG=engine` 285 passed with T35's files present.
- For T35: provide `CareWindowsPart`; run `EngineWindowsConformance` against the real Engine with `engine.care_windows` registered.

## T35 — Care windows and occurrences

- Merged `main` before start: Chief's later passes (T14 on `main`; core-001 answer with `care_tasks` edits; `PlacementInput.height_preset` None and the `placements(since=)` rule in Inventory, both changed on `main`; ai T25, T36; bot T22, T26; light T27). After the merge: `make check-scope PKG=services` 397 passed, `PKG=engine` 170 passed.
- Lead notes in the dispatch (the contracts are wider than the brief): snooze also not offered for checks, reservoir checks, photo requests, intake questions (`care-rules.md` §9.4); a preferred day pulls only watering, check and reservoir items (§7.1); T35 creates intake questions (§10, `engine.md` §4); provide all four `CareWindowsPart` methods including `attention`, plus `reconcile_occurrences(local_date)` and the pure `care_days`; job `engine.first_chores` at 05:45; `EngineWindowsConformance` against the real Engine; decide the snooze allowance base so repeated snoozes stay bounded; one end-to-end snooze through real `Tasks`; keep existing payload keys such as `observed`.
- Manifest: 16 files under `src/plantnurse/engine/care_windows/` and `tests/engine/care_windows/`. No other engine file edited (T30's tests were adjusted by T30's own follow-up `30dc3ca`).
- Integrated against: real Inventory, Care, Health, Tasks, Household, Users; real Engine, CareGuard, DecisionStore (T30); event bus and outbox. Fakes: `ProfileBook`, T30's advisor stub, `FakeWeather` (heating season). `NudgeStore` and `CareAdvisor` counts in `attention()` untested (no criterion depends on them; T37 and T34 should cover them).
- Exports for T37: `reconcile_occurrences(container, local_date)` and `care_days(items, preferred_days, from_date, days, drought_waterings=...)` from `plantnurse.engine.care_windows`.
- Starting values (`engine/care_windows/constants.py`): calibration window 0/+1; mist and humidity ±3; first check 0/+1; risk fix, seasonal advice, photo request 0/+6; calibration check at 60% of the interval, at least 1 day out; chore intervals rotate 14, clean leaves 30, feed 14, mist 7, humidity 7, pest check 30, repot 365, water change 7, flush 30 days; troubled next check capped at 4 days; intake re-ask gap 14 days.
- Deviations, following the contracts: snooze also refused for checks, reservoir checks, photo requests, intake questions (§9.4); a preferred day counts watering, check and reservoir items plus `water_change` (the fake does not count `water_change`); services open and cancel the ready-reading must-do (T14), T35 only keeps the decision's item out of the way; intake questions and `water_change` / `flush` recurrences created though the brief omits them; chores wait for a species class except medium-tied ones; snooze limit counted from `original_latest_on` so repeated snoozes stay bounded; the chore chain also reads `care_logged.resolved_occurrence_ids`; reading floor dates in `package_state` (`engine` / `cw:`).
- Lead decision: after an intake question is answered, the next missing fact is asked at once; the 14-day gap applies only after "not now", a cancel or no answer, counted from the resolution day (`care-rules.md` §10 says only "one question per plant at a time").
- Review: round 1 FAIL — the 4-day cap of the drying forecast and snooze refusal for three kinds were untested. Fixed; also the intake cadence change and a morning integration test (`test_morning.py`). Re-review PASS. Round 2: test that the gap counts from the resolution day; Lead verified it fails when counted from creation. `make check-scope PKG=engine` 291 passed; `make test PKG=services` 397 passed.
- Known, not failures: overdue items are not re-dated each morning (escalation counts from the original day); `part.upcoming`'s `drought_waterings` set is unused (row 4 already starts on the due day); same-day archive and restore can delay a chore chain one day.
- Other tracks' requests touching core, now answered on `main`: `web-ops-002` (`height_preset` None keeps the estimate) and `light-002` (`placements(since=)` rule) — Chief changed Inventory on `main`; merged here.

## T37 and T34 — together

- Merged `main` before start: T30 on `main`; light T32, T43; ai T31; bot T44; render and art contract changes. Nothing in services or engine changed on `main`.
- Run together in this worktree on disjoint folders (`engine/nudge_planning/` and `care/`). Each dev isolates its tests from the other's half-written package: T34 hides `engine.nudge_planning` from discovery when it builds the real engine; T37 does not import `plantnurse.care` and uses a care-advisor fake or stub.
- T34 is not split up front. The dev builds sections 1, 2, 5 first, then 3, 4, 6 (the brief's split line), and stops there if context runs low.
- T37 Lead notes: job names and schedules from `engine.md` §5; planning calls `reconcile_occurrences(today)` first; release must not crash without a nudge sink; T30 and T35 tests must stay green with `nudge_planning` present (report any that are not); check the suite's retry and quiet-hour details against the contracts.
- T34 Lead notes: real services and engine (`window_for`, `guarded_advice`); observed answers from `payload["observed"]` feed the health rules where the contract says so; the daily risk job is `care.risks` (`engine.md` §3 rule 1).

## Requests filed

| Request | Filed | Subject | Workaround | Answer |
|---|---|---|---|---|
| `core-001` | 2026-12-03, with T14 | Observed answer of a follow-up has no column; T14/T10 brief wordings vs contract | Answer kept in services `package_state` | Answered (a5bd92e): answer stored in occurrence `payload["observed"]`; Chief changed `care_tasks` on `main` and removed the workaround; briefs aligned. T34 reads `payload["observed"]`. |

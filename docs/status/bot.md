# Bot track status

Track Lead: bot. Worktree `../plantnurse-bot`, branch `track/bot`. Tasks in order: T13 → T22 and T26 together → T40 and T44 together → T50.

## Tasks

### T13 Bot framework and core screens

- Dev agent: dev-bot, agent a8b2304d7f9584b53
- Dispatched: 2026-12-03 12:43 UTC
- Report received: 2026-12-03 13:10 UTC (55 files, 140 tests; scoped check passes)
- Manifest: `src/plantnurse/bot/**` and `tests/bot/**`, as listed in the dev report
- Review verdict: round 1 FAIL (2026-12-03 13:15): answer-first test cannot fail; Light line untested and harness species book wrong; "Coming up" instead of Upcoming; Today annotation lines unescaped. Sent back to the same dev. Round 2 **PASS** (2026-12-03 13:22, reviewer re-ran its mutations: answer-after-handler and missing middleware reorder now each fail a test). 147 tests.
- Ready to merge: **yes** (commit 51fb889)
- Integrated against: fakes for all 23 protocols (services, engine, decisions, nudge store, care advisor, light, weather, AI routes, ledger, render, art); `RecordingSession`; real foundation (`build_app`, polling, container, `fsm_state`). Real `BotRegistry`, `BotExtensions`, `BotDrain` pass their conformance suites.
- Starting values chosen: none beyond the contract's constants (`bot/ui/constants.py`).
- Deviations: polling, heartbeat and 409 stay with the foundation (contract §1 wins over brief step 1). An unavailable button with `TG_BUTTON_STYLES` on is `disabled` with no callback (bot-001). Edits wait the 1 s coalescing window as the contract says (bot-002). The error boundary is moved to index 0 of aiogram's private outer-middleware list, pinned by a test, so an aiogram upgrade must re-check it. Today annotation lines are plain text escaped by Today (Lead decision, bot-004); T40's providers return plain text.
- Split: dispatched whole; the dev may stop at the brief's split line (steps 1–7 / 8–9) if its session runs short.

### T22 Bot flows I: onboarding, members, settings

- Dev agent: dev-bot, agent a24de2399960fe497
- Dispatched: 2026-12-03 13:24 UTC, together with T26, after merging `main` (2a1f194) into `track/bot`. Builds on T13 from this branch (committed 51fb889, not yet on `main`).
- Report received: 2026-12-03 13:44 UTC (17 files; 190 tests in flows, framework and screens)
- Manifest: `src/plantnurse/bot/flows/**`, `tests/bot/flows/**`, as listed in the dev report
- Review verdict: round 1 FAIL (2026-12-03 13:50): a repeated "member removed" calls `end_member_sessions` again; helper's crafted entry callbacks set flow state before the role check; two assertions that cannot fail. Sent back to the same dev. Round 2 **PASS** (2026-12-03 14:01). `make check-scope PKG=bot` 271 passed with T26's files in the tree.
- Ready to merge: **yes**
- Integrated against: fakes for Users, Household, Inventory, Weather (geocoding), Chat; real EventBus and outbox; real `package_state`; `RecordingSession`. Onboarding's hand-off to T26's `add_plant` is not covered by T22's tests (they register only `flows`).
- Starting values chosen: none.
- Deviations: invite payload `inv_<code>` per contract §6 (brief said `<code>`); onboarding progress in `fsm_state` destiny `onboarding` (bot-005); typed inputs start from a button; the invite link is a separate pushed message with the Copy button; display names cut to 64 characters (`MEMBER_DISPLAY_NAME`) before `redeem_invite`; "member removed" is handled once per event ID via `package_state` key `member_removed_done:<event_id>`.

### T26 Bot flows II: plants

- Dev agent: dev-bot, agent afd7edc063bdf3e8f
- Dispatched: 2026-12-03 13:24 UTC, together with T22, same base as T22.
- Report received: 2026-12-03 13:51 UTC (22 files; 207 tests in plants, framework and screens; 250 across the package)
- Manifest: `src/plantnurse/bot/plants/**`, `tests/bot/plants/**`, as listed in the dev report
- Review verdict: round 1 FAIL (2026-12-03 13:58): a second "New growth" from one screen replays the first (operation ID unchanged); `IqCb` lacks `rev`; criteria without tests (Undo expiry and repeat, Cancel per flow, rights after 24 h and crafted callbacks, lazy-fact details, triage statuses, held feed, `ReadOccCb`); small fixes. Sent back to the same dev. Dev hit the usage limit mid-round (14:05); resumed 17:31; round-2 report 17:41 (25 files, 332 tests across the package).
- Lead rulings: no draughty or outdoor flag edit (services: `outdoor` follows the room kind; draughty is not a plant field); Move admin-only per the services role matrix; no Undo for "symptom gone"; Home-menu Add plant kept at order 40.
- Round 2 **PASS** (2026-12-03 17:47). `make check-scope PKG=bot` 332 passed.
- Ready to merge: **yes**
- Integrated against: fakes for Inventory, Care, Health, Tasks, Photos, MessageMap, Users, Household, Engine, CareAdvisor, PlantIntelligence, SpeciesKnowledge; `RecordingSession`. No real implementations.
- Starting values chosen (`bot/plants/constants.py` and screens): identification takes at most 3 photos (`IDENTIFY_MAX_PHOTOS`), diagnosis at most 3 (`DIAGNOSIS_MAX_PHOTOS`); "Earlier today" = 3 h ago but not before local midnight, "Yesterday" = 24 h ago; soil walk pages at 3,000 rendered units or 8 plants; Photos screen 1 photo per page from the 50 newest; triage list 8 per page; photo fallback priority 50 (T44's chat uses 10); Home menu Add plant 40, Triage 50; checklist order 20; card actions Check soil 20, Log care 30, Diagnose 40, New photo 50, Photos 60, Edit 70, Second opinion 80; card line order 10; Soil walk order 10 on room and Today; held-feed copy "Hold off feeding for now".
- Split: none needed; the whole brief was built in one session (resumed once after the usage limit).
- Notes: handlers hide admin-only edit acts through a local `ADMIN_ACTS` set mirroring the services role matrix (move, room, archive, restore, purge); revisit if that matrix changes. Move on a plant with no placement shows a notice; no test (the fake cannot make such a plant).

### T13 follow-up: bot-002 and bot-003

- Dev agent: dev-bot, agent acadba542fd63fc1e
- Chief accepted bot-001 to bot-004 (e368fbe). This follow-up makes edit coalescing leading-edge (bot-002) and replaces the private-attribute workarounds with `RecordingSession.pending_updates()` and the Light fake's `plant_id=` (bot-003).
- Report received: 2026-12-03 17:51 UTC (3 files: `src/plantnurse/bot/ui/out.py`, `tests/bot/conftest.py`, `tests/bot/framework/test_out.py`; 333 tests)
- Review verdict: round 1 FAIL (tests only: drain test vacuous after the change; no check that an edit inside the window is held). Round 2 **PASS** (2026-12-03 18:01). 334 tests.
- Ready to merge: **yes**
- Notes: the window is measured from the last edit sent, so an edit 1.5 s after a trailing send at t=1 waits until t=2. Existing quirk, not from this change: edit, delete, edit of one message merge into the first edit, which then runs before the delete.

### T40 Nudge delivery and care messages

- Dev agent: dev-bot, agent a5c7d259dd6632dbe
- Dispatched: 2026-12-03 17:52 UTC, together with T44, after merging `main` into `track/bot`. Builds on T13, T22, T26 from this branch.
- Split: none needed; built whole.
- Report received: 2026-12-03 18:34 UTC (22 files; 421 tests across the package)
- Review verdict: round 1 FAIL (2026-12-03 18:41): chrome row on pushed messages (§8 rule 12); "Topped up" not in care-rules §8; photo-wait priority below T44's chat; weak tests for per-kind responses, observation, evidence line, handled-by notice, snooze, stranger tap; subscriber wiring untested; unbounded test wait. Sent back.
- Round 2 **PASS** (2026-12-03 19:00). `make check-scope PKG=bot` 448 passed. `NudgeSinkConformance` passes against the real `BotNudgeSink`.
- Ready to merge: **yes**
- Integrated against: fakes for NudgeStore, Engine, CareAdvisor, Tasks, Care, Users, Photos, MessageMap, PhotoComparison; real event bus and outbox for the wiring test; `RecordingSession`. The delivery state machine is the engine's release job (nudges.md), driven in tests by a test-side runner.
- Starting values chosen: photo-request fallback priority 5; a photo wait lasts up to 15 minutes; first checks collapse into soil-walk lines above 5 (brief).
- Notes: only three of the 16 subscribers are exercised through the real outbox; the rest relay by hand in tests. Open sheet, bulk preview, photo wait and the last notice per page live in memory (lost on restart).
- Lead rulings: remove the chrome row; keep the suffixed operation ID pending bot-006; drop "Topped up"; photo-request fallback priority 5 so an explicit "Send photo" wait beats T44's chat (10); an active claim reads "Anna is on it" everywhere, "claimed by Anna, not confirmed" only after expiry.

### T44 Plant chat

- Dev agent: dev-bot, agent a49ad12e77f669e13
- Dispatched: 2026-12-03 17:52 UTC, together with T40, same base.
- Report received: 2026-12-03 18:23 UTC (19 files; 374 tests outside `tests/bot/nudges`). A hung unscoped `pytest tests/bot` run the dev left behind was killed by the Lead (18 min, test process only).
- Review verdict: round 1 FAIL (2026-12-03 18:31): a removed member's question text and photo data kept in `package_state`; uncaught `Refused` on a status suggestion; Health paths untested. Sent back. Round 2 **PASS** (2026-12-03 18:45). `make check-scope PKG=bot` 434 passed (with T40's round-1 files).
- Ready to merge: **yes**
- Integrated against: fakes for Chat, Router, MessageMap, NudgeStore, Notes, Inventory, Care, Health, Photos; `RecordingSession`; T26's real `triage` screen.
- Starting values chosen: draft updates at most every 0.7 s (brief); drafts clipped to 4,000 units plus "…" (brief); chat text and photo fallbacks priority 10 (brief); a waiting pick question or chat photo expires after `DEFAULTS.ai_session_idle` (30 min).
- Deviations: active plant in `package_state` `active_plant:<member_id>` per contract §11 (brief said flow storage); extra keys `chat_pending:<member>` and `chat_photo:<member>`, deleted by subscribers `bot.chat.member_removed` and `bot.chat.plant_purged` and when read stale; a chat photo is attached through Photos only when Diagnose or Ask is tapped; albums: Ask uses the first photo, Diagnose attaches up to three and opens triage with the first; "About the Fern:" uses the stored nickname.

### T50 Interface polish, stats, help, health surfaces

- Dev agent: dev-bot, agent a3491c3e9dba7cc3e
- Dispatched: 2026-12-03 19:01 UTC, after merging `main` into `track/bot`. Also carries the bot-006 hash alignment (`"tgh:" + sha256[:60]`) in the three `op_id` helpers.
- Report received: 2026-12-03 19:36 UTC (45 paths incl. small edits to nudges/handlers.py, nudges/sink.py, plants/common.py, chat/photos.py, flows/join.py, tests/bot/nudges/test_wiring.py; 514 tests)
- Review verdict: round 1 FAIL (2026-12-03 19:47): rich sends retried on 429 and had no delivery timeout (sink rule); `mark_seen` in `render`; `set_bot_profile.py` mypy errors; snapshots cover only T50 and a few core screens; wording audit not done for T22/T26/T40/T44; no working state on Render calls; one assertion that cannot fail. Sent back.
- Round-2 report received 2026-12-03 22:40 UTC (64 paths; 524 tests; script mypy clean). Lead re-check 2026-12-04 11:44 UTC: same. Re-review dispatched.
- Lead rulings: additive `retry_after`/timeout arguments on `TelegramOut.call` (bot-007); report marked seen by a "Got it" button, not on render (bot-008); T50 fixes T13's card-action opening to use the screen's own params model.
- Round 2 **PASS** (2026-12-04 11:51). `make check-scope PKG=bot` 524 passed; `mypy scripts/set_bot_profile.py` clean.
- Ready to merge: **yes**
- Integrated against: fakes for Render, ArtLibrary, CareAdvisor, LedgerQueries, SpeciesKnowledge, NudgeStore, Light, Weather, Care, Household, Inventory, Tasks, Engine; `RecordingSession` (rich sends patched, bot-009).
- Starting values chosen: working state after `WORKING_AFTER_S` = 2 s on any screen render; spend alert off by default (brief); art cap 500 (brief).
- Deviations:
  - The generic render working state lives in `ui/nav.py`, and `TelegramOut.call` has new `retry_after` and `timed` arguments (bot-007).
  - The report is marked seen by a "Got it" button (bot-008).
  - Card actions open with the target screen's params model.
  - The room map is a screen behind a `room_actions` "Map" button.
  - Regenerate rejects the shown asset, then regenerates it.
  - A rich report sent from its button retries a 429. It is user-initiated, not the sink.
  - Wording changes in other tasks' files: "the" dropped before plant names in chat and claim lines; the status word shown beside colour marks; the month name in the spend notice. The matching assertions in tests/bot/chat and tests/bot/nudges were updated.
- Open notes, all outside T50:
  - Re-opening Log care after "Logged" shows the stale result.
  - A rejected stored file ID is never forgotten.
  - `set_bot_profile.py` has never been run against Telegram; run `--dry-run` first.
  - The invite-link step of onboarding needs a manual check that the link is shown.
  - The `NO_BACK` exemptions in the snapshot test do not require a Cancel button.
- Split: none needed; built whole.

### Chief follow-ups (bot-008 on_open, core-003, bot-009)

- Dev agent: dev-bot, agent a7783b380d0175ef3
- Dispatched: 2026-12-04 14:33 UTC, after merging `main` into `track/bot`.
- Scope: `Screen.on_open` in the navigator (§8 rule 13), with "report seen" moved from the "Got it" button into the report's `on_open`; `resolved_occurrence_ids` of `occurrence_resolved` and `bulk_completed` in nudges; `tests/bot/insights/rich_helpers.py` removed; card-, room- and task-sheet action params checked against the bot-009 decision.
- Report received: 2026-12-04 14:46 UTC (20 paths, one deleted; 533 tests).
- Review verdict: **PASS** (2026-12-04 15:00), round 1. `make check-scope PKG=bot` 533 passed. The reviewer ran the new tests against the old code: all ten failed there.
- Ready to merge: **yes**
- Integrated against: real navigator, event bus and outbox; `RecordingSession` (now storing `SendRichMessage` itself); fakes for Tasks, Care, CareAdvisor.
- Lead reading of rule 13: `on_open` belongs to the screen `open` names. A `Redirect` target gets no `on_open`. A tap on a "Health report" button while the report is already current marks nothing, because the name is the same.
- Also fixed under bot-009 item 3: `screens/rooms.py` and `screens/today.py` built fixed `RoomParams` and `OccurrenceParams`. They now use the target's `params_model`.
- Untested, judged correct: `on_open` under a slow render, under the caption fallback, and on `refresh`'s fallback to Home.
- Owner check 2026-12-04: the token in `TELEGRAM_BOT_TOKEN` answers `getMe` (`@PlantNurseBot`). `scripts/set_bot_profile.py --dry-run` prints the name, both descriptions and five commands, with no avatar.
- Live profile set 2026-12-04 15:02 UTC with the owner's approval (`scripts/set_bot_profile.py`): the name was already "PlantNurse"; the description, short description and five commands were set, and `getMy*` read them back as planned. No profile photo, because no avatar is approved yet; run the script again once one is.

## Requests

| File | Subject | Status |
|---|---|---|
| `docs/requests/bot-001.md` | Unavailable button with styles on: `disabled` only, no callback (contract §8.7, §12) | accepted (e368fbe); T13 already matched |
| `docs/requests/bot-002.md` | Leading-edge edit coalescing: no 1 s wait on a lone edit | accepted (e368fbe); done in the T13 follow-up |
| `docs/requests/bot-003.md` | Public test hooks: `RecordingSession` queue empty; `FakeLightArrange.plant(plant_id=)` | accepted (e368fbe); done in the T13 follow-up |
| `docs/requests/bot-004.md` | Today annotation lines are plain text, escaped by Today | accepted (e368fbe); T13 already matched |
| `docs/requests/bot-005.md` | List the `onboarding` destiny of `fsm_state` in contract §11 | accepted (a5bd92e); T22 already matched |
| `docs/requests/bot-006.md` | Operation IDs with an action suffix on nudge and sheet buttons (§5 rule 4) | accepted (c1f3a46); hash form aligned in T50 |
| `docs/requests/bot-007.md` | `TelegramOut.call` with no-retry and delivery-timeout options | accepted (7855f39); added in T50 |
| `docs/requests/bot-008.md` | An on-open hook for screens | accepted; `on_open` done in the Chief follow-ups |
| `docs/requests/bot-009.md` | `SendRichMessage` in `RecordingSession`; working state in §9.6; card-action params in §8 | accepted (6cf35da); `rich_helpers.py` removed, params aligned |

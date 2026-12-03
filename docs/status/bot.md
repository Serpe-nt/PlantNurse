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
- Review verdict: round 1 FAIL (2026-12-03 13:58): a second "New growth" from one screen replays the first (operation ID unchanged); `IqCb` lacks `rev`; criteria without tests (Undo expiry and repeat, Cancel per flow, rights after 24 h and crafted callbacks, lazy-fact details, triage statuses, held feed, `ReadOccCb`); small fixes. Sent back to the same dev.
- Lead rulings: no draughty or outdoor flag edit (services: `outdoor` follows the room kind; draughty is not a plant field); Move admin-only per the services role matrix; no Undo for "symptom gone"; Home-menu Add plant kept at order 40.
- Ready to merge: no
- Integrated against: —
- Starting values chosen: —
- Split: dispatched whole; the dev may stop at the brief's split line (steps 1–4 / 5–10).

## Requests

| File | Subject | Status |
|---|---|---|
| `docs/requests/bot-001.md` | Unavailable button with styles on: `disabled` only, no callback (contract §8.7, §12) | open; workaround in place |
| `docs/requests/bot-002.md` | Leading-edge edit coalescing: no 1 s wait on a lone edit | open; contract behaviour in place |
| `docs/requests/bot-003.md` | Public test hooks: `RecordingSession` queue empty; `FakeLightArrange.plant(plant_id=)` | open; private-attribute workaround |
| `docs/requests/bot-004.md` | Today annotation lines are plain text, escaped by Today | open; workaround in place |
| `docs/requests/bot-005.md` | List the `onboarding` destiny of `fsm_state` in contract §11 | open; workaround in place |

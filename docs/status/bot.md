# Bot track status

Track Lead: bot. Worktree `../plantnurse-bot`, branch `track/bot`. Tasks in order: T13 → T22 and T26 together → T40 and T44 together → T50.

## Tasks

### T13 Bot framework and core screens

- Dev agent: dev-bot, agent a8b2304d7f9584b53
- Dispatched: 2026-12-03 12:43 UTC
- Report received: 2026-12-03 13:10 UTC (55 files, 140 tests; scoped check passes)
- Manifest: `src/plantnurse/bot/**` and `tests/bot/**`, as listed in the dev report
- Review verdict: round 1 FAIL (2026-12-03 13:15): answer-first test cannot fail; Light line untested and harness species book wrong; "Coming up" instead of Upcoming; Today annotation lines unescaped. Sent back to the same dev. Round 2 **PASS** (2026-12-03 13:22, reviewer re-ran its mutations: answer-after-handler and missing middleware reorder now each fail a test). 147 tests.
- Ready to merge: **yes**
- Integrated against: fakes for all 23 protocols (services, engine, decisions, nudge store, care advisor, light, weather, AI routes, ledger, render, art); `RecordingSession`; real foundation (`build_app`, polling, container, `fsm_state`). Real `BotRegistry`, `BotExtensions`, `BotDrain` pass their conformance suites.
- Starting values chosen: none beyond the contract's constants (`bot/ui/constants.py`).
- Deviations: polling, heartbeat and 409 stay with the foundation (contract §1 wins over brief step 1). An unavailable button with `TG_BUTTON_STYLES` on is `disabled` with no callback (bot-001). Edits wait the 1 s coalescing window as the contract says (bot-002). The error boundary is moved to index 0 of aiogram's private outer-middleware list, pinned by a test, so an aiogram upgrade must re-check it. Today annotation lines are plain text escaped by Today (Lead decision, bot-004); T40's providers return plain text.
- Split: dispatched whole; the dev may stop at the brief's split line (steps 1–7 / 8–9) if its session runs short.

## Requests

| File | Subject | Status |
|---|---|---|
| `docs/requests/bot-001.md` | Unavailable button with styles on: `disabled` only, no callback (contract §8.7, §12) | open; workaround in place |
| `docs/requests/bot-002.md` | Leading-edge edit coalescing: no 1 s wait on a lone edit | open; contract behaviour in place |
| `docs/requests/bot-003.md` | Public test hooks: `RecordingSession` queue empty; `FakeLightArrange.plant(plant_id=)` | open; private-attribute workaround |
| `docs/requests/bot-004.md` | Today annotation lines are plain text, escaped by Today | open; workaround in place |

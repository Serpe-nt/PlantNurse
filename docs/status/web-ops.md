# web-ops status

Track Lead for web-ops. Worktree `../plantnurse-web`, branch `track/web`. Tasks in order: T23, then T24, then T33; T41 runs alongside.

## Tasks

| Task | Dev | Agent ID | Dispatched | Report | Review | Ready | Commit |
|---|---|---|---|---|---|---|---|
| T23 Mini App backend and shell | dev-web | af60c78cbd3788106 | 2026-12-03 12:46 UTC | 12:59 UTC | PASS after one round of fixes (13:04 UTC) | yes | 265ab6a |
| T41 Deployment package | dev-ops | a00f9b548d53a20d0 | 2026-12-03 12:46 UTC | 13:00 UTC, container checks waiting for T23 commit | — | no | — |
| T24 Mini App room editor | dev-web | pending | 2026-12-03 13:05 UTC | pending | — | no | — |
| T33 Mini App screens II | dev-web | — | — | — | — | no | — |

## Task details

### T23 Mini App backend and shell — ready

- Dev `dev-web` (agent af60c78cbd3788106); reviewer agent ac3a1b1c852e53ed0. Round 1 review FAIL: a non-ASCII `hash` gave 500 instead of 401; `/api/` authentication was per router, not structural. Both fixed with tests; round 2 PASS.
- Commit `265ab6a`. Manifest: 63 files, all inside T23's owned paths plus the two the contract assigns: `src/plantnurse/web/` (15), `tests/web/` (11), `webapp/` (37). Exact list: `git show --stat 265ab6a`.
- Integrated against: fakes for Users, Household, Inventory, Tasks, Photos, Engine and CareAdvisor; real foundation code for heartbeats, clock and `/healthz`.
- Accepted deviations: no `web/health.py`, because `app.md` §6 and `web-api.md` §1.4 give `/healthz` to the foundation; `web/constants.py` and `web/models.py` added, as `web-api.md` assigns them to T23; `provide()` and `clock()` take a `Request` (used the same way under `Depends`).
- Starting values: npm packages pinned exactly (Vite 8.4.1, TypeScript 7.0.2, Preact 11.2.0, Vitest 5.1.2). Gzipped bundle 11.55 KB.
- Notes for the Chief: rate-limit state is in-process and resets on restart; a 403 `not_a_member` does not count toward the failed-auth limit; a route added with `add_api_route` outside `web/api/` discovery would not get the structural authentication.

## Requests

| File | Subject | From | State |
|---|---|---|---|
| `docs/requests/web-ops-001.md` | Backup function gaps (sub-directory modes, vanishing file, blob mode), `PLANTNURSE_TAG` default | T41 | open |

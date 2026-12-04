# web-ops status

Track Lead for web-ops. Worktree `../plantnurse-web`, branch `track/web`. Tasks in order: T23, then T24, then T33; T41 runs alongside.

**Track complete (2026-12-04 15:00 UTC).** Every web-ops task is reviewed, committed on `track/web` and ready to merge: T23, T24, T41, and T33 (as T33a + T33b, merge together). After the last merge of `main` (9442e94 and the merge before T33b's review) the scoped checks pass: `make check-scope PKG=web` 285 passed, `make check-scope PKG=deploy` 55 passed, `make check-web` 261 tests passed. The Lead reran `deploy/verify_container.sh` on `git archive 8a73a8a`: 32/32 PASS.

Commits not yet on `main`: 8f3ebdf (T24 follow-up for web-ops-002), a1393aa (T33a), fa8c31f (T23 route-test fix), 8b240f8 (T24 light-map link), 8a73a8a (T33b), plus status and request docs.

## Tasks

| Task | Dev | Agent ID | Dispatched | Report | Review | Ready | Commit |
|---|---|---|---|---|---|---|---|
| T23 Mini App backend and shell | dev-web | af60c78cbd3788106 | 2026-12-03 12:46 UTC | 12:59 UTC | PASS after one round of fixes (13:04 UTC) | yes | 265ab6a, ef332bc, fa8c31f |
| T41 Deployment package | dev-ops | a00f9b548d53a20d0 | 2026-12-03 12:46 UTC | 13:00 UTC; container checks 13:08 UTC | PASS (13:11 UTC); follow-up PASS (13:14 UTC) | yes | 04e49bd, 7df0b27 |
| T24 Mini App room editor | dev-web | aac00c8546d23a85f | 2026-12-03 13:05 UTC | 13:26 UTC | PASS after one round of fixes (13:35 UTC); follow-up for web-ops-002 PASS (2026-12-04 14:24 UTC) | yes | bf9f4ef, 8f3ebdf, 8b240f8 |
| T33a Mini App screens II, backend (split) | dev-web | a269fd13aa59bd108 | 2026-12-03 13:36 UTC | 13:54 UTC | PASS after one round of fixes (13:59 UTC) | yes (merge with T33b) | a1393aa |
| T33b Mini App screens II, frontend (split) | dev-web | a0d70a4db9269ec87 | 2026-12-03 14:00 UTC; resumed 2026-12-04 14:25 UTC | 2026-12-04 14:46 UTC | PASS after one round of fixes (14:53 UTC) | yes (merge with T33a) | 8a73a8a |

## Task details

**Split.** T33 is split along its brief's own "Split line": T33a backend (Build items 1–6, backend criteria), then T33b frontend (items 7–14, frontend criteria). Each is reviewed and committed on its own; T33 is ready when both are.

### T23 Mini App backend and shell — ready, merged to `main` in 934c930

- Dev `dev-web` (agent af60c78cbd3788106); reviewer agent ac3a1b1c852e53ed0. Round 1 review FAIL: a non-ASCII `hash` gave 500 instead of 401; `/api/` authentication was per router, not structural. Both fixed with tests; round 2 PASS.
- Commit `265ab6a`. Manifest: 63 files, all inside T23's owned paths plus the two the contract assigns: `src/plantnurse/web/` (15), `tests/web/` (11), `webapp/` (37). Exact list: `git show --stat 265ab6a`.
- Integrated against: fakes for Users, Household, Inventory, Tasks, Photos, Engine and CareAdvisor; real foundation code for heartbeats, clock and `/healthz`.
- Accepted deviations: no `web/health.py`, because `app.md` §6 and `web-api.md` §1.4 give `/healthz` to the foundation; `web/constants.py` and `web/models.py` added, as `web-api.md` assigns them to T23; `provide()` and `clock()` take a `Request` (used the same way under `Depends`).
- Starting values: npm packages pinned exactly (Vite 8.4.1, TypeScript 7.0.2, Preact 11.2.0, Vitest 5.1.2). Gzipped bundle 11.55 KB.
- Notes for the Chief: rate-limit state is in-process and resets on restart; a 403 `not_a_member` does not count toward the failed-auth limit; a route added with `add_api_route` outside `web/api/` discovery would not get the structural authentication.

### T33b Mini App screens II, frontend — ready (merge with T33a)

- Dev `dev-web` (agent a0d70a4db9269ec87); reviewer agent af3aa1bf34871c42a. Stopped once when the Lead ran out of usage and resumed from its files. Round 1 review FAIL: "I already watered it" after a "Not yet" tap resent the reading instead of a watering; claim, release, snooze and undo bypassed the write queue; evidence shown twice; a stale light map was replaced after 5 minutes. All fixed with tests; round 2 PASS.
- Commit `8a73a8a`. Manifest (52 files): `webapp/src/care/`, `webapp/src/charts/`, `webapp/src/screens/{dashboard,plant,sun-chart,heatmap,timeline}/`. Exact list: `git show --stat 8a73a8a`.
- Related small fixes, each reviewed PASS: T23 route tests no longer assume which screens exist (`fa8c31f`, `hasRoute(path, list?)`); T24 room screen links indoor rooms to `/rooms/<id>/heatmap` (`8b240f8`).
- Integrated against: the HTTP contract and T33a's response models, with fixtures; not run against the real backend.
- Accepted deviations: light-map highlighting uses only the server's `suitable` (`web-api.md` §10.14, §13 forbid computing it; the brief's wording is not followed); the light map is `/rooms/:id/heatmap`, reached from the room screen, plant detail and the dashboard; `?plant=` is lost on a cold start (T23's router rewrites the URL); archived plant: advice null, quick care hidden; client write queue 4 per 10 s per tab.
- Known limits: sun chart SVG bar columns about 22 px wide (the 44 px month chips do the same job); manual check was headless Chromium at 360 px with fixtures in both themes, not a real Telegram client, the real backend or real heatmap data; contrast judged by eye. Gzipped bundle about 41.4 KB for the whole app.

### T33a Mini App screens II, backend — ready (merge with T33b)

- Dev `dev-web` (agent a269fd13aa59bd108); reviewer agent af0cc84963fcdbc8d. Round 1 review FAIL: archived plants returned null `best_spot` and `check` against `web-api.md` §10.12 and `care-advisor.md`; two tests weaker than their names. Fixed; round 2 PASS.
- Commit `a1393aa`. Manifest (14 files): `src/plantnurse/web/screen_models.py`; `web/api/dashboard.py`, `plant_detail.py`, `light.py`, `heatmap.py`, `timeline.py`, `care.py`; `tests/web/screen_fixtures.py`, `test_dashboard_api.py`, `test_plant_detail_api.py`, `test_light_api.py`, `test_heatmap_api.py`, `test_timeline_api.py`, `test_care_api.py`.
- Integrated against: fakes for every protocol (Inventory, Users, Photos, Care, Health, Tasks, Engine, CareAdvisor, DecisionStore, NudgeStore, SpeciesKnowledge, Light, Weather) through `tests/web/screen_fixtures.py`; real T10 services are merged but the web tests use the fakes as one consistent set.
- Accepted deviations: `advice` null for an archived plant (request web-ops-003); a released claim shows as `claim: null`; monthly light returns thresholds whenever the species is known; snooze always targets tomorrow; test shortcuts `mirror_into_light` and two patched fake methods (request web-ops-003).
- Risk for T33b: 5 writes per 10 s per member; screens must not fire writes in bursts.

### T24 Mini App room editor — ready

- Dev `dev-web` (agent aac00c8546d23a85f); reviewer agent a805715de4abea54a. Round 1 review FAIL: dragging a plant with a default (estimated) height wrote the table preset's 0.9 m while the editor showed 0.8 m; three request-model errors used reason codes no contract names. Both fixed with tests; round 2 PASS.
- Commit `bf9f4ef`. Manifest: 41 files: `src/plantnurse/web/geometry_models.py`, `web/api/rooms.py`, `web/api/placements.py`, `web/api/outdoor.py`; `tests/web/room_fixtures.py`, `test_rooms_api.py`, `test_placements_api.py`, `test_outdoor_api.py`; `webapp/src/geometry/`, `webapp/src/editor/`, `webapp/src/drafts/`, `webapp/src/screens/rooms/`, `room-editor/`, `outdoor-spot/`. Exact list: `git show --stat bf9f4ef`.
- Also: T23's router-discovery test hardcoded 4 routers and broke when T24 added three; T23's dev fixed it (`ef332bc`, reviewed PASS).
- Integrated against: fakes for Inventory, Users, Household, Tasks, Photos, Engine and CareAdvisor through T23's harness; the shared fixture `docs/contracts/fixtures/room_frame_east_west.json` read in place.
- Accepted deviations: an unknown canopy width shows as 0.3 m, labelled an estimate; non-exact presets ignore a supplied height; a preset entry matching a default-source placement is written, not skipped (an estimate is not a chosen preset; a retry still writes nothing); DeviceStorage keys use underscores; the three contract rules without a named reason (exactly one of preset or elevations, overhang pair, each plant once) return pydantic's `value_error` per `web-api.md` §7 rule 2.
- Estimated height today (request web-ops-002): a moved plant whose estimated height was not touched is written as `exact` at the shown number and becomes `entered`; a chosen preset is sent as that preset.
- Known limits: a window drag cannot hop a neighbour (use the numeric sheet); a room edit that grows one dimension and shrinks another needs two saves (placements are validated against the stored room); the list row shows the old number after a preset is picked until save; manual check was headless Chromium at 360 x 740 with touch and a stubbed Telegram object, not a real client. Gzipped bundle about 25.3 KB.

### T41 Deployment package — ready

- Dev `dev-ops` (agent a00f9b548d53a20d0); reviewer agent a4190c79407239662. Review PASS; then a follow-up for the Chief's answer to web-ops-001 (the two strict-xfail backup tests became ordinary tests, `compose.yaml` tag default `latest`, doctor refuses a non-https Mini App URL and reports redirects), review PASS.
- Commits `04e49bd` and `7df0b27`. Manifest (16 files): `Dockerfile`, `.dockerignore`, `compose.yaml`, `deploy/nginx/plantnurse.built2spark.com.conf`, `deploy/verify_nginx.sh`, `deploy/verify_container.sh`, `scripts/backup.py`, `scripts/restore.py`, `scripts/doctor.py`, `docs/RUNBOOK.md`, `tests/deploy/` (`__init__.py`, `conftest.py`, `test_backup.py`, `test_restore.py`, `test_doctor.py`, `test_files.py`).
- Integrated against: the real foundation backup, restore and migration-status functions (including 9953961); the real web package (T23, 265ab6a) inside the image; a stub `Photos` in tests (stores not registered yet, so `restore.py` skips the reference check); `httpx` mock transport for Telegram, Anthropic, Open-Meteo and the public URL.
- Docker: the Lead reran both verifiers from `git archive 265ab6a` plus the T41 files: container checks 32/32 PASS (build, UID 10001, no Node, offline healthy, supervisor exit and restart, production hook 404, second-instance lock, scripts in the image, no secrets), Nginx checks 8/8 PASS (`nginx -t`, no `X-Frame-Options` even with a hostile http-level header, headers pass through, access log without query string). No leftovers.
- Starting values: base images `python:3.13-slim` and `node:24-slim` (not pinned by digest), `uv` 0.13.12; healthcheck and logging values as the brief gives.
- Deviations accepted: Meta key check is SKIP (no documented free call); doctor fails `TELEGRAM_OFFLINE=1` and a `starting` heartbeat in production; Anthropic lookup by plain `httpx`; two extra verifier scripts under `deploy/`.
- Before release: rerun `deploy/verify_container.sh` on the final tree (T24 and T33 change the web app); run the doctor once on the server. Not verified locally: BotFather menu names, Cloudflare steps, the `age` and `rsync` off-site commands.

## Requests

| File | Subject | From | State |
|---|---|---|---|
| `docs/requests/web-ops-001.md` | Backup function gaps (sub-directory modes, vanishing file, blob mode), `PLANTNURSE_TAG` default | T41 | answered by the Chief in 9953961; T41 follow-up removes the two xfail markers and sets the tag default to `latest` |
| `docs/requests/web-ops-002.md` | Moving a plant turns an estimated canopy height into an entered one | T24 | answered in c9600dc; adopted by T24 in 8f3ebdf |
| `docs/requests/web-ops-003.md` | Archived plants' `advice`, FakeLight arrange hook, three unnamed reason codes | T33a, T24 | item 1 settled on `main` (`web-api.md` §10.12 `advice` nullable); items 2 and 3 open, not blocking |

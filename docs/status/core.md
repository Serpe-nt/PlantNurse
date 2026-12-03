# Core track status

Track Lead: core. Worktree `../plantnurse-core`, branch `track/core`. Tasks in order: T10 → T14 → T30 → T35 → T37 and T34 together (`PLAN.md` §13.3).

## Tasks

| Task | Dev agent | Dispatched | Report | Review | Ready to merge | Commit |
|---|---|---|---|---|---|---|
| T10 Services I | dev-core `a0d350508765e711c` | 2026-12-03T12:40:49Z | 2026-12-03T13:00Z | PASS, then PASS on one fix round (reviewer `a392bb591b407f2b4`) | **yes** | `f38b3cb`, `a40d321` |
| T14 Services II | dev-core `a8745fc1187447a77` | 2026-12-03T13:12:14Z | — | — | no | — |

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
- Manifest, integrated against, starting values: pending.

## Requests filed

None.

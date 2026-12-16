# Q6-ops: QA round 6 fixes

Confirmed findings from the 100-agent QA round (2026-12-16). Each was reproduced by a verifier. Fix each at its root, in the narrowest place that is correct.

## You own
- `scripts/seed_demo.py`
- `tests/seed_demo/**`

## Read
`CLAUDE.md`, the contracts each finding names, `docs/contracts/i18n.md` for any text change.

## Findings
### seed-demo-1: Interrupted demo seed leaves a DB that no re-run can repair
- Where: `scripts/seed_demo.py`:122
- Contract: scripts/seed_demo.py module docstring ("A second run changes nothing"; the refusal text "use --force to try anyway")
- What: seed() writes plants, photos and history in _seed() and sets the demo marker only in a separate transaction at the end. If _seed() fails midway (crash, error in seed_cycles), the database holds plants and no marker. A re-run without --force then refuses with 'the database holds 12 plants and no demo marker: it is not a demo database; use --force to try anyway'. With --force it fails at load_household with 'cannot be loaded here (household_loaded)' because the rooms already exist. The only way out is to delete the database by hand, and the refusal text points the user at a path that cannot succeed.
- Repro: Fresh tmp DATA_DIR. Monkeypatch scripts.seed_demo.seed_cycles to raise RuntimeError on its 5th call, call seed(settings, NOW) (raises). Restore seed_cycles, call seed(settings, NOW) again.
- Evidence: tests/e2e/qa6/seed-demo/test_qa6_seed_demo_1.py fails: E Failed: re-run refused: the database holds 12 plants and no demo marker: it is not a demo database; use --force to try anyway
- Scratch test: tests/e2e/qa6/seed-demo/test_qa6_seed_demo_1.py
- Verifier (severity low): Marker is set in a separate transaction after _seed; a mid-seed failure leaves plants without marker, and re-run (even --force) cannot recover. Dev tool, so low.
- Suggested fix: Make the refusal text honest and let a re-run recover: either write a 'seeding' marker first and, on re-run with that marker, wipe and redo (or tell the user to delete the DB file), or run _seed in one transaction. Minimum: change the refusal message to say delete the database when seeding was interrupted.


## Rules
- Every finding gets a regression test in your own tests folder that fails before your fix and passes after. The scratch tests under `tests/e2e/qa6/` are evidence only: read them, do not edit or rely on them (they are deleted after this round). If a regression can only be shown through the e2e harness, say so under Requests and name the scratch test.
- If you judge a finding wrong after reading the code and contracts, do not change code for it: say why under Deviations, citing the contract.
- English output stays as it is except where the finding is about wrong English. Ukrainian texts follow `i18n.md` §7; the apostrophe is ʼ.
- Existing tests: change an assertion only when the finding shows the asserted behaviour is the defect; list each such change under Deviations.
- Run `uv run ruff check`, `uv run mypy` and `uv run pytest -q tests/seed_demo` on what you changed.
- Finish with the dev report format from CLAUDE.md.

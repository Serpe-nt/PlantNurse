# P3 — Engine: no watering item from a decision older than the latest watering (2026-12-15)

Read /home/vaka/projects/plantnurse/CLAUDE.md first (rules for dev agents, report format). Other dev agents work at the same time in other packages: stay strictly inside the paths you own, run ruff format only on your own paths (never `ruff format src` or `tests` as a whole), and do not run `make check`. Every behaviour below gets a test that fails before your change and passes after. Never read secrets.

## Contracts
`docs/contracts/care-rules.md` §10, `decision` row, new last sentence (QA round 3 fixes, 2026-12-15); `docs/contracts/engine.md` §3 rule 8 (re-evaluation collapse) and §4.

## You own
`src/plantnurse/engine/**`, `tests/engine/**`, `tests/e2e/test_p3_no_second_watering.py` (new).

## Fix (wrong advice: a plant watered twice in one day)
After a member waters a plant through its task, care-window sync can re-create a watering item for the same plant the same day from the decision made before that watering. It stays until the plant's re-evaluation replaces the decision, and the re-evaluation can be up to 30 minutes later (`DEFAULTS.reevaluation_collapse`). N3 item 7 queued the re-evaluation, but it did not close this gap.
- **Evidence** at 511b3b1, from the noise probe: 32 re-created items in a 60-day run where everything was done on time, and 14–20 in the standard runs. Over 3 seeds, members watered the same plant a second time on the same day 13 times.
- **Trace:** MonsteraA, decision 26, occurrence 159.
- **Files:** /tmp/claude-1000/s/757701967501/scratchpad/qa4/combine/ (`numbers.txt`, `metrics.py` and its "phantoms" count, `base_*.json` and `.log`).
- **Fix at the root:** a decision made before the plant's latest `water` or `refill` care entry was recorded creates no item and keeps none open until a newer decision exists. This holds whatever the origin of the care entry: a task, a direct log, or the bot's "I watered it too".
- **Port the scenario into a repo test:** water through the task, then let a sync run before the re-evaluation; no watering item may exist.
- **Write `tests/e2e/test_p3_no_second_watering.py`:** on the real engine and services, a watering done mid-batch leaves no watering item for that plant on the Today list or in the evening reminder that day.

## Acceptance
- Tests for each case.
- Rerun `metrics.py` on the standard noise run (seed 20270301), using your tree as the code root, and report the phantom count and the same-day second waterings. Both are expected to be 0.
- `make check-scope PKG=engine`, then `uv run pytest -q -n 4 tests/contracts tests/e2e`.

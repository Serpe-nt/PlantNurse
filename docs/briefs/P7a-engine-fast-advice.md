# P7a — Engine: fast guarded advice (2026-12-15)

Read /home/vaka/projects/plantnurse/CLAUDE.md first (rules for dev agents, report format). Other dev agents work at the same time in other packages: stay strictly inside the paths you own, run ruff format only on your own paths (never `ruff format src` or `tests` as a whole), and do not run `make check`. Every behaviour below gets a test that fails before your change and passes after. Never read secrets.

## Why
The owner finds the bot slow, and the tap timing shows the Python core is the cause. `Engine.guarded_advice` (`engine/evaluation/engine.py:151`) takes 58 ms per call and was called 387 times over the measured taps: 42% of all measured time. The plant card, a care-message item, a watering and a 3-page care message each call it many times. Measurements: /tmp/claude-1000/s/757701967501/scratchpad/qa4/timing/ (summary.txt, profile.txt, tap_timing.py; run tap_timing.py with your tree as the code root to get before and after numbers).

## Contracts
`docs/contracts/care-rules.md` §5 (one guarded-advice function, re-checked when advice is shown and when a suggested task is completed), `docs/contracts/engine.md` (guarded_advice, input hash, re-evaluation).

## You own
`src/plantnurse/engine/evaluation/**`, `tests/engine/evaluation/**` (create it if missing). Another agent works in `engine/care_windows/**` and `engine/nudge_planning/**` at the same time: do not edit those.

## Build
1. **Make one call cheap.** Profile `guarded_advice` and remove waste: repeated reads of the same facts, per-call recomputation of values that only change with an event, N+1 queries.
2. **Cache with exact invalidation, if it is still needed after step 1.**
   - Advice must never be stale. Guards limit advice, and a stale "water" after a wet reading is a plant-health bug.
   - The cache key or its invalidation covers every input of the result: plant and care-state revisions, the current decision, the local date, readings and care entries, health changes, weather and rain, heating season, light, species profile, and archive state.
   - When in doubt, invalidate.
3. **Tests.**
   - An equivalence test: for a seeded household, a long random sequence of events (readings, waterings, undo, decisions, weather sync, rain, status changes, date change, profile change) checks after every step that the cached result equals a fresh uncached computation.
   - One test per invalidation source.
4. **Measure.** Report the median and p90 of `guarded_advice` per call, and of the card, care-message item, watering and 3-page taps, before and after.

## Acceptance
`make check-scope PKG=engine`, then `uv run pytest -q -n 4 tests/contracts tests/e2e`, and the before/after table.

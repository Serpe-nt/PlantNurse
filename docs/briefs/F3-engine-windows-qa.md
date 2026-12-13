# F3 — Engine (estimator, care windows) QA fixes (QA round 2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## Contracts
`docs/contracts/engine.md` rule 7 (cycle season by the cycle's start day), the Spring wake-up sentences (first feed of the season defined; per-plant error isolation), rule 5 of the windows part (`snooze_limit` None before the window opens); `docs/contracts/care-rules.md` the recurrence row (next chore counted from the later of done and due) and §7 rule 4 (at most 2 intake questions due per day across the household). All marked "(owner decision 2026-12-13, QA round)".

## You own
`src/plantnurse/engine/estimator/**`, `src/plantnurse/engine/care_windows/planner.py`, `src/plantnurse/engine/care_windows/part.py`, `src/plantnurse/engine/care_windows/constants.py`, and NEW test files under `tests/engine/` (you may also update existing tests in tests/engine/test_estimator.py and tests/engine/care_windows/test_spring.py). Another agent (F4) owns `engine/care_windows/care_days.py` and `engine/nudge_planning/**` at the same time: do not edit those. Chief-only: `domain/**`, `tests/fakes/**`, `tests/contracts/**` (list needs under Requests).

## Findings to fix (each probe becomes a regression test)
- Q2: the spring round pulls the next feed forward, a double feed 1–3 days after a real one. Probe `/tmp/claude-1000/s/757701967501/scratchpad/qa-noise/probe_mini.py`. Fix per the engine.md definition of the first feed.
- Q26 (guard): `spring_wake_up` runs first in `reconcile_occurrences` unguarded; one plant's error blocks planning for all. Isolate per plant, log identifiers and types only (no bare except).
- Q20: rest-day boundary: `estimate().ready_on` jumps 4 days at the lead point while `cycle_estimates` keeps the old date. Probe `/tmp/claude-1000/s/757701967501/scratchpad/qa-care/test_b.py`. Fix per rule 7.
- Q9: chores done early come back too soon (rotate about weekly instead of 14 days). Evidence `/tmp/claude-1000/s/757701967501/scratchpad/qa-noise/probe_noise3.py` (run C, long). Fix: the next chore is counted from the later of when it was done and the previous one's due day.
- Q18: skipped intake questions return 7–11 at once. Fix: spread intake questions, at most 2 due per day across the household, excess to the next day with room, stable order by plant ID (like calibration checks).
- Q8 (engine side): `snooze_limit` must be None while today < earliest_on.

## Acceptance criteria
1. Each finding has a regression test that fails before and passes after.
2. Existing engine tests pass (update only those asserting the old behaviour, and say which).

## Verification
`make check-scope PKG=engine` (about 7 minutes).

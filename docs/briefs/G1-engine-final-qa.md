# G1 — Engine, final QA round (2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## Contracts (amended, marked "final QA round")
`docs/contracts/care-rules.md` §7 rule 1 (back-off with one shared phase; each item's start day is the later of its latest day or snoozed_until and its local creation day; intake questions ride along), rule 4 (at most 2 intake questions per care message), rule 5 (evening reminder: a healthy plant's item only on its start day; ride-along items never); `docs/contracts/engine.md` windows rule 5 (snooze_limit None while today < earliest_on in any state), the Spring wake-up retry sentence, the care_days signature line.

## You own
`src/plantnurse/engine/**`, `tests/engine/**`, `tests/fakes/engine.py` and `tests/contracts/engine.py` (parity and conformance; the Chief delegates them to you for this task), and assertions in `tests/e2e/**` that encode the old behaviour (list each one you change). If the permission system refuses a fake or contracts edit, list the exact change under Requests.

## Findings to fix
Each hunter probe named below lives in the scratchpad, which may not survive; port each scenario into a regression test in the repository (it must fail before your change and pass after).
- E1/N1 (medium): the back-off is per item, so 3 or more stale items (or one plant's staggered chores) make every day a care day. Probes `/tmp/claude-1000/s/757701967501/scratchpad/qa2-engine/test_p7.py`, `test_p6.py`, `/tmp/claude-1000/s/757701967501/scratchpad/qa2-noise/probe_pure.py` (and the long `/tmp/claude-1000/s/757701967501/scratchpad/qa2-noise/probe.py` with QA_START=2027-10-12 QA_DAYS=60 QA_IGNORED=Pothos,AloeBig as a manual check). Implement the shared phase exactly as §7 rule 1 says; keep it pure (Upcoming and the planner share `care_days`). A single item must still give L, L+1, L+2, L+5, L+8.
- E2 (medium): evening reminder goes out for ride-along items on a non-care day (`planner.py` evening_reminder `must`). Probe `/tmp/claude-1000/s/757701967501/scratchpad/qa2-engine/test_p1.py`. Also assert reminders in the existing ride-along test.
- E3: intake questions make care days and all ignored ones show together (`test_p6.py`). Intake questions ride along; one care message carries at most 2 intake questions (earliest due, then plant ID).
- E4: an item created already overdue is silent up to 2 days and never gets a reminder (`test_p2.py::test_created_overdue`). Start day per rule 1 (you may add a keyword argument to care_days for creation days; report the final signature).
- E5: snooze_limit offers a snooze on a snoozed item before its day (`test_p5.py`): drop the open-only condition in `part.py` and in the fake.
- E6: a spring retry re-pulls a feed a member skipped (`test_p8.py`): keep the woken plant IDs with the marker and skip them on retry.

## Acceptance criteria
1. A regression test per finding; the three-staggered-items case is also a conformance case in `tests/contracts/engine.py` that passes for the real engine and the fake.
2. `make check-scope PKG=engine` passes; `uv run pytest -q -n 4 tests/contracts tests/e2e/care_nudges` passes.

## Verification
As above. Re-run the hunter probes you ported and report what they print.

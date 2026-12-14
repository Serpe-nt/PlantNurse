# G3 — Services, final QA round (2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## Contracts
`docs/contracts/services.md` Inventory rule 8 (the downgrade guard holds for every fact-state write, including `Tasks.complete` not_now; event only when an intake question is resolved), Tasks rule 6 (`not_open_yet` in any state; a snoozed one's earliest_on is its snoozed_until).

## You own
`src/plantnurse/services/**`, `tests/services/**`, `tests/fakes/services.py`, `tests/contracts/services.py` (delegated for this task; if refused, list the exact change under Requests).

## Findings to fix
Each hunter probe named below lives in the scratchpad, which may not survive; port each scenario into a regression test in the repository (it must fail before your change and pass after).
- S1: the fake resolves intake questions on `skipped` and `asked`; the real service only on answered or unknown. Probe `/tmp/claude-1000/s/757701967501/scratchpad/qa2-services/test_diff3.py`. Fix the fake; add a conformance case.
- S2: `Tasks.complete(not_now)` on an intake question downgrades an answered fact (`tasks.py:547` calls `set_fact` directly). Probe `/tmp/claude-1000/s/757701967501/scratchpad/qa2-services/test_facts.py::test_s1_not_now_on_answered`. Move the guard into `set_fact` (`ops.py` ~202) so every path has it; same in the fake.
- S3/E5: re-snoozing a snoozed item to an earlier day moves earliest_on earlier. Probe `/tmp/claude-1000/s/757701967501/scratchpad/qa2-services/test_snooze.py::test_resnooze_earlier`. Refuse `not_open_yet` whenever today < earliest_on, in any state, real and fake; update the existing re-snooze test to the rule.
- S5: add a conformance case for rule 8's intake exception (a downgrade naming an open question resolves it, event with state answered; a repeat raises Conflict occurrence_not_open).

## Acceptance criteria
1. A test per finding; conformance passes for real and fake.
2. `make check-scope PKG=services` and `uv run pytest -q -n 4 tests/contracts` pass.

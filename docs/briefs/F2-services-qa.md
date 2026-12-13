# F2 — Services QA fixes (QA round 2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## Contracts
`docs/contracts/services.md`: Inventory rule 8 (`set_fact_state` never moves answered to skipped or unknown), rule 4 end (an explicit size word clears a stale typed diameter), rule 5 end (clearing the plant height recomputes the canopy), Tasks rule 6 (`Refused("not_open_yet")` before the window opens). All marked "(owner decision 2026-12-13, QA round)".

## You own
`src/plantnurse/services/**`, `tests/services/**`, and for parity `tests/fakes/services.py` and `tests/contracts/services.py`. If the permission system refuses an edit to the fake or the conformance suite, stop that part and list the exact change under Requests.

## Findings to fix (each probe becomes a regression test)
- Q7 (services side): `set_fact_state` downgrades answered to skipped. Probe `/tmp/claude-1000/s/757701967501/scratchpad/qa-services/test_regress.py`. Fix per rule 8; grep every caller of `set_fact_state` in src and report any that relied on a downgrade.
- Q8 (services side): `Tasks.snooze` on a future-dated item (spring repot fix) sets earliest_on to tomorrow. Probes `/tmp/claude-1000/s/757701967501/scratchpad/qa-webops/test_probe_web3.py`, `test_probe_web4.py`. Fix per Tasks rule 6.
- Q22: clearing `plant_height_cm` leaves the derived canopy (`/tmp/claude-1000/s/757701967501/scratchpad/qa-services/test_stand.py`); an explicit `pot_size` keeps a stale typed diameter (`/tmp/claude-1000/s/757701967501/scratchpad/qa-services/test_diff.py`).
- Q27: `FakeInventory.update_facts` emits `plant_facts_changed` on a no-op and lists given rather than changed fields, unlike the real service (`/tmp/claude-1000/s/757701967501/scratchpad/qa-services/test_diff.py`). Fix the fake for parity and add a conformance case.

## Acceptance criteria
1. Each finding has a test that fails before and passes after, against the real service and (through conformance) the fake.
2. Existing tests pass.

## Verification
`make check-scope PKG=services` and `uv run pytest -q -n 2 tests/contracts`.

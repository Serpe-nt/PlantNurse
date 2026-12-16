# P8 (ai): keep humidity_need out of the daily-decision state

Track: ai. One small fix.

## Why
`EvaluationState` gained `humidity_need: HumidityNeed | None` (`src/plantnurse/domain/engine.py`). Chore planning reads it; the engine's input hash leaves it out (`docs/contracts/engine.md`: "read by chore planning only, never sent to the advisor"). `state_text` in `src/plantnurse/ai/decision.py` dumps the whole state except `guards`, so the field now reaches the daily-decision request. Two wire snapshot tests fail: `tests/ai/audit/test_all_routes.py::test_the_route_as_wired[daily_decision]` and `tests/ai/decisions/test_wire_decisions.py::test_daily_decision_wire_snapshot`.

## Do
1. In `state_text`, leave `humidity_need` out together with `guards` (`docs/contracts/ai-routes.md` daily_decision rule 2).
2. Do not regenerate any snapshot. The existing snapshots must pass unchanged; that is the proof the wire is as before.
3. Add a test that a state with `humidity_need` set to each value gives the same state text as with `None`.

## You own
- `src/plantnurse/ai/decision.py`
- `tests/ai/decisions/` (a new test file or an existing one)

## Read
`CLAUDE.md`, `docs/contracts/ai-routes.md` (daily_decision section), `docs/contracts/engine.md` (the EvaluationState block and the input hash).

## Acceptance
- `make check-scope PKG=ai` passes, with the two snapshot tests above green and no snapshot file changed (`git status tests/ai` shows only your new or edited test file).
- The new test fails if `humidity_need` is put back in the state text.

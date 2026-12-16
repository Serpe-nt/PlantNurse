# Q5-engine: QA round 5 fixes

Track: engine. Every finding below was confirmed by an independent verifier (QA round 5, 2026-12-16). Fix each at its root, in the narrowest responsible place.

## You own
- `src/plantnurse/engine/**`
- `tests/engine/**`

## Read
`CLAUDE.md`, and the contracts each finding names (docs/contracts/). Contract lines marked "(QA round 5, 2026-12-16)" are new rulings for this round.

## Do
1. For each finding: reproduce it, fix it, and add a permanent regression test in your own tests folder that fails before the fix. A scratch test named below may be copied and adapted; the scratch folder `tests/e2e/qa5/` is deleted after this round, so nothing may import from it.
2. If you think a finding is wrong or its suggested fix breaks a contract, do not fix it: say so under Deviations, with the contract line.
3. Other agents fix other packages at the same time in this tree. Touch nothing outside your owned paths, and run only your package's checks.

## Acceptance
- Every finding below: fixed with a regression test, or argued under Deviations.
- `make check-scope PKG=engine` passes.

## Findings
### care-windows-2 (low): Tie between a decision and a watering is treated as watered, contrary to the docstring

File: src/plantnurse/engine/care_windows/planner.py:233 · Contract: docs/contracts/care-rules.md §10 decision row (a decision made before the latest watering entry was recorded creates no item; tie rule documented in _watered_since)

What happens: _watered_since's docstring says 'A tie counts as older: ... that decision is the newer one', but the comparison is e.recorded_at >= made_at, so a watering recorded at the same instant as the decision drops the decision. The code and its own docstring disagree. Only reachable on exact timestamp ties (e.g. ManualClock tests or same-instant writes).

Repro: Read _watered_since: `any(e.kind in (CareKind.water, CareKind.refill) and e.recorded_at >= made_at ...)` against the docstring 'A tie counts as older'. Not run.

Finder's evidence: planner.py _watered_since: `e.recorded_at >= made_at` vs docstring 'A tie counts as older'

Verifier: The docstring says a tie counts as older (that decision is the newer one) but the code uses >=, so a tie drops the decision. Code and docstring disagree. Reachable only on exact timestamp ties, such as ManualClock; the contract does not define ties, so it is minor.

Verifier's evidence: planner.py _watered_since: `e.recorded_at >= made_at` vs docstring.

Suggested fix: Change >= to > in _watered_since if the docstring is right. If the code is right, correct the docstring. Add a tie test.

### job-runner-1 (low): run_now ignores the attempt limit for a run left running twice

File: src/plantnurse/engine/job_runner/runner.py:324 · Contract: docs/contracts/engine.md JobRunner rule 2 (a run key with a run record is never run again, except one retry of a run left running by a restart); rule 7 (run_now honours the current run key)

What happens: _consider() (lines 216-220) marks a run with attempts >= JOB_MAX_ATTEMPTS as interrupted and does not retry it. run_now() checks only whether the record is running and not in flight, then relaunches it via _launch(retry=True). _begin() increments attempts, so a job already interrupted twice is started a third time and the limit is not enforced. No src/ caller of run_now was found (only tests), so the production impact today is nil; it is a contract gap in a manual entry point.

Repro: Harness test: run one day (run_day), set the engine.plan:<day> job_runs row to outcome running, attempts 2, finished_at None, then call JobRunner.run_now('engine.plan', clock.now()). The row ends with attempts 3 and the job body runs again.

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/job-runner/test_qa5_job_runner_2.py

Finder's evidence: assert row.attempts == 2 fails: 'run_now started a third attempt: attempts=3' (tests/e2e/qa5/job-runner/test_qa5_job_runner_2.py:29). Code: runner.py:216 `if existing is not None and existing.attempts >= JOB_MAX_ATTEMPTS` exists only in _consider; run_now at 324-332 has no such check.

Verifier: engine.md JobRunner rule 2 allows one retry of a run left running. _consider enforces JOB_MAX_ATTEMPTS, but run_now relaunches a running record with retry=True and no attempts check, so a third attempt starts. No src caller uses run_now today, so the impact is low.

Verifier's evidence: runner.py:216 has the attempts check in _consider only. run_now (about line 324) goes straight to _launch(retry=existing is not None). I did not re-run the scratch test, but the code shows it plainly.

Suggested fix: In run_now, before _launch, if existing is not None and existing.attempts >= JOB_MAX_ATTEMPTS, call _finish with JobOutcome.interrupted and return that outcome. Reuse the _consider logic.

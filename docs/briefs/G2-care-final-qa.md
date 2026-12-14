# G2 — Care, final QA round (2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## Contracts
`docs/contracts/care-advisor.md` §2.2 rule 6 (a dismissal of a diagnosis-noticed risk holds 90 days whatever the measured trigger says, and blocks both a diagnosis and a measured trigger meanwhile), rule 4, §6 rule 5b.

## You own
`src/plantnurse/care/**`, `tests/care/**`, `tests/fakes/care_advisor.py` and `tests/contracts/care_advisor.py` (the Chief delegates them for this task). If an edit there is refused, list the exact change under Requests.

## Findings to fix
Each hunter probe named below lives in the scratchpad, which may not survive; port each scenario into a regression test in the repository (it must fail before your change and pass after).
- C1 (medium): a dismissed diagnosis-noticed risk reopens after any evaluation plus a new diagnosis, and the amount is tuned up again. Probe `/tmp/claude-1000/s/757701967501/scratchpad/qa2-care/test_a.py::test_h1_dismissed_diag_risk_reopens_after_any_eval`. Implement rule 6's new sentence (store the dismissal date in the hold; the 90 days is a constant with a one-line note). The test must run an evaluation between the dismissal and the second diagnosis.
- C2: a risk photo stays open during an episode after its risk closes (`recovery.py` ~352-361, cancel branch after the episode skip). Probe `test_a.py::test_risk_photo_stays_when_risk_closes_in_episode`.
- C3: conformance and fake. Add an optional `risks_noticed` argument to the harness `diagnose` in both the fake harness (`tests/fakes/care_advisor.py`) and the real arranger used by `tests/care` conformance, then add conformance cases for: a diagnosis never opens `outgrown_pot` (Q4); a diagnosis does not reopen a risk held by a dismissal, with an evaluation in between (Q10, C1); the drainage-unknown note is never tuned up (Q21). Make the fake follow C1 (90-day hold for noticed risks, also for non-modelled kinds) and date the fake's `outgrown_pot` fix with the household's dark months like the real code, not `fallback_dark_months(None)`. The fake does not model photo requests; say so in its module docstring.

## Acceptance criteria
1. Regression tests for C1 and C2; the conformance cases pass for the real advisor and the fake.
2. `make check-scope PKG=care` and `uv run pytest -q -n 4 tests/contracts` pass.

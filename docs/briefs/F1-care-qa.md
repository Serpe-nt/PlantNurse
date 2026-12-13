# F1 — Care QA fixes (QA round 2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## Contracts
`docs/contracts/care-advisor.md`: §2.1 `outgrown_pot` row (a repot closes it whatever the trigger state), §2.2 rule 4 (holds respected; `outgrown_pot` never from a diagnosis), §3 rule 2b (drainage-unknown note uses min(a, 1.0)), §6 new rule 5b (one photo request per plant; late requests due today). All marked "(owner decision 2026-12-13, QA round)".

## You own
`src/plantnurse/care/**`, `tests/care/**`. Chief-only (do not edit; list needs under Requests): `domain/**`, `tests/fakes/**`, `tests/contracts/**`.

## Findings to fix (each probe becomes a regression test in tests/care/)
- Q3: ignored progress photo requests pile up (4–5 open per plant). Probe `/tmp/claude-1000/s/757701967501/scratchpad/qa-noise/probe_mini2.py`. Fix per rule 5b: at most one open photo_request per plant; a new one supersedes the open ones; no risk photo while an episode is active (this also fixes the known "risk photo beside the episode photo").
- Q11: risk photos created up to 29 days overdue. Probe `/tmp/claude-1000/s/757701967501/scratchpad/qa-care/test_d.py` (test_deploy_burst_risk_photo, test_reanchor). Fix: due on the day created when later than the nominal due; key keeps the nominal date.
- Q4: a diagnosis-noticed `outgrown_pot` with no plant height never closes, even after a repot. Probe `/tmp/claude-1000/s/757701967501/scratchpad/qa-care/test_a.py::test_diag_noticed_outgrown_without_height`. Fix: `open_noticed` never opens `outgrown_pot`; a repot after opening closes an open `outgrown_pot` whatever the judgement (resolved + hold).
- Q10: a repeat diagnosis re-opens a held risk right after a repot or dismissal. Probe `/tmp/claude-1000/s/757701967501/scratchpad/qa-care/test_d.py::test_diag_reopens_after_repot`. Fix: `open_noticed` skips kinds with an active hold.
- Q21: drainage-unknown note uses min(a, 1.0).

## Acceptance criteria
1. Each finding above has a test that fails before your change and passes after.
2. Existing care tests pass (update only those that asserted the old behaviour, and say which).
3. Under Requests, list exactly what `FakeCareAdvisor` must change for parity (the Chief makes those edits).

## Verification
`make check-scope PKG=care`.

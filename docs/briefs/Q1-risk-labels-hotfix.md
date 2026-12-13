# Q1 hotfix — every standing risk kind has a label (QA 2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## Problem
`StandingRiskKind.outgrown_pot` (added in 623d167) has no entry in two tables indexed directly by risk kind, so the plant card image fails with KeyError at `render/card.py:229` (`theme.RISK_LABEL[k]`), and the Health report screen crashes at `bot/insights/health_report.py:106` (`RISK_WORD[r.kind]`). Probes: `/tmp/claude-1000/s/757701967501/scratchpad/qa-ai/p2_card.py`, `/tmp/claude-1000/s/757701967501/scratchpad/qa-ai/p3_report.py`.

## You own
- `src/plantnurse/render/theme.py` (RISK_LABEL only) and a new test file under `tests/render/`.
- `src/plantnurse/bot/insights/health_report.py` (RISK_WORD only) and a new test file under `tests/bot/insights/`.

## Acceptance criteria
1. `RISK_LABEL[StandingRiskKind.outgrown_pot] = "Outgrown pot"` (same style as the others).
2. `RISK_WORD[StandingRiskKind.outgrown_pot] = "outgrown its pot"` (same style as the others).
3. An exhaustiveness test in each package: the table's keys equal `set(StandingRiskKind)`, so a future kind fails the test.
4. A test that builds the plant card with `risks=(StandingRiskKind.outgrown_pot,)` and one that renders the report risk lines with an `outgrown_pot` ReportRisk; both succeed.

## Verification
`make check-scope PKG=render` and `make check-scope PKG=bot`.

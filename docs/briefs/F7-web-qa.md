# F7 — Mini App QA fixes (QA round 2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## Contracts
`docs/contracts/web-api.md` (PlantFactsOut), `docs/contracts/engine.md` windows rule 5 (snooze offered only from `Engine.snooze_limit`).

## You own
`src/plantnurse/web/**`, `webapp/src/**`, `tests/web/**`.

## Findings to fix
- Q24: `PlantDetail.tsx` rounds sizes to one decimal (14.25 shows 14.3), shows nothing for a pot height without a diameter, and lists the plant height row after "Added by". Show sizes as typed (trim trailing zeros, at most 2 decimals), show "16 cm deep" when only the height is known, and put the plant height row right after the Pot row.
- Q8 (web side): `web/screen_models.py:318` `snooze_to` must come only from `Engine.snooze_limit` (None while the window has not opened; F3 changes the engine). Confirm it does; if it re-derives the rule, change it to read the engine's answer. Probe `/tmp/claude-1000/s/757701967501/scratchpad/qa-webops/test_probe_web3.py`.

## Acceptance criteria
1. vitest tests for the three display cases; a web test that a future-dated item has no `snooze_to` when the engine says None.
2. Existing web tests pass.

## Verification
`make check-scope PKG=web` and `make check-web`.

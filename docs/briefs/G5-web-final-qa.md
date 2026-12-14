# G5 — Mini App, final QA round (2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## You own
`webapp/src/**`.

## Finding
W2/S4: `webapp/src/care/hooks.ts` REFUSED map lacks `not_open_yet` (`Tasks.snooze` now refuses an item whose window has not opened, in any state), so a stale snooze shows the raw code. Add `not_open_yet: 'This task is not due yet.'` with a vitest case.

## Verification
`make check-web`.

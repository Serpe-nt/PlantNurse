# P7c — Care: fast room patterns (2026-12-15)

Read /home/vaka/projects/plantnurse/CLAUDE.md first (rules for dev agents, report format). Other dev agents work at the same time in other packages: stay strictly inside the paths you own, run ruff format only on your own paths (never `ruff format src` or `tests` as a whole), and do not run `make check`. Every behaviour below gets a test that fails before your change and passes after. Never read secrets.

## Why
The owner finds the bot slow. The Today screen takes 134 ms in-process, and 72 ms of it is `CareAdvisor.room_patterns` (`care/advisor.py:65`). The household behind that number has 12 plants and 66 items due. Measurements: /tmp/claude-1000/s/757701967501/scratchpad/qa4/timing/ (summary.txt, profile.txt, tap_timing.py; run tap_timing.py with your tree as the code root to get before and after numbers).

## Contracts
`docs/contracts/care-advisor.md` (room_patterns).

## You own
`src/plantnurse/care/**`, `tests/care/**`.

## Build
Make `room_patterns` fast without changing its result. Look for N+1 queries, repeated reads and per-plant recomputation. If you cache anything, its invalidation must be exact, with a test per source. Add an equivalence test: the result must equal the old computation on a seeded household. Report the before and after median of `room_patterns` and of the Today tap.

## Acceptance
`make check-scope PKG=care`.

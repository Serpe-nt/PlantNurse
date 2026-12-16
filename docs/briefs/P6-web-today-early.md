# P6 — Web: Today leaves out early decision items (2026-12-15)

Read /home/vaka/projects/plantnurse/CLAUDE.md first (rules for dev agents, report format). Other dev agents work at the same time in other packages: stay strictly inside the paths you own, run ruff format only on your own paths (never `ruff format src` or `tests` as a whole), and do not run `make check`. Every behaviour below gets a test that fails before your change and passes after. Never read secrets.

## Contracts
`docs/contracts/web-api.md`, the Today endpoint rule 1 (filtered by `Occurrence.on_today_list(today)`); `docs/contracts/services.md` (`Occurrence.on_today_list`, already in `domain/services.py`); `docs/contracts/care-rules.md` §7 rule 2 (owner decision 2026-12-15, combined care days).

## You own
`src/plantnurse/web/**`, `tests/web/**`.

## Build
The Mini App Today endpoint leaves out occurrences for which `Occurrence.on_today_list(today)` is false: an early decision watering or check (origin `decision`, before its due day). Counts derived from the same list (for example `due_today` and `must_do_today` on the dashboard, if they use `Tasks.due_on(today)`) follow the same rule. Every other item is unchanged. Tests: an early decision item is absent the day before its due day and present on its due day; a chore inside its window stays listed.

## Acceptance
`make check-scope PKG=web`.

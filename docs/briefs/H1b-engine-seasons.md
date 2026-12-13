# H1b — Engine: intervals stretch before the dark months; spring wake-up round (owner decision 2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## Contracts
- `docs/contracts/engine.md` rule 7 (Estimator): the sentence on `is_rest_day`; T35 rule 1: the "Spring wake-up" sentences.
- `docs/contracts/light-weather.md` §2.12: `growing_start`, `is_rest_day` (already in `plantnurse.domain.light_weather`; use them, do not change them).
- `docs/contracts/care-rules.md` §11 rule 7 (Seasons).

## You own
- `src/plantnurse/engine/**`, `tests/engine/**`. `tests/fakes/**`, `tests/contracts/**` and `domain/**` are Chief-only: if the engine fake needs a change for parity, list it exactly under Requests.

## Acceptance criteria
1. The estimator picks the rest-month base interval for a day when `is_rest_day(day, dark_months)` is true (dark months from `Weather.dark_months()`, else `fallback_dark_months(latitude)` as today). Test with dark months Oct–Mar: the day it uses for the season on 2026-09-17 gives the rest interval, on 2026-09-16 the growing interval; the learned factor and every other factor are unchanged.
2. Spring wake-up: on the first evaluation on or after the growing start reached from a dark month, once per year (marker `spring:<year>` in `package_state`), every active plant's open `repot_check` due within the next 180 days, and the first `feed` of the feeding season for plants whose feeding months include that month, are re-dated to that day with their usual windows. Tests with dark months Oct–Mar and 2027-04-01: a `repot_check` due 2027-08-01 moves to 2027-04-01; one due 2027-11-01 does not move; one already due on or before 2027-04-01 does not move; a plant whose feeding months exclude April keeps its feed; a second evaluation the same year changes nothing; downtime (first evaluation on 2027-04-03) still runs it once, re-dating to that day.
3. Feeding guards still apply: a stressed plant's feed is held as before.
4. The existing engine and care-window tests keep passing; nothing else is re-dated.

## Verification
`make check-scope PKG=engine`.

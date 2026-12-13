# H1a — Care: learned amount, outgrown pot, room patterns, photos by severity (owner decision 2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## Contracts
- `docs/contracts/care-advisor.md`: protocol block (`room_patterns`); §2.1 row `outgrown_pot`; §2.2 rule 3 (its fix occurrence date) and rule 10 (its texts); new §2.3 Room patterns; §3 `Technique` fields `amount_factor`, `amount_note` and rule 2b; §6 rule 3 (repot kept for `outgrown_pot`), rule 5 (episode photo cadence and new text), new rule 5a (risk photo); §9 `care.daily`; §10; §12 rule 12.
- `docs/contracts/domain.md`: `StandingRiskKind` gains `outgrown_pot`.
- `docs/contracts/light-weather.md` §2.12: `growing_start`, `is_rest_day`.

## You own
- `src/plantnurse/care/**`, `tests/care/**`.

Done by the Chief (do not edit): `StandingRiskKind.outgrown_pot` (last member); `growing_start`, `is_rest_day` and `REST_LEAD_DAYS` in `plantnurse.domain.light_weather` (tested in `tests/domain/light/test_seasons.py`); `Technique.amount_factor` and `amount_note` (defaults 1.0 and None), `RoomPattern`, `RoomPatternCause` and `CareAdvisor.room_patterns` in `plantnurse.domain.care_advisor`; `FakeCareAdvisor.room_patterns` returning `arranged_patterns`. The Chief also brings the fake's technique and risks to parity and adds conformance rule 12 after your report: list under Requests exactly what the fake must do to match you.

## Acceptance criteria
1. Use `growing_start` for the `outgrown_pot` fix date (dark months from `Weather.dark_months()`, else `fallback_dark_months(latitude)`, as the care package does elsewhere).
2. Learned amount (§3 rule 2b). Tests: medium soil pot, drainage yes, average sensitivity, one `dries_too_fast` gives 450–750 ml and "Amount tuned up 15%: it dried out early before."; one `chronically_wet` gives 350–550 ml and "Amount tuned down 15%: the soil stayed wet too long."; a dismissed risk is not counted; risks opened before the latest non-voided `repot` care entry are not counted; three `dries_too_fast` clamp at 1.5 ("up 50%"); an open `outgrown_pot` caps a at 1.0; `measured_small` caps a at 1.0; bark, reservoir and water culture keep `amount_factor` 1.0 and no note; no risks gives 1.0 and `None`.
3. `outgrown_pot` (§2.1, §2.2): opens when plant height > 3 × pot diameter (diameter, else nominal), not at exactly 3×, never with pot size unknown and no diameter, never for water culture; closes `condition_gone` when false; a repot care entry after opening closes it `resolved` and holds it closed while the trigger keeps holding (the hold ends the first time the trigger does not hold); its fix occurrence is due today outside the dark months and on `growing_start` inside them; its texts as in rule 10. A recovery `repot` step is kept when it is open.
4. Room patterns (§2.3): signs from symptoms and status changes in 14 days; at least 2 plants; outdoor rooms never; each cause, including ties in the stated order, `dry_heated_air` with the heating season on, `NotAvailable` counting as off, and `unknown`; `NotFound("room", id)`; ordering by room; no write, event or occurrence.
5. Episode photos (§6 rule 5): first due on episode day 7 while critical and 14 while stressed; each next one by the status on the day it is created; payload text "Progress photo, same angle as last time."; none once healthy.
6. Risk photos (§6 rule 5a): monthly for a healthy plant with a qualifying open risk; first due 30 days after the earliest such risk still open opened; idempotency key with the due date (a daily run repeated creates no duplicate); none while stressed or critical; none for the excluded kinds; an open one is cancelled when no qualifying risk remains open.
7. Conformance rule 12 (care-advisor.md §12) holds for the real advisor; test it in `tests/care/` until the Chief adds it to the suite.

## Verification
`make check-scope PKG=care`,. If a test outside your paths fails only because it lists every `StandingRiskKind` or quotes the old weekly-photo text, do not edit it: name it under Requests.

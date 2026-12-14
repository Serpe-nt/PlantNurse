# K1 — Care and services leftovers (QA round 3, 2026-12-14)

Read /home/vaka/projects/plantnurse/CLAUDE.md first (rules for dev agents, report format). Several dev agents work at the same time in other packages: stay strictly inside the paths you own, run ruff format only on your own paths (never `ruff format src` or `tests` as a whole), and do not run `make check`. Port every scenario named below into a regression test in the repository (it must fail before your change and pass after). Never read secrets.

## Contracts
`docs/contracts/care-advisor.md` §2.1 `outgrown_pot` row (a repot counts when it happened on or after the local day the risk opened), §2.3 room patterns; `docs/contracts/services.md` Inventory rules 4, 5, 8.

## You own
`src/plantnurse/care/**`, `tests/care/**`, `src/plantnurse/services/**`, `tests/services/**`, `tests/fakes/care_advisor.py`, `tests/contracts/care_advisor.py`, `tests/fakes/services.py`, `tests/contracts/services.py` (the Chief delegates the fakes and conformance files to you for this task; if an edit there is refused, list the exact change under Requests).

## Items
1. C4: `care/risks.py` `_repotted_since` compares `recorded_at >= opened_at`, so a repot logged today with a date a year ago closes `outgrown_pot`. Use the repot's `happened_at` local date >= the risk's opened local date, real and fake; add a conformance case (backdated repot does not close; same-day repot closes).
2. The fake care advisor's dated `diagnosis_holds` (and `holds`) must be cleared when a plant is purged, like the real `on_purged`; check and fix, with a test.
3. Room patterns: add a test for `cold_draught` as the cause (the tie order is radiator, cold_draught, too_dark, scorch_risk, then dry_heated_air); check a pattern never lists archived plants (the bot once showed "()" when all were archived) and fix if it can.
4. `technique_for` reads every care entry of the plant on each call (QA Q26). Narrow the reads with the existing `Care.entries` arguments (`since`, etc.) where that keeps the same result; do not change any protocol. If it cannot be narrowed without a protocol change, say so.
5. `Inventory._answer_facts` has no answered-fact downgrade guard of its own (safe today because callers pass `answered`); make it go through the same guard as `set_fact` so a future caller cannot bypass rule 8.
6. Fake parity of size validation: the fake Inventory accepts values the real service refuses (a 9 m canopy in a 2.5 m room was reported). Compare `set_height`, `place`, `update_facts` validation (`validate_position`, `check_sizes`) real vs fake and align the fake; add a conformance case for a canopy above the room height.

## Verification
`make check-scope PKG=care`, `make check-scope PKG=services`, `uv run pytest -q -n 4 tests/contracts`.

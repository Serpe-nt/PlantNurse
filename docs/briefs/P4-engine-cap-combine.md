# P4 — Engine: per-plant cap, combined care days, withdrawn chores (2026-12-15)

Read /home/vaka/projects/plantnurse/CLAUDE.md first (rules for dev agents, report format). Other dev agents work at the same time in other packages: stay strictly inside the paths you own, run ruff format only on your own paths (never `ruff format src` or `tests` as a whole), and do not run `make check`. Every behaviour below gets a test that fails before your change and passes after. Never read secrets.

## Contracts
- `docs/contracts/nudges.md` §3 rules 1, 6 and 11 (new), §6 rule 4 and §9 (`DEFAULTS.items_per_plant`).
- `docs/contracts/care-rules.md` §7 rules 2 and 11 and §10 (`decision` and `recurrence` rows).
- `docs/contracts/engine.md` §4 rule 1.
- `docs/contracts/services.md` (`Occurrence.on_today_list`).
- `docs/proposals/combine-care-days.md`: the reasoning, the numbers, and the prototype diff to start from.
- Already in `domain/` and `config.py` (Chief): `MoreLink`, `RoomGroup.more`, `Occurrence.on_today_list`, `DEFAULTS.items_per_plant`.
- All tagged "(owner decision 2026-12-15, ...)".

## You own
`src/plantnurse/engine/**`, `tests/engine/**`, `tests/e2e/test_p4_cap_and_combine.py` (new), and (delegated) `tests/fakes/engine.py`, `tests/contracts/engine.py`.

## Build
1. **Per-plant cap in content.**
   - Care-message and evening-reminder content give each plant at most 3 items, ranked as nudges §3 rule 11 says. The rest go into one `MoreLink` for the plant in the `more` of its room's `rooms` group.
   - The output is deterministic.
   - Soil-walk links and cadence questions are outside the cap.
2. **Lapse counts only shown items.** An item inside a `MoreLink` is not shown, so it is not an ignored round. Content stored before this change has no `more`, and all its items count as shown.
3. **Combined care days.**
   - A skip decision that no guard made gives its watering or check from the earliest window day. The kind comes from `Engine.guarded_advice` (check first or water), not from the plant's status alone (proposal risk 4).
   - P3's rule holds: a decision older than the latest watering gives nothing.
   - `Engine.upcoming` must agree with planning.
   - Rerun the probe (`/tmp/claude-1000/s/757701967501/scratchpad/qa4/combine/metrics.py`, perfect and standard runs, settings in `numbers.txt`) and report a table like the proposal's. Expected: about 21 care days in the perfect run; zero waterings before their window; zero early drought-tolerant or stressed waterings; zero phantoms.
4. **Withdraw chores that no longer apply.** At the next planning, an open recurrence chore whose kind no longer applies (`_chore_applies`, for example humidity care after the heating season ends) is superseded by the system. It never lapses and never raises a cadence question.
5. **End-to-end** `tests/e2e/test_p4_cap_and_combine.py`, on the real engine, services and bot sink.
   - The owner's case: one new plant whose watering, soil check, rotate, clean leaves, pest check, repot check and humidity care are all due on one day. The delivered care message shows 3 items for it plus one More link holding the rest. Completing an item from the More list re-renders the page.
   - A combined-day case: two average plants due one day apart get one care message, not two.

6. **Follow-up from the P1 review:** add a test that purging a plant removes its `cadence_chosen` keys.

## Acceptance
Tests for every item. `make check-scope PKG=engine`, then `uv run pytest -q -n 4 tests/contracts tests/e2e`.

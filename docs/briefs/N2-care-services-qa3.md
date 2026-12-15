# N2 — Care and services: QA round 3 fixes (2026-12-15)

Read /home/vaka/projects/plantnurse/CLAUDE.md first (rules for dev agents, report format). Several dev agents work at the same time in other packages: stay strictly inside the paths you own, run ruff format only on your own paths (never `ruff format src` or `tests` as a whole), and do not run `make check`. Port every scenario named below into a regression test in the repository (it must fail before your change and pass after). Never read secrets.

## Contracts
`docs/contracts/services.md` (Inventory rules 3 and 9, Household rules 2–3 with the new ValidationFailed codes, Care undo), `docs/contracts/care-advisor.md` §2.1 outgrown_pot (repot voided later) and §2.2 rule 3 (pest watch ends with new_to_home), `docs/contracts/care-rules.md` §7 rule 11. Each finding names a probe in the scratchpad; port the decisive scenario into a repo test.

## You own
`src/plantnurse/care/**`, `src/plantnurse/services/**`, `tests/care/**`, `tests/services/**`, and (delegated for this task) `tests/fakes/services.py`, `tests/contracts/services.py`, `tests/fakes/care_advisor.py`, `tests/contracts/care_advisor.py`.

## Fix
1. **Undo on an archived plant reopens an occurrence** (`services/care_tasks/care.py:400`): voiding the entry is fine, but no occurrence of an archived plant is reopened (Inventory rule 7). Probe: /tmp/claude-1000/s/757701967501/scratchpad/qa3/h2/p8b_undo_after_archive.py.
2. **Pest watch never ends** (default the owner will confirm): when the `new_to_home` risk closes, end the watch `cancelled` and cancel its open inspection (`care/risks.py:386` excludes new_to_home today; `care/pests.py` `_cancel_open`). Probe: /tmp/claude-1000/s/757701967501/scratchpad/qa3/h4/p10a_pest_watch_care.py.
3. **Fake parity**, each with a conformance case that runs against real and fake:
   - the fake writes before it fails: `update_facts`, `set_height` and `set_spot` with a closed or foreign question change facts and placements, then raise (`tests/fakes/services.py:1444`, `1609`, `1654`); the real call is one transaction and changes nothing. Probe: /tmp/claude-1000/s/757701967501/scratchpad/qa3/h1/p07_isolated.py.
   - the fake accepts an `occurrence_id` that asks for another fact; the real raises `ValidationFailed("occurrence_id", "not_for_fact")` (rule 9). Same probe.
   - the fake lets a helper write non-fact fields alongside an intake answer; the real raises PermissionDenied (rule 3). Same probe.
   - fake Household skips validation and raises a raw TypeError; match the real codes (now in services.md Household rules 2–3). Probe: /tmp/claude-1000/s/757701967501/scratchpad/qa3/h1/p10_household.py.
   - fake care advisor keeps outgrown_pot closed after the repot is voided; the real reopens it (care-advisor §2.1). Probe: /tmp/claude-1000/s/757701967501/scratchpad/qa3/h1/p04_outgrown.py.

## Acceptance
Tests for each item. `make check-scope PKG=care`, `make check-scope PKG=services`, `uv run pytest -q -n 4 tests/contracts`.

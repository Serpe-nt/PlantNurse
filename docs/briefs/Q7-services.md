# Q7-services: QA round 7 fixes

Confirmed findings from the 500-agent QA round (2026-12-16). Each was reproduced or shown in the code by a verifier. Fix each at its root, in the narrowest place that is correct.

## You own
- `src/plantnurse/services/**`
- `tests/services/**`

## Read
`CLAUDE.md`, the contracts each finding names, `docs/contracts/i18n.md` for any text change.

## Findings
### readings_state-1: Undoing the first ready reading strips the watering of the second, still-current ready reading
- Where: `src/plantnurse/services/care_tasks/ops.py`
- Contract: docs/contracts/care-rules.md section 1 rule 4 (current reading) and section 10 (a ready reading that allows watering opens a must-do watering today); section 9 undo (cancels occurrences generated from the undone record)
- What: _open_must_do returns the existing open ready_reading watering when one exists, so a second ready reading on the same plant reuses the first reading's occurrence (idempotency key ready:<first id>, source_ref reading:<first id>) and does not own one. Undoing the first reading cancels that shared occurrence (undo cancels what was created from the record). The second reading remains the plant's current, ready reading, but no watering task is left for it, so the 'Watered' button and the must-do item disappear while the plant's latest check says dry. The chore check that the first reading resolved is reopened instead.
- Repro: uv run pytest -q -x tests/e2e/qa7/readings_state/test_qa7_readings_state_1.py : Alex records monstera finger_depth dry, Anna records dry again (both report opened_watering_id 3), Alex undoes the first reading, then no open TaskKind.water exists for the plant while readings() still shows the second reading as ready and not voided.
- Evidence: stdout: 'first opened 3 second opened 3'; 'open after undo [(check, first_check, 2026-12-02), (intake_question, ...)]'; 'readings [(2, ready, None)]'; AssertionError: second ready reading lost its watering
- Scratch test: tests/e2e/qa7/readings_state/test_qa7_readings_state_1.py
- Verifier (severity low): Reproduced. _open_must_do reuses the first reading's ready_reading occurrence for a second ready reading. Undoing the first cancels it. The second reading stays the current ready reading, but the plant has no watering task. This is an edge case: it needs two ready readings, then an undo of the first.
- Suggested fix: On undo of a reading, if another non-voided current ready reading exists for the plant and no open ready_reading occurrence remains, reopen or recreate it. The recreated occurrence is keyed to the surviving reading. Alternatively, have the second reading take over source_ref when it reuses the occurrence.

### web_room_editor_state-2: Two windows sent with the same window_id: one window silently dropped, PUT still 200
- Where: `src/plantnurse/services/inventory/service.py`:326
- Contract: web-api.md 10.8 rule 1 (validation list has no duplicate window_id check); rule 3 (windows absent from the list are deleted, each id names one window)
- What: geometry.check_geometry checks only that each window_id is known (geometry.py:91-93), not that it is unique. In save_room, the loop at lines 327-334 applies both entries to existing[w.id] (the second overwrites the first). Only one row survives, so the admin's second window is lost and the response has one window. The 200 gives no sign of it. The fit rule passes because the two windows do not overlap.
- Repro: Harness test: GET living room, copy window 0 twice with the same window_id (offset 0.0 and 0.4, width 0.2, obstruction as elevations), PUT the room with expected_revision; then read the stored room.
- Evidence: DUP_WIN 200 ...; DUP_WIN_COUNT 1 [2]; STORED_WINDOWS [(2, 0.4)] (the offset-0.0 window is gone, no error)
- Scratch test: tests/e2e/qa7/web_room_editor_state/test_qa7_web_room_editor_state_4.py
- Verifier (severity low): Real. check_geometry does not check that window ids are unique. The second window sharing an id silently overwrites the first, and the PUT returns 200 with one window. The Mini App never sends duplicate ids, so only a direct API call reaches it.
- Suggested fix: In check_geometry, raise ValidationFailed(windows[i].id, 'duplicate_window') when a window id repeats. Add the code to the contract list, which only the Chief can change. Alternatively, have the web request model reject duplicate window_ids with a 422.

### inventory_inputs-1: Canopy height ceiling not enforced when plant position is unknown: place and set_height accept 1e9 m and inf
- Where: `src/plantnurse/services/inventory/service.py`:962
- Contract: docs/contracts/services.md section 2 rule 5 (set_height passes validate_position) and section 2 rule 1; docs/contracts/light-weather.md section 2.11 rule 3 (canopy below ceiling)
- What: validate_position (domain/light_weather.py:256-266) is only called when x/y are known (service.py:962 in place, 1000-ish block in set_height at the 'if position is not None' guard). Indoor plants without a known position (the default for new indoor plants) skip the ceiling check, so a canopy height of inf or 1e9 m is stored. Room resize (web/geometry_models.py _placements_fit) does check canopy against room height using x or 0.0, so the rule is inconsistent between paths. Bot UI caps typed height at 1000 cm (bot/plants/lazy.py HEIGHT_MAX_CM) but the web PlacementIn/Positive schema (web/geometry_models.py:147) has no upper bound, so a Mini App request can reach this. Not verified end to end (web path, sun model with inf height not run).
- Repro: Scratch test tests/e2e/qa7/inventory_inputs/test_qa7_inventory_inputs_2.py (parametrized 1e9 and inf): create indoor plant with no position, call inv.place(... height_preset=exact, canopy_height_m=height) and inv.set_height(..., HeightPreset.exact, exact_m=height); both succeed where ValidationFailed(canopy_height_m, exceeds_ceiling) is expected.
- Evidence: uv run pytest -q tests/e2e/qa7/inventory_inputs/test_qa7_inventory_inputs_2.py -> 2 failed: 'Failed: DID NOT RAISE ValidationFailed' (x2). Probe output: 'place exact inf' OK canopy_height_m=inf; 'place exact 1e9' OK canopy_height_m=1000000000.0; set_height exact inf OK.
- Scratch test: tests/e2e/qa7/inventory_inputs/test_qa7_inventory_inputs_2.py
- Verifier (severity low): validate_position only runs when x/y known. With unknown position place/set_height store any canopy height, including inf or above room height, though services.md section 2 rule 5 says set_height passes validate_position. Web path always sends x,y so it is validated; only bot/service path reaches it (bot caps at 10 m, not at room height).
- Suggested fix: In inventory place/set_height, when position is None, still check canopy_height_m is finite, >= 0 and <= room height (validate_position with x=0,y=0, as _placements_fit does) and raise ValidationFailed(canopy_height_m, exceeds_ceiling).


## Rules
- Every finding gets a regression test in your own tests folder that fails before your fix and passes after. The scratch tests under `tests/e2e/qa7/` are evidence only: read them, do not edit or rely on them (they are deleted after this round). If a regression can only be shown through the e2e harness, say so under Requests and name the scratch test.
- If you judge a finding wrong after reading the code and contracts, do not change code for it: say why under Deviations, citing the contract.
- English output stays as it is except where the finding is about wrong English. Ukrainian texts follow `i18n.md` §7; the apostrophe is ʼ.
- Existing tests: change an assertion only when the finding shows the asserted behaviour is the defect; list each such change under Deviations.
- Run `make check-scope PKG=services`.
- Finish with the dev report format from CLAUDE.md.

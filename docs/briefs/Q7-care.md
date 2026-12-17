# Q7-care: QA round 7 fixes

Confirmed findings from the 500-agent QA round (2026-12-16). Each was reproduced or shown in the code by a verifier. Fix each at its root, in the narrowest place that is correct.

## You own
- `src/plantnurse/care/**`
- `tests/care/**`

## Read
`CLAUDE.md`, the contracts each finding names, `docs/contracts/i18n.md` for any text change.

## Findings
### care_advisor_timing-1: Second frost night on the same household date is silently dropped (no urgent alert, no weather_alert event)
- Where: `src/plantnurse/care/handlers.py`:160
- Contract: docs/contracts/care-advisor.md §9 (Outdoor weather alerts: one weather_alert event per first-seen key; urgent alerts via UrgentAlerts.raise_alert, idempotent per key); docs/contracts/light-weather.md OutdoorAlert.key = "<kind>:<plant_id>:<local_date ISO>"
- What: The alert key is built from the household date of the first qualifying cold hour (OutdoorAlert.key, domain/light_weather.py:399). Two distinct frost episodes whose first cold hour falls on the same calendar date get the same key. raise_alert uses idempotency_key urgent_alert:<key>, and the weather_alert marker is set_if_absent, so the later episode is treated as a repeat and never released to members. Concretely: a frost in the early hours of 2 Dec, cleared by the morning, followed by a frost from 23:00 on 2 Dec, sends one frost warning, and the evening frost (the one that matters for basil) sends nothing. The episode-continuation logic in _episode_key does not help here, because the collision happens on alert.key itself. The contract's 36 h continuation rule only covers one continuing episode, not two episodes sharing a date.
- Repro: Scratch test tests/e2e/qa7/care_advisor_timing/test_qa7_care_advisor_timing_1.py: balcony household, frost_night (frost from 00:00 local on 2 Dec, clear by morning) sends one alert; then overlay qa7_night2.json (frost window 2026-12-02T21:00Z to 2026-12-03T06:00Z, 23:00 local on 2 Dec), forced Weather.sync at 23:30 on 2 Dec. Control test_qa7_care_advisor_timing_2.py runs the night-two overlay alone and gets exactly one basil frost alert, so the second episode is detectable; only the earlier night's presence removes it.
- Evidence: test 1 FAILED: AssertionError: [('urgent_alert:frost:1:2026-12-02', datetime(2026, 12, 2, 18, 0, tzinfo=utc))]  assert 1 == 2 (expected two frost alerts for basil). Control test 2: 1 passed (night two alone yields the alert keyed 2026-12-02).
- Scratch test: tests/e2e/qa7/care_advisor_timing/test_qa7_care_advisor_timing_1.py
- Verifier (severity medium): alert.key is <kind>:<plant>:<date>. Once the first episode ends, the weather_episode record is deleted. A second episode whose first cold hour falls on the same household date gets the same key, so set_if_absent and raise_alert treat it as a repeat and nothing is sent. The code follows care-advisor.md section 9 as written, so the flaw is in the key design. The owner can miss an evening frost warning for an outdoor plant.
- Suggested fix: Chief changes the contract so the key also separates distinct episodes, for example by adding the first-cold-hour start time or an episode counter held in the weather_episode record. When a sync finds no alert, the ended episode is forgotten and the next episode gets a new suffix. Care then keeps that key for the marker, the event and raise_alert.

### care_advisor_contract-1: Diagnosis can open chronically_wet on a bark plant, and it stays open until dismissed
- Where: `src/plantnurse/care/risks.py`
- Contract: docs/contracts/care-advisor.md section 2.1 ("Bark and reservoir plants never get chronically_wet"; chronically_wet is soil and unknown only) and section 2.2 rules 4 and 6 (a diagnosis-noticed chronically_wet closes only by dismissal)
- What: Risks.open_noticed (called from care/handlers.py:74 on diagnosis_recorded) opens every kind in DiagnosisContent.risks_noticed with no medium check. _j_chronically_wet returns Judgement(False) for any medium outside soil/unknown, but chronically_wet is in DIAGNOSIS_ONLY_CLOSE, so evaluate() never closes a diagnosis-sourced one. A bark plant therefore carries an open chronically_wet standing risk with its fix task ("Check drainage and pot size; water only when the check says dry") until an admin dismisses it. The contract says bark plants never get this risk, and rule 4 does not exempt it. The same gap is probably present for dries_too_fast on a reservoir plant, which the contract also excludes; I did not test that case.
- Repro: Scratch test tests/e2e/qa7/care_advisor_contract/test_qa7_care_advisor_contract_2.py: set the monstera plant to medium bark, record a diagnosis whose risks_noticed=(chronically_wet,), then read standing_risks. The control file test_qa7_care_advisor_contract_1.py (same flow on soil) passes, so the mechanism works and only the medium rule differs.
- Evidence: uv run pytest -q -x tests/e2e/qa7/care_advisor_contract/test_qa7_care_advisor_contract_1.py: control soil case PASSED. test_qa7_care_advisor_contract_2.py: FAILED at line 35: AssertionError: [<StandingRiskKind.chronically_wet: 'chronically_wet'>] (the bark plant has an open chronically_wet risk).
- Scratch test: tests/e2e/qa7/care_advisor_contract/test_qa7_care_advisor_contract_2.py
- Verifier (severity low): care-advisor.md 2.1 says bark and reservoir plants never get chronically_wet. Risks.open_noticed opens every kind from a diagnosis with no medium check. A diagnosis-sourced chronically_wet closes only by dismissal. A bark plant therefore keeps an open risk that contradicts the contract, with a fix task the owner will see. The Ukrainian and English text of the fix task does not apply to bark.
- Suggested fix: In Risks.open_noticed, skip a kind whose judgement is impossible for the plant's medium. Skip chronically_wet for bark, reservoir and water culture. Skip dries_too_fast and no_drainage for reservoir and water culture. Reuse the same medium table that _j_chronically_wet and _j_dries_too_fast use.

### light_inputs-1: Same-facing windows numbered by creation id, not left to right; spot words say the wrong window number
- Where: `src/plantnurse/care/spots.py`:107
- Contract: docs/contracts/care-advisor.md section 5 rule 7: two or more windows of one room with the same {dir} are numbered left to right seen from inside ("south window 1")
- What: In where_of, the `same` list is sorted with key `_lateral(room, w, *_centre(room, w))`. _centre(w) is w's own centre, so _lateral(w, its own centre) is always 0. The sort therefore falls back to w.id, not to position along the wall. A window created later but placed further left gets the higher number. The spot words then name the wrong window (for example 'north window 2' for the left window). Fix: compare each window's lateral position against one fixed reference point, e.g. its offset_m or the centre of the same window in the room frame.
- Repro: Scratch test tests/e2e/qa7/light_inputs/test_qa7_light_inputs_2.py: room 4x5 rotation 0, two windows on wall A, id 1 at offset 2.5 (right), id 2 at offset 0.5 (left). where_of for a spot in front of the left window (id 2) returns number=2. Run: uv run pytest -q -x tests/e2e/qa7/light_inputs/test_qa7_light_inputs_2.py
- Evidence: AssertionError: left window numbered 2, contract says left to right; LEFT Where(... facing='n', number=2 ...) RIGHT Where(... facing='n', number=1 ...)
- Scratch test: tests/e2e/qa7/light_inputs/test_qa7_light_inputs_2.py
- Verifier (severity medium): The sort key calls _lateral(room, w, *_centre(room, w)). That measures w's own centre against itself and always returns 0. The windows are therefore numbered by id. care-advisor.md section 5 rule 7 requires numbering left to right seen from inside. A window added later but placed further left gets the wrong number, and the spot words name the wrong window.
- Suggested fix: Sort on one fixed reference point so the position along the wall is compared. For example, compute _lateral(room, same[0], *_centre(room, w)) for each w. Alternatively sort on the dot product of _centre(w) with right_when_facing(wall), which is the same for every window on that wall. Keep id as the tie-break.

### care_advisor_inputs-2: Tiny pot with known drainage shows a degenerate range "About 50–50 ml"
- Where: `src/plantnurse/care/technique.py`:136
- Contract: docs/contracts/care-advisor.md section 3 rule 3 (text "About {min}–{max} ml, soak and drain.") and section 4 rounding
- What: For drainage yes or unknown, lo and hi are both floored to the 50 ml step by amount_ml(), so a small pot (e.g. 3 cm x 3 cm, about 21 ml volume, 15–25% share is under 50 ml) gets lo == hi == 50 and the text becomes a range with equal ends, "About 50–50 ml". The range form is misleading: a single amount is shown as a span. The contract's text template has no branch for lo == hi.
- Repro: Create a soil plant with pot_diameter_cm=3.0, pot_height_cm=3.0, drainage=Drainage.yes; call technique_for. Text is 'About 50–50 ml, soak and drain.' and amount_min_ml == amount_max_ml == 50.
- Evidence: YES_TINY 50 50 About 50–50 ml, soak and drain. — assertion `t.amount_min_ml != t.amount_max_ml` failed with message 'About 50–50 ml, soak and drain.' Test: tests/e2e/qa7/care_advisor_inputs/test_qa7_care_advisor_inputs_1.py::test_probe_tiny_pot_yes_drainage
- Scratch test: tests/e2e/qa7/care_advisor_inputs/test_qa7_care_advisor_inputs_1.py
- Verifier (severity low): For a pot of about 6 cm or smaller, both 15% and 25% of V are under 50 ml. amount_ml floors both to 50, so the text reads 'About 50–50 ml'. Small succulent pots are realistic, and the contract template has no branch for lo == hi. This is cosmetic.
- Suggested fix: In technique_for, when lo == hi use the single-amount wording (technique.one_ml, 'About 50 ml, soak and drain.') for the soak_and_drain and bottom methods. Keep amount_min_ml and amount_max_ml unchanged.


## Also
For care_advisor_timing-1 the Chief changed `care-advisor.md` §9 (the `weather_alert` duty) and §11 (`weather_episode` record): a new episode whose key an ended episode already used gets the first free `.<n>` suffix (n from 2; Chief ruling after the first report: a dot, since `#` is not allowed in an urgent-alert key), and a live record whose key is `alert.key` with a suffix keeps that key. Implement exactly that in `_episode_key`; check that the suffixed key fits wherever an urgent-alert key travels (callback data at most 64 bytes).

## Rules
- Every finding gets a regression test in your own tests folder that fails before your fix and passes after. The scratch tests under `tests/e2e/qa7/` are evidence only: read them, do not edit or rely on them (they are deleted after this round). If a regression can only be shown through the e2e harness, say so under Requests and name the scratch test.
- If you judge a finding wrong after reading the code and contracts, do not change code for it: say why under Deviations, citing the contract.
- English output stays as it is except where the finding is about wrong English. Ukrainian texts follow `i18n.md` §7; the apostrophe is ʼ.
- Existing tests: change an assertion only when the finding shows the asserted behaviour is the defect; list each such change under Deviations.
- Run `make check-scope PKG=care`.
- Finish with the dev report format from CLAUDE.md.

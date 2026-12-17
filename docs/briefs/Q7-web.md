# Q7-web: QA round 7 fixes

Confirmed findings from the 500-agent QA round (2026-12-16). Each was reproduced or shown in the code by a verifier. Fix each at its root, in the narrowest place that is correct.

## You own
- `src/plantnurse/web/**`
- `tests/web/**`
- `webapp/**`

## Read
`CLAUDE.md`, the contracts each finding names, `docs/contracts/i18n.md` for any text change.

## Findings
### web_auth_inputs-1: Helper write requests are looked up or validated before the permission check (web-api.md 12.3 says the web package never pre-empts PermissionDenied)
- Where: `src/plantnurse/web/api/rooms.py`:46
- Contract: docs/contracts/web-api.md section 12.3 (Inventory writes: admin only; the service raises PermissionDenied, the web package returns 403 and never pre-empts it); also 12.3 wording 'never pre-empts it'
- What: A helper (not admin) sending a write gets a 404 or 422 from the web layer instead of 403 permission_denied when the request is either for a missing object or has a body the web layer validates. Room save runs inventory.room(rid) (NotFound) and geometry_from_request (ValidationFailed) before inventory.save_room(actor, ...) (the only place PermissionDenied is raised). Placements PUT does the same with plant lookup and duplicate-plant validation. Effects: a helper learns that a room or plant id does not exist (404 entity room/plant), and a helper sees geometry validation details for a write it may never make. Impact is small: helpers can already read rooms and plants, and the Mini App hides these controls, so this is a contract deviation more than a data or privacy leak. Normal admin behaviour is unchanged.
- Repro: Run tests/e2e/qa7/web_auth_inputs/test_qa7_web_auth_inputs_1.py and _3.py (harness e2e, demo household, h.anna is helper). Helper PUT /api/rooms/{id} with a valid body returns 403 permission_denied (correct); same helper PUT with width_m=-1 returns 422 room.width_m greater_than; PUT /api/rooms/999999 returns 404 entity room; PUT /api/rooms/{id}/placements with plant_id 999999 returns 404 entity plant, and a duplicate-plant body returns 422 value_error, not 403.
- Evidence: HELPER_PUT_VALID 403 {"error":"permission_denied","operation":"save_room"}
HELPER_PUT_INVALID_GEOM 422 {"error":"validation_failed","field":"room.width_m","reason":"greater_than"}
HELPER_PUT_MISSING_ROOM 404 {"error":"not_found","entity":"room","id":999999}
HELPER_PLACEMENTS 0 404 {"error":"not_found","entity":"plant","id":999999}
HELPER_PLACEMENTS 1 403 {"error":"permission_denied","operation":"place"}
HELPER_PLACEMENTS 2 422 {"error":"validation_failed","field":"placements","reason":"value_error"}
(source: web/api/rooms.py save_room calls inventory.room(rid) and geometry_from_request before 
- Scratch test: tests/e2e/qa7/web_auth_inputs/test_qa7_web_auth_inputs_3.py
- Verifier (severity low): web-api.md 12.3 says a helper's write reaches the service and the web package never pre-empts PermissionDenied. save_room and place_plants run inventory.room, inventory.plant, geometry_from_request and check_placements first. A helper gets 404 or 422 instead of 403. Impact is small.
- Suggested fix: Give the web write endpoints an admin check up front that raises PermissionDenied, for example by calling the same actor-role check the service uses, before the lookups and validation. Alternatively let the service run first. Contract 10.8/10.9 rule 5 already orders 403 among the errors.

### web_edit_contract-1: Retried placement without canopy_width_m appends a new history row every time
- Where: `src/plantnurse/web/geometry_models.py`:554
- Contract: docs/contracts/web-api.md 10.9 rule 3 (a retried request writes nothing new); services.md Inventory place / set_height (canopy_width_m None keeps the current width)
- What: same_placement() compares the raw request value p.canopy_width_m (None when omitted) with the stored width. When the plant already has a canopy width, an omitted width is compared as None != 0.8, so the entry is not treated as unchanged and Inventory.place is called again. Inventory.place then carries the stored width over (service.py ~line 977-980), so the write is the same placement repeated. A retry of the same PUT /api/rooms/{id}/placements body therefore adds one placement row per attempt, with a new effective_from, instead of writing nothing. The contract says None keeps the current width, so the request's effective width equals the stored one and the entry should be skipped.
- Repro: uv run pytest -q -x tests/e2e/qa7/web_edit_contract/test_qa7_web_edit_contract_1.py::test_qa7_retry_of_placement_without_width_writes_nothing. Steps: PUT placement for monstera with canopy_width_m=0.8; PUT the same placement with a new x,y and no canopy_width_m; PUT that body again (a retry) and count placement rows.
- Evidence: assert len(await inventory.placements(PlantId(ids["monstera"]))) == count
E       AssertionError: assert 5 == 4 (the retry added one row). The same test without canopy_width_m in the first PUT (width unset) passes, which matches the existing test tests/web/test_placements_api.py::test_an_unchanged_entry_writes_nothing_so_a_retry_is_harmless.
- Scratch test: tests/e2e/qa7/web_edit_contract/test_qa7_web_edit_contract_1.py
- Verifier (severity low): same_placement compares current.canopy_width_m != p.canopy_width_m. An omitted width is None, and Inventory.place keeps the stored width for None. So a retry of a body without canopy_width_m, for a plant with a stored width, is never seen as unchanged and appends a placement row each time. web-api.md 10.9 rule 3 says a retry writes nothing new. The code plainly shows it.
- Suggested fix: In same_placement, compare the width only when p.canopy_width_m is not None. A None width means keep the current one, so it matches. Add a test for a retried body without a width on a plant that has one.

### web_today_timing-1: Today and dashboard offer a Claim button to other members while an unconfirmed claim holds the task; tapping it fails with 409 already_claimed
- Where: `src/plantnurse/web/screen_models.py`:318
- Contract: docs/contracts/web-api.md section 11 rule 6 (can_claim = water/refill and no active claim, read literally) against docs/contracts/care-rules.md section 9.5 (until the claimant answers, others see 'claimed, not confirmed'); services claim guard in src/plantnurse/services/care_tasks/tasks.py Tasks.claim raises Refused('already_claimed') for expired_unconfirmed held by another member
- What: After a claim expires unconfirmed, Anna's claim stays with her (claim_state expired_unconfirmed). The Mini App item composed for another member (Alex) gets can_claim=True because composition only excludes ClaimState.active (screen_models.py item(): can_claim = kind in WATERING_KINDS and not active). Tapping 'I'll water this' calls POST /api/occurrences/{id}/claim and gets 409 already_claimed. The Mini App therefore offers an action that always fails for everyone except the claimant, and the item shows 'claimed, not confirmed' next to it. Only the claimant can answer, so the button has no valid use until the claimant answers. Note: the contract text in web-api 11 rule 6 literally says 'no active claim', so the code follows the letter of the contract; the mismatch is between that rule and care-rules 9.5.
- Repro: uv run pytest -q -x -s tests/e2e/qa7/web_today_timing/test_qa7_web_today_timing_1.py. Harness: seed monstera, Anna claims the watering via h.services.tasks.claim, advance to 10:15 so expire_claims runs, then Alex GET /api/dashboard and POST /api/occurrences/{id}/claim.
- Evidence: ITEM {'can_claim': True, 'can_release_claim': False, 'claim': {'claimant': {'member_id': 2, 'display_name': 'Anna'}, 'state': 'expired_unconfirmed', ...}}  CLAIM 409 {"error":"already_claimed","detail":null}  AssertionError: assert True is False (test line 34)
- Scratch test: tests/e2e/qa7/web_today_timing/test_qa7_web_today_timing_1.py
- Verifier (severity low): After a claim expires unconfirmed, the claim stays with the claimant. care-rules.md 9.5 says others see 'claimed, not confirmed'. Tasks.claim refuses a claim held by someone else with 409 already_claimed. The web composition offers can_claim=True to everyone because it only excludes active claims. The button always fails. web-api.md 11 rule 6 says 'no active claim' literally, but the contract is inconsistent with the service and with 9.5. The owner sees a button that errors.
- Suggested fix: Set can_claim only when the occurrence has no claim, or the actor holds it. Chief should also reword web-api.md 11 rule 6 to 'no claim held by someone else'.

### webapp_ui_timing-1: A later, new tap reuses the operation ID of an earlier ambiguous failure, so the server replays it and the new care is silently not recorded
- Where: `webapp/src/care/writes.ts`:35
- Contract: docs/contracts/web-api.md §10.19 (replay by operation_id returns the original record, writes nothing) and §10.21 (growth replay); the comment in writes.ts ('reused only while that tap is being retried') states the intended invariant
- What: write() keeps pending.get(key) for any failure that may have reached the server (network, server, rate_limited) and only deletes it on success or a definite refusal. The key is per action, not per tap: care:${plantId}:${kind} (actions.ts care, QuickCare Water/Feed/Mist/etc.), growth:${plantId}, reading:${plantId}:${check}:${level}, complete:${occurrence}:... . So if a watering POST failed with a network or 5xx error after the server had committed it, and the member taps the same Water button later in the same session (no reload), the new tap reuses the old operation_id. The server replays the first outcome and writes nothing new. The UI then shows 'recorded' with the old record. A real watering the member did is therefore dropped, which breaks 'care that really happened is always accepted'. The existing writes.test.ts only covers retry-then-success and never asserts a later unrelated tap, so it does not catch this. The pending entry should be dropped when the tap that owns it is over (for example when the user taps again after the error is shown, or on any new tap that is not an explicit retry).
- Repro: Scratch vitest probe (config outside webapp/src, plain object, no file under webapp/src): write('care:1:water', send) where send throws ApiError('server', 500) and records the id; then write('care:1:water', send) with a fresh tap that succeeds. Assert the two ids are equal. The probe passes on the current code, which proves the reuse.
- Evidence: vitest run --config tests/e2e/qa7/webapp_ui_timing/vitest.qa7.config.mjs -> 'Tests 1 passed (1)'. Probe body: await expect(write('care:1:water', async (id) => { ids.push(id); throw new ApiError('server','x',500); })).rejects.toThrow(); await write('care:1:water', async (id) => { ids.push(id); return 'ok'; }); expect(ids[1]).toBe(ids[0]);. writes.ts: const operationId = pending.get(key) ?? newOperationId(); and pending.delete(key) only inside try after success, or in catch when !mayHaveArrived(error).
- Scratch test: tests/e2e/qa7/webapp_ui_timing/probe_writes.vt.ts
- Verifier (severity low): pending is keyed per action and never expires. After an ambiguous failure, any later tap on the same action in the session reuses the old operation_id, and the server replays the old record. A genuinely new watering hours later is then not recorded. A tap straight after the error is a legitimate retry, so the window is narrow.
- Suggested fix: Store a timestamp with the pending id and drop it after about 30 s. Alternatively, clear pending for a key when a new tap starts and the previous attempt's error has been shown for more than a short time.

### webapp_ui_inputs-1: Plan canvas plant label cuts an emoji surrogate pair, leaving a broken glyph
- Where: `webapp/src/editor/RoomCanvas.tsx`:295
- Contract: web-api.md section 13 (frontend rules); domain.md section 6 (nickname 40 characters, code points)
- What: The room plan label is shortened with nickname.length > 12 ? nickname.slice(0, 11) + '…'. length and slice count UTF-16 units, so when a nickname with an emoji (astral character) straddles index 11 the cut leaves a lone high surrogate. The label then renders as a replacement character on the room canvas. Nicknames of up to 40 characters with emoji are allowed, so this is reachable.
- Repro: pytest tests/e2e/qa7/webapp_ui_inputs/test_qa7_webapp_ui_inputs_1.py -k surrogate. The probe builds 'aaaaaaaaaa' + three cactus emoji, applies the same slice, and checks encodeURIComponent, which throws on a lone surrogate.
- Evidence: AssertionError: assert 'lone-surrogate' == 'ok'
- Scratch test: tests/e2e/qa7/webapp_ui_inputs/test_qa7_webapp_ui_inputs_1.py
- Verifier (severity low): slice(0, 11) on a UTF-16 string can cut an astral emoji and leave a lone surrogate. The SVG label then shows a replacement glyph. Nicknames with emoji are allowed.
- Suggested fix: Use Array.from(nickname), and compare and slice on that array of code points, then join.

### webapp_ui_inputs-3: Room name input blocks 21 emoji (42 UTF-16 units) although the 40-character limit allows it
- Where: `webapp/src/editor/sheets.tsx`:44
- Contract: domain.md section 6 (room name 40 characters); web-api.md section 10.8 (name 1..40 characters)
- What: The room name field uses maxLength={40}. The browser counts UTF-16 units, so a name of emoji or other astral characters is cut at 20 characters, while the contract limit is 40 characters (code points). The user's typed text is silently truncated, so a valid name cannot be entered.
- Repro: pytest tests/e2e/qa7/webapp_ui_inputs/test_qa7_webapp_ui_inputs_1.py -k forty_characters. A name of 21 cactus emoji has 21 code points (within the limit) and 42 units (over maxLength=40).
- Evidence: assert 42 <= 40 (maxLength=40 refuses a 21-character name made of emoji)
- Scratch test: tests/e2e/qa7/webapp_ui_inputs/test_qa7_webapp_ui_inputs_1.py
- Verifier (severity low): maxLength counts UTF-16 units, but the contract limit of 40 counts characters. Names with emoji are cut at 20 characters.
- Suggested fix: Remove maxLength. In onInput, trim to 40 code points with Array.from(v).slice(0, 40).join('').

### webapp_ui_inputs-4: A room width of 1e308 m passes the client check and is sent as null, giving a generic save error
- Where: `webapp/src/editor/validate.ts`:7
- Contract: web-api.md section 7 rule 2 (validation_failed with field and reason); section 8.3 (lengths rounded to the millimetre)
- What: firstProblem tests mm(size) <= 0, but mm(1e308) = Math.round(1e308 * 1000) = Infinity. Infinity <= 0 is false, so the guard passes. saveBody sends the width as Infinity, which JSON.stringify turns into null. The server returns 422 for the missing or non-float width, and the editor shows a confusing message about the width instead of the 'value too large' guidance. No data is lost, but the guard does not do its job for huge inputs.
- Repro: pytest tests/e2e/qa7/webapp_ui_inputs/test_qa7_webapp_ui_inputs_1.py -k huge_width. The probe checks the guard for Number('1e308') and the serialised body.
- Evidence: AssertionError: client guard lets a 1e308 m width through; the body carries null; assert False is True
- Scratch test: tests/e2e/qa7/webapp_ui_inputs/test_qa7_webapp_ui_inputs_1.py
- Verifier (severity low): mm(1e308) is Infinity, so the guard mm(size) <= 0 passes. JSON.stringify turns Infinity into null, and the server answers 422 with a generic width error. No data is lost.
- Suggested fix: In firstProblem, require Number.isFinite(mm(size)) and a sane upper bound, and return a 'too large' message.

### light_contract-1: Web fit check rounds millimetres differently from the server, so the editor refuses a window the server accepts
- Where: `webapp/src/geometry/frame.ts`
- Contract: light-weather.md 2.11 rule 1 (lengths rounded to the millimetre, then compared on integers); same rule must hold in web and server
- What: The web fit rule uses mm(m)=Math.round(m*1000) (half up). The server uses _mm(value)=round(value*1000.0) in src/plantnurse/domain/light_weather.py (Python round is half to even). At an exact half millimetre they disagree. Example: room W=4.0 m, window on wall A with offset 2.8125 m and width 1.1875 m. Server: round(2812.5)=2812, round(1187.5)=1188, sum 4000 <= 4000, accepted. Web: Math.round gives 2813 + 1188 = 4001 > 4000, so windowFitError returns exceeds_wall and the editor blocks a window the server would accept.
- Repro: Room W=4.0, D=5.0, H=2.6. Window wall A, offset_m=2.8125, width_m=1.1875, height_m=1.2, sill_m=0.9. Python validate_room_geometry accepts it. Run in node: Math.round(2812.5)+Math.round(1187.5) gives 4001 (web fit check fails).
- Evidence: node -e "console.log(Math.round(12.5), Math.round(2812.5)+Math.round(1187.5))" -> "13 4001". Python round() is half-to-even by definition: round(2812.5)=2812, round(12.5)=12. webapp frame.ts: export const mm = (metres) => Math.round(metres * 1000);
- Scratch test: none
- Verifier (severity low): JS Math.round rounds half up. Python round() rounds half to even. At an exact half millimetre the web fit check and the server disagree, so the editor can block a window the server accepts. The contract only says to round to the millimetre and does not name a mode. The case needs four-decimal inputs, so it is rare.
- Suggested fix: Make web mm() round half to even, or make the server _mm() round half up with floor(x+0.5). Pick one and name the mode in light-weather.md 2.11.

### light_contract-2: Rotation near 360 shows 'N 360°' and a typed value can be rejected by the server
- Where: `webapp/src/geometry/frame.ts`:69
- Contract: light-weather.md 2.6 (display form, azimuth in [0, 360)); 2.11 rule 2 (rotation rounded to 0.01 then 0 <= r < 360)
- What: compassText() formats Math.round(mod360(azimuth)). For a rotation or wall azimuth in [359.5, 360) it shows the compass label N with the degree value 360, e.g. 'A · N 360°', which is outside the contract's [0, 360) range. The rotation number field in editor/sheets.tsx:62 applies mod360(v) without rounding to 0.01. A typed 359.996 is therefore sent unchanged. The server rounds it to 36000 hundredths and the rule raises rotation_deg out_of_range, so the save is rejected. The dial is safe because it rounds to whole degrees first (CompassDial.tsx:21).
- Repro: Set room rotation to 359.7 with the number field: the hint and the wall labels show 'N 360°'. Type 359.996: the request is refused with out_of_range by validate_room_geometry. Not run through the UI.
- Evidence: frame.ts:69 `return withDegrees ? `${label} ${Math.round(mod360(azimuthDeg))}°` : label;`. light_weather.py validate_room_geometry: `rotation = round(room.rotation_deg * 100.0) ...; if not 0 <= rotation < 36000: raise ValidationFailed("rotation_deg", "out_of_range")`. sheets.tsx:62 `edit({ rotation_deg: mod360(v) }, 'room:rotation')`.
- Scratch test: none
- Verifier (severity low): compassText rounds after mod360, so 359.5..360 shows 'N 360°'. sheets.tsx:62 sends mod360(v) unrounded, so 359.996 rounds to 36000 hundredths on the server and is refused.
- Suggested fix: In compassText apply Math.round(...) % 360. In sheets.tsx round the typed rotation to 0.01 before mod360 (mod360(Math.round(v*100)/100)), so the result stays in [0,360).

### lang_webapp_uk_state-2: Edits made while a room save is in flight are silently discarded when the save succeeds
- Where: `webapp/src/screens/room-editor/RoomEditor.tsx`:149
- Contract: docs/contracts/web-api.md section 10.8 (PUT /api/rooms/{room_id} saves the geometry with a revision; the screen must not lose the member's edits); the draft store's own comment (drafts/store.ts header) says unsaved room edits survive
- What: save() captures `draft` and calls saveEdits(draft, base, setBase). While the request is in flight, busy only disables the Save button (lines 190 and 317) and the save() guard. Canvas, sheets and the window and plant handlers still call change(), which updates hist.present. When the save resolves, lines 155-157 run setHist(start(draftOf(saved))) and then store.clear(). That overwrites the newer present with the server copy from before the edit, so the edit disappears with no notice. The draft effect at lines 128-134 had already written the edit to storage at the old base revision, and store.clear() at line 157 then removes it. The edit is lost from both the screen and storage. Also, the Save button is not re-enabled in time: the newer edit is dirty against the old base, so the button flickers, and the member taps Save again only if they notice the change is gone.
- Repro: Open a room as admin with the editor. Start a Save (in the e2e or a slow mock PUT). While it is in flight, add or move a window. When the PUT resolves, the new window is gone from the editor and from the stored draft. Not run: the scratch test must live in webapp/src, outside my allowed scratch folder. The evidence is the code path: change() during busy, then setHist(start(...)) and store.clear() after the await.
- Evidence: RoomEditor.tsx:149 `if (busy || problem || !dirty) return;` ... 153 `const saved = await saveEdits(draft, base, setBase);` 155 `setHist(start(draftOf(saved)));` 157 `await store.clear();`. Grep for `busy` shows it gates only lines 149, 190, 317-318, not change() or the canvas.
- Scratch test: none
- Verifier (severity low): change() is not gated by busy. After save succeeds, setHist(start(draftOf(saved))) and store.clear() discard edits made while the PUT was in flight. The window is only the request time.
- Suggested fix: Make the editor read-only while busy: ignore change() and undo/redo when busy, and disable the canvas and sheets. Or, after the save resolves, rebase the newer present onto the saved base instead of resetting the history.

### lang_webapp_uk_contract-1: Mini App number field shows a decimal point in Ukrainian, not the Intl uk-UA format
- Where: `webapp/src/ui/NumberField.tsx`:22
- Contract: docs/contracts/i18n.md section 6, item 3 (the Mini App formats dates and numbers with Intl in en-GB or uk-UA)
- What: NumberField builds its text with String(value) in the initial state (line 22), in the effect that resets the text (line 24), and in nudge() (line 27, String(Number(...))). A Ukrainian member therefore sees "2.5" in the input, while the read-only numbers on the same screens go through fmtNum (Intl uk-UA, decimal comma, 27 call sites) and show "2,5". The field accepts a typed comma (parseNumber replaces ',' with '.'), so typing "2,5" keeps the comma, but a fresh open or a +/- press switches the field to a dot. English is unchanged because en-GB also prints a dot. Affected screens include OutdoorSpot (distance, canopy, slab) and the room editor number fields.
- Repro: Set a member to Ukrainian, open an outdoor spot or room with a fractional value (for example distance_m = 2.5), and read the input. Probe run outside the repo: node -e with Intl.NumberFormat('uk-UA',{minimumFractionDigits:1,maximumFractionDigits:1,useGrouping:false}).format(2.5) gives "2,5", while String(2.5) gives "2.5" as NumberField uses it.
- Evidence: node probe output: fmtNum uk(2.5, 1 digit): "2,5"; NumberField String(2.5): "2.5". Code: ui/NumberField.tsx:22 useState(value === null ? '' : String(value)); :27 set(String(Number(clamped.toFixed(6)))). i18n/index.ts numberFormat() uses locale() = uk-UA.
- Scratch test: none
- Verifier (severity low): NumberField.tsx uses String(value) at the initial state, in the reset effect and in nudge(). A Ukrainian member sees a dot ('2.5') in the field. Read-only numbers on the same screens go through fmtNum with Intl uk-UA and show '2,5'. i18n.md section 6 item 3 says the Mini App formats numbers with Intl in en-GB or uk-UA, and section 2.5 says Ukrainian uses a decimal comma. English is unaffected. No contract exempts input fields.
- Suggested fix: In NumberField, build the text with the existing Intl formatter (fmtNum with digits=null, or a no-grouping NumberFormat with maximumFractionDigits 6) in useState, in the reset effect and in nudge(). Compare parseNumber(text) !== value in the effect as before, since parseNumber already reads the comma. Add a vitest case for uk: value 2.5 shows '2,5', and a nudge keeps the comma.


## Also
For web_today_timing-1 the Chief changed `web-api.md` §11 rule 6: `can_claim` is true for water and refill when no other member holds a claim, active or `expired_unconfirmed`; the claimant may claim again to renew.

## Rules
- Every finding gets a regression test in your own tests folder that fails before your fix and passes after. The scratch tests under `tests/e2e/qa7/` are evidence only: read them, do not edit or rely on them (they are deleted after this round). If a regression can only be shown through the e2e harness, say so under Requests and name the scratch test.
- If you judge a finding wrong after reading the code and contracts, do not change code for it: say why under Deviations, citing the contract.
- English output stays as it is except where the finding is about wrong English. Ukrainian texts follow `i18n.md` §7; the apostrophe is ʼ.
- Existing tests: change an assertion only when the finding shows the asserted behaviour is the defect; list each such change under Deviations.
- Run `make check-scope PKG=web` and `make check-web`.
- Finish with the dev report format from CLAUDE.md.

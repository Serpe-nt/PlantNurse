# Q7-bot-plants: QA round 7 fixes

Confirmed findings from the 500-agent QA round (2026-12-16). Each was reproduced or shown in the code by a verifier. Fix each at its root, in the narrowest place that is correct.

## You own
- `src/plantnurse/bot/plants/**`
- `tests/bot/plants/**`

## Read
`CLAUDE.md`, the contracts each finding names, `docs/contracts/i18n.md` for any text change.

## Findings
### time_dst_timing-1: "Yesterday" care log lands two days back for an hour after spring DST change
- Where: `src/plantnurse/bot/plants/common.py`:141
- Contract: care-rules.md §9 (care records keep the time it happened); nudges.md §2 (household-local clock rules)
- What: when_to_time() computes "yesterday" as now - timedelta(hours=YESTERDAY_HOURS) (24 hours of absolute time) instead of the previous household-local calendar day. Between 00:00 and 01:00 local on the first day after the spring clock change (Berlin, 2026-03-30), 24 absolute hours back crosses the transition and lands on the day before yesterday at 23:30. carelog.py:280 passes that instant straight to deps.care.log_care as happened_at, so a member who taps "Yesterday" at 00:30 records a watering dated 2026-03-28. The same logic is wrong only in that one-hour window per year; the 'earlier today' branch is unaffected.
- Repro: Run the scratch test: now = datetime(2026,3,30,0,30,tzinfo=Europe/Berlin).astimezone(UTC); when_to_time('yesterday', now, 'Europe/Berlin').astimezone(Berlin).date() is expected to be 2026-03-29.
- Evidence: tests/e2e/qa7/time_dst_timing/test_qa7_time_dst_timing_1.py::test_yesterday_after_spring_forward_lands_on_wrong_date -> AssertionError: datetime(2026, 3, 28, 23, 30, tzinfo=Europe/Berlin); assert date(2026,3,28) == date(2026,3,29). Same file: the day_hour_ends 23/25-hour DST day probes and local_to_utc skipped-time probe pass.
- Scratch test: tests/e2e/qa7/time_dst_timing/test_qa7_time_dst_timing_1.py
- Verifier (severity low): when_to_time('yesterday') subtracts 24 absolute hours; across the spring DST change in the 00:00-01:00 local window it lands two local days back.
- Suggested fix: Compute yesterday in household local time: take now in the zone, subtract one calendar day with zone-aware arithmetic (replace the date, keep the wall clock) and convert to UTC, or reuse the local_to_utc helper.

### care_log_ukrainian-1: Symptom-gone confirmation says "yesterday" but the record is closed at the symptom's observed time
- Where: `src/plantnurse/bot/plants/carelog.py`
- Contract: care-rules.md section 2 (a record keeps its happened time) and services.md section 2 rule 4; the clamp itself is in src/plantnurse/services/care_tasks/health.py close_symptom (QA round 5, intended)
- What: A member who logs a symptom as gone with the "Yesterday" choice gets the confirmation "Записано: симптом зник, вчора" (English: "Logged: symptom gone, yesterday"). The service clamps closed_at to max(requested, observed_at), so a symptom seen a few minutes ago is stored as closed at the time it was seen, not yesterday. The confirmation therefore states a time that was not recorded. The clamp is intended; the message is not updated to match it. Same wording in both languages, so it is not a translation defect. Affects any member who picks Yesterday for a symptom observed after yesterday.
- Repro: tests/e2e/qa7/care_log_ukrainian/test_qa7_care_log_ukrainian_3.py: anna (uk) opens Basil's Log care after health.record_symptom(admin, basil, drooping) at the current clock, taps the symptom-gone button, then Вчора. The probe prints the confirmation and the stored times.
- Evidence: DONE ... ✅ Записано: симптом зник, вчора
SYMPTOMS [(observed_at=2026-12-01 05:00:03+00:00, closed_at=2026-12-01 05:00:03+00:00)] now 2026-12-01 05:00:07.5+00:00
- Scratch test: tests/e2e/qa7/care_log_ukrainian/test_qa7_care_log_ukrainian_3.py
- Verifier (severity low): The service clamps closed_at to max(requested, observed_at), as the finding says, but the confirmation still says 'yesterday' (both languages). The message states a time that was not recorded. I judged this from the finding's own evidence (stored times equal the symptom's observed time) and did not rerun the probe.
- Suggested fix: In bot/plants/carelog.py, build the symptom-gone confirmation from the closed_at the service returns, not from the chosen day button. When it was clamped, say 'just now' or 'earlier today', or omit the day.

### care_log_inputs-1: Symptom gone 'Yesterday' is confirmed as yesterday but recorded at the observation time
- Where: `src/plantnurse/bot/plants/carelog.py`:291
- Contract: services.md section 2 (close_symptom: a symptom cannot be gone before it was seen, clamp to observed_at); bot confirmation must match the recorded time
- What: In the symptom-gone branch of _log, the bot passes closed_at=happened (now minus 24h for 'Yesterday') to close_symptom. The service clamps closed_at to max(requested, observed_at) (services/care_tasks/health.py close_symptom, line 278). When the symptom was seen after the requested instant, the record says a different time than the member picked. The bot then stores marker what=GONE, when='yesterday' (line 292) and _done renders 'Logged: symptom gone, yesterday' (lines 166-171) from the marker, not from the recorded closed_at. The confirmation therefore says yesterday while the record says earlier today. Reproduced: symptom observed 2026-12-01 03:00 UTC, now 05:00, close_symptom(closed_at=now-24h) returns closed_at 2026-12-01 03:00. The 'Yesterday' button should be hidden or disabled for a symptom seen within the last day, or the confirmation should use the recorded time.
- Repro: Record a symptom with observed_at = now - 2h. Call health.close_symptom(actor, id, closed_at=now - 24h). Returned closed_at equals observed_at, not now - 24h. The bot marker written at carelog.py:292 still says when=yesterday.
- Evidence: AssertionError: recorded 2026-12-01 03:00:00+00:00, asked yesterday; OBSERVED 2026-12-01 03:00 REQUESTED 2026-11-30 05:00 RECORDED 2026-12-01 03:00. Scratch: tests/e2e/qa7/care_log_inputs/test_qa7_care_log_inputs_2.py (fails on current code).
- Scratch test: tests/e2e/qa7/care_log_inputs/test_qa7_care_log_inputs_2.py
- Verifier (severity low): carelog.py _log passes closed_at=happened to close_symptom, which clamps to observed_at, then writes marker when=yesterday. _done renders from the marker, so the confirmation can say yesterday while the record says earlier today. Only reachable when the symptom was seen within the last day, and the member's claim is then impossible anyway.
- Suggested fix: Use the DTO returned by close_symptom: if its closed_at is later than the requested time, store when='today' in the marker (or hide Yesterday for a symptom observed less than 24h ago).

### plant_card_inputs-1: A long species name typed on the Edit screen makes the plant card fail to open ('Something went wrong' on every open)
- Where: `src/plantnurse/bot/plants/edit.py`:311
- Contract: bot-framework.md section 3 rule 4 (View limits: rendered_length at most 4,096 without a photo, checked on every send path); render/intake rule that species names are capped (src/plantnurse/bot/plants/constants.py NAME_MAX = 80, 'so the room question always fits')
- What: The Edit screen's species step (on_species) passes the typed text to deps.inventory.set_species with no length check. Intake caps the typed species name at NAME_MAX = 80 in intake.py:482, but the edit path does not, and services/inventory set_species stores species_name unbounded. The plant card then draws the species name in full (plant_card.py _species, lines 184-198: esc(plant.species_name) in card.species_estimate / card.species_confirmed), so the card text exceeds the 4,096 UTF-16 message limit. TelegramOut._check (bot/ui/out.py:245-249) raises ValidationFailed(too_long) before any request, and the navigator shows the generic error. Result: the plant card cannot be opened at all, and the error repeats on every open until the species is changed by a route that does not go through the card. The break needs about 4,100 ASCII characters, or about 2,050 emoji (each counts 2 UTF-16 units). A 3,000-character ASCII name still renders, so the failure is at the length limit, not at the typed-name size.
- Repro: Run tests/e2e/qa7/plant_card_inputs/test_qa7_plant_card_inputs_2.py (fails on current code). It adds a plant, opens it, taps Edit, taps the species button, sends '🌿' * 2100, then reopens the plant from the Plants list.
- Evidence: Test output: 'STORED_LEN 2100' (the 2,100-character name is stored), then the card reopens with the text 'Something went wrong. Nothing was recorded twice; please try again.' instead of the card. Assertion: "assert 'Something went wrong' not in screen_text" fails. The same test with an ASCII name of about 3,000 characters passes and shows the card (CARD_TEXT_LEN 3246). Intake, by contrast, refuses names over 80 characters with line.name_too_long (intake.py:482-484).
- Scratch test: tests/e2e/qa7/plant_card_inputs/test_qa7_plant_card_inputs_2.py
- Verifier (severity medium): Edit on_species applies no length cap, unlike intake (NAME_MAX=80 at intake.py:482). inventory.set_species stores the name unbounded. The plant card renders the full name, so its text can exceed 4096 UTF-16 units and TelegramOut raises ValidationFailed, so the card fails on every open. The fault is in the code. Only an admin or owner can trigger it, and only with a very long typed name, so the chance is low but the effect is a card stuck on 'Something went wrong'.
- Suggested fix: In on_species, reject names longer than NAME_MAX with the same name_too_long notice used at intake (refresh with COPY 'line.name_too_long'). Also cap species_name length in inventory.set_species, raising ValidationFailed, so no path can store an oversized name.

### setup_q_timing-1: Withdrawn intake question: member's answers are dropped with 'already answered', fact never saved
- Where: `src/plantnurse/bot/plants/lazy.py`:603
- Contract: docs/contracts/care-rules.md §11 (Lapse: an intake question is withdrawn/superseded and its fact is asked again); docs/contracts/bot-framework.md 'Intake answers' (line ~258)
- What: When an intake_question occurrence is superseded (lapse withdrawal) while its screen is still open in the chat, the member can keep answering stage by stage with no error. The stages are held in FSM flow state. The final apply calls the owning method with occurrence_id=the withdrawn occurrence, which raises Conflict('occurrence_not_open'). answer()/typed_answer() catch that Conflict and show 'That question was already answered.' The member's answers are discarded and the fact stays unanswered. Nobody answered the question; the system withdrew it. The text is false and the answer is lost. The card path (no occurrence_id) does not have this problem. Fix idea: on that Conflict, if the fact is still missing, do not claim it was answered (re-check next_missing_fact / reopen the question without occurrence, or say the question was withdrawn and ask again).
- Repro: Harness test: /today, tap a ❓ question (spot for Monstera), then h.services.tasks.supersede(SYSTEM, occ.id) on its open occurrence, then tap through the screen: stage 0 window, stage 1 distance, stage 2 side. Final screen is 'That question was already answered.'; fact_states(plant)[spot] stays None.
- Evidence: STEP 0: '❓ Monstera · Its spot | On which side of the window?'
STEP 1: 'That question was already answered. | ... Today ...'
FACT_END None
(test asserts 'already answered' not in screen and fails)
- Scratch test: tests/e2e/qa7/setup_q_timing/test_qa7_setup_q_timing_1.py
- Verifier (severity low): Code plainly shows it. After the occurrence is superseded, the final apply raises Conflict(occurrence_not_open). answer() and typed_answer() map that to question_done, 'That question was already answered.', and finish. The member's collected answers are discarded and the fact stays unanswered. The text is false for a withdrawn question, because services.md rule 9 says a no-longer-open occurrence raises that Conflict for either cause. The window is small: the occurrence must lapse while the screen is open.
- Suggested fix: On Conflict occurrence_not_open, reread the occurrence or fact state. If the fact is still unanswered, redo the apply with occurrence_id=None (services.md rule 9 allows this, and it resolves any open intake_question for that fact) so the answer is kept. Show 'already answered' only when the fact really is answered.

### callback_data_timing-1: Stale or forged intake-question button with an unknown fact code shows the error line
- Where: `src/plantnurse/bot/plants/lazy.py`:733
- Contract: docs/contracts/bot-framework.md section 5.8 (stale or unknown callback data redraws the live screen with STALE_BUTTON_LINE) and section 7.1 step 6b
- What: IqCb (prefix piq) carries fact as a plain Code8 str, so any 8-character value parses. The handler then runs FACT_BY_CODE[callback_data.fact] (lazy.py:733 on_answer; the same lookup is at about lazy.py:752 in on_occurrence_answer for IqOccCb). An unknown fact code raises KeyError, the error boundary answers with 'Something went wrong. Nothing was recorded twice; please try again.' instead of redrawing with the stale-button line. Data that parses but names no known fact is the 'buttons from old releases' case: a fact code removed or renamed in a later release gives this error on an old message. A plant that no longer exists is handled (piq:999999:sp:x:0 passes), so the defect is specific to the unknown fact code.
- Repro: Start harness, alex sends /home, then tap_data on the current screen with 'piq:1:zz:x:0' (zz is not a FACT_CODES value). The error line appears in alex.received().
- Evidence: pytest tests/e2e/qa7/callback_data_timing/test_qa7_callback_data_timing_3.py: 2 passed, 1 failed; FAILED [piq:1:zz:x:0]; AssertionError: ['Something went wrong. Nothing was recorded twice; please try again.' ...]. Same error for piq:999999:xx:yy:0 in test_qa7_callback_data_timing_2.py. Passing cases: piq:999999:sp:x:0 and piq:1:sp:x:0 (known fact, missing plant or bad answer code). The other 11 forged forms tried (prd, pro, pwt, pwx with ids out of range, negative ids, overflow revs, extra fields, pad with huge ref_id) all redraw without the error line.
- Scratch test: tests/e2e/qa7/callback_data_timing/test_qa7_callback_data_timing_3.py
- Verifier (severity low): Reproduced. A piq or pio callback with an unknown 8-character fact code does FACT_BY_CODE[...], which raises KeyError. The error boundary then shows the generic error line instead of the stale-button redraw. The stale-data rule in bot-framework.md section 7.1 step 6b is written for numeric ids above MAX_ID, but old-release buttons are a plausible source. The user-visible result is only the wrong line and no data change.
- Suggested fix: In both handlers use FACT_BY_CODE.get(callback_data.fact). If it is None, call nav.refresh(notice=STALE_BUTTON_LINE) and return. Alternatively validate the fact code in the IqCb and IqOccCb models.

### photos_inputs-1: Photo screen caps a plant's timeline at 50 photos and reports 'n of 50'
- Where: `src/plantnurse/bot/plants/photos.py`:155
- Contract: bot-framework.md (Photos screen, plant card); services.md section 'attachments' (newest first, linked attachments)
- What: PhotosScreen.render calls deps.photos.attachments(plant.id, limit=50) and paginates that list, so page.total is at most 50. A plant with 51 or more linked photos shows '1 of 50' and the oldest photos can never be reached from the photo screen, although they stay on the timeline. The count is wrong for any plant past the cap. Weekly photo requests on a critical plant reach 50 photos within about a year.
- Repro: Add 52 timeline photos to one plant with deps.photos.add (tests/fakes/telegram.py _jpeg bytes), open the plant's Photos screen and read the caption counter. Expected total 52; code path gives 50. Scratch test: tests/e2e/qa7/photos_inputs/test_qa7_photos_inputs_1.py. That test does not yet reach the counter: the card navigation in the harness opens a 'Basil · Its spot' screen, so it fails earlier, and the 50 cap is shown by code reading only.
- Evidence: src/plantnurse/bot/plants/photos.py:155 `attachments = await deps.photos.attachments(plant.id, limit=50)`; line ~166 `page = paginate(attachments, params.page, PHOTOS_PER_PAGE)`; caption uses `total=page.total`. services/photos/service.py:104 default limit=50, and the query applies `.limit(max(limit, 0))`.
- Scratch test: tests/e2e/qa7/photos_inputs/test_qa7_photos_inputs_1.py
- Verifier (severity low): Code plainly caps the list at 50 before paginating, so the counter and navigation stop at 50 photos.
- Suggested fix: Fetch without the cap (or a count call plus per-page fetch with offset) in PhotosScreen.render so total and paging cover all linked photos.

### lang_readings_uk_state-3: Check-first advice after a bark reading says "ґрунт": callers drop the medium
- Where: `src/plantnurse/bot/plants/readings.py`:271
- Contract: docs/contracts/care-rules.md section 12 (a check of bark is not a check of soil); bark check kind bark_weight (section 1)
- What: On the check screen, plant is in scope (line 265) and plant.medium is known, but advice_lines(advice, lang) is called without it. advice_lines (bot/plants/common.py:150-153) calls action_word(lang, advice.action) with no medium, so the bark branch never runs and a bark plant whose advice is check_first gets "Спершу перевірити ґрунт" right after its bark check. The same missing medium is at bot/plants/triage.py:276 (action_line on the diagnosis card, where advice is the GuardedAdvice) and bot/plants/common.py:153. The plant card (screens/plant_card.py:298) passes plant.medium correctly, so the same advice reads differently on two screens. Not the accepted waiting.check/soil-walk case.
- Repro: Code reading plus the unit probe: action_word(Language.uk, DecisionAction.check_first) with no medium returns the soil wording. For a live check, record a not-ready bark reading on a stressed bark plant and open the check screen.
- Evidence: readings.py:265 plant = await deps.inventory.plant(params.plant_id); readings.py:271 lines += ["", *advice_lines(advice, lang)]; common.py:153 action=action_word(lang, advice.action) (no medium); plant_card.py:298 action=action_word(lang, advice.action, plant.medium)
- Scratch test: tests/e2e/qa7/lang_readings_uk_state/test_qa7_lang_readings_uk_state_1.py
- Verifier (severity low): action_word takes a medium and gives the bark wording; advice_lines and action_line never pass it, so a bark plant reads soil on the check screen and diagnosis card while the plant card reads bark. Not the accepted waiting.check case.
- Suggested fix: Add a medium parameter to advice_lines and action_line and pass plant.medium from readings.py:271 and triage.py:276 (and other callers).

### readings_timing-1: Second reading tap on the same check card is silently dropped (level missing from the reading operation id)
- Where: `src/plantnurse/bot/plants/readings.py`:477
- Contract: docs/contracts/care-rules.md section 1 (a wet veto is a reading that blocks watering for 24 h) and section 4 intro ("Guards limit advice, never records: care that really happened is always accepted")
- What: On_read builds the operation id from (tg, from_user, message_id, plant_id, rev) and omits the reading level. Two different level taps on the same card at the same revision (for example "Dry" then "Wet" before the card is redrawn, or a second member's tap on the same card) get the same operation id. record_reading's _first_reading then returns the first reading and the second tap is never recorded. The veto (wet) the member observed is lost, so the plant keeps its watering advice. The nudge path (handlers.py on_act, op_id at ~line 242) includes cb.level in the id, so the two paths are inconsistent. The operation id should carry the level, which is what the screen actually shows.
- Repro: tests/e2e/qa7/readings_timing/test_qa7_readings_timing_1.py: Anna opens Basil, taps "Check soil", then taps the "dry" callback and then the "wet" callback that were both on the same card (same rev 0). Run: uv run pytest -q -x tests/e2e/qa7/readings_timing
- Evidence: assert 1 == 2 where levels = ['dry'] ; callbacks were ('prd:10:dry:0', 'prd:10:wet:0'); screen after second tap shows only "✅ Recorded: Dry · 06:00 by Anna" and "💧 A watering is due today ... Water"
- Scratch test: tests/e2e/qa7/readings_timing/test_qa7_readings_timing_1.py
- Verifier (severity low): Op id omits the level, so a second different-level tap on the same message at the same revision returns the first reading and is dropped silently. Needs a stale or fast double tap (separate members have separate message ids), and Undo exists, so not high. The nudge path includes the level.
- Suggested fix: Add callback_data.level.value to the op_id arguments in on_read (and check on_read_occurrence for the same omission).

### lang_triage_uk_timing-1: Rescue plan shown days later labels its day-0 step "Today"
- Where: `src/plantnurse/bot/plants/triage.py`:456
- Contract: ai-routes.md §3 rescue_plan (day_offset = days from now, zero for today); care-advisor.md §9 rescue plan
- What: plan_view_blocks prints "Today" whenever step.day_offset == 0, and "Day N" from the plan's own offset. current_plan (care/recovery.py:607-627) returns the newest rescue/second_opinion plan with no age limit, and _view (recovery.py:651) sets starts_on to the day the plan was recorded. So a plan recorded 5 days ago still shows its day-0 step as "Today" and its day-7 step as "Day 7" when the Rescue button is tapped later. Offsets are never re-based to the current day. The member reads a stale step as due today.
- Repro: Scratch test tests/e2e/qa7/lang_triage_uk_timing/test_qa7_lang_triage_uk_timing_1.py: record a rescue StagedPlan (stages day 0 and day 7) for the first plant, advance h.clock by 5 days, call CareAdvisor.current_plan and plan_view_blocks(view, 'HEAD', Language.en). Fails on current code.
- Evidence: STARTS 2026-12-01 OFFSETS [0, 7]
BLOCKS ['HEAD', '• Today: Let the soil dry out.', '• Day 7: Look at the new leaves.', 'Keep it away from drafts.']
AssertionError: ... assert not True (the day-0 step labelled Today 5 days after the plan was recorded)
- Scratch test: tests/e2e/qa7/lang_triage_uk_timing/test_qa7_lang_triage_uk_timing_1.py
- Verifier (severity low): PlanStepView carries due_on, but plan_view_blocks labels by day_offset alone. A plan recorded days ago still shows its day-0 step as 'Today' and later steps as 'Day N' counted from the record date, with no date. Misleading label on the Rescue and revised-plan views.
- Suggested fix: Pass today into plan_view_blocks and label by due_on: 'Today' only when due_on == today, else the date (or 'overdue since ...' for past due_on); update its callers in triage.py:785 and opinion.py.

### errors_timing-2: Triage stays in TriageStates.busy when diagnose raises anything except AIError (plant deleted or photo removed mid-diagnosis)
- Where: `src/plantnurse/bot/plants/triage.py`:491
- Contract: bot-framework.md 7.10 (error boundary); care flow state after an error
- What: _run_diagnosis sets TriageStates.busy (line 491), awaits deps.intelligence.diagnose inside try/except AIError only (lines 495-510), and clears the state only after that block (lines 513-518). diagnose() in ai/diagnose.py raises PermissionDenied (111), ValidationFailed (116, 121) and NotFound from inventory.plant and photos.attachment (lines 114-119). Those escape. Concurrency case: a second member deletes the plant or attachment while the AI call is running. The error boundary then shows the error line and redraws triage with the busy step (triage.py:121-122), which offers only Cancel, and the state is never cleared. Recovery needs Cancel, or a later message once the member has left the triage screen.
- Repro: Two members, same plant. Member A opens triage with a photo and taps Diagnose. While the call runs, member B deletes the plant. The diagnose call raises NotFound at inventory.plant, which is not AIError. Expected: the flow closes or shows a normal result. Actual: TriageStates.busy persists on the triage screen. Not run as a harness test (budget); evidence is code reading.
- Evidence: triage.py:495-510 try: ... except AIError: result = None; triage.py:513-518 state cleared only after the block; ai/diagnose.py:111 raise PermissionDenied; ai/diagnose.py:114-116 raise ValidationFailed; diagnose.py:117 comment 'NotFound for an unknown one' on photos.attachment
- Scratch test: none
- Verifier (severity low): Only AIError is caught around diagnose. PermissionDenied, ValidationFailed or NotFound (plant or photo removed mid-call) escape before the state is cleared, so TriageStates.busy persists until Cancel. Narrow race and the plant is gone anyway.
- Suggested fix: Wrap the diagnose call in try/finally (or also catch NotFound and ValidationFailed) so the busy state is cleared and the flow ends on any exception.

### photos_timing-1: Two albums sent together into the triage photo step lose one album's photo ids (lost update on the tri state)
- Where: `src/plantnurse/bot/plants/triage.py`:699
- Contract: bot-framework.md section 9.7 (albums: each part passes the pipeline and a handler sees every part); plants/constants.py DIAGNOSIS_MAX_PHOTOS = 3 (diagnosis cap)
- What: on_photo reads the triage state once before the photo fetches (`data = await state.get_data()`, `ids = list(tri.get('photo_ids', []))`), awaits fetch_file and deps.photos.add for every part, then writes `state.update_data(tri={**tri, 'photo_ids': ids})`. Two album batches in the same chat that run concurrently each start from the same empty snapshot, so the later writer overwrites the earlier one. Result: 4 attachments are stored on the timeline, but the screen says '2 attached' and the diagnosis is built from only one album's ids. The sequential control shows '3 attached' (the cap), so the cause is the interleaving, not the cap logic. Photos are not lost from the timeline, but the diagnosis silently ignores the other album and the count shown is wrong. The same read-modify-write pattern exists for the photo_ids list in any concurrent photo handler.
- Repro: In a triage photo step (Fern, after Next then Cannot check now), enqueue two separate 2-photo albums (two h.session.album(ALEX_ID, 2) calls, distinct media groups), then one settle(together=True). Count stored attachments and read the screen. Control: the same two albums sent with separate send_album calls show '3 attached'.
- Evidence: Concurrent run: `CONCURRENT stored: 4 AFTER: 🩺 <b>Fern</b> · Triage / Send up to three photos... / 📷 2 attached.` then `assert '3 attached' in text or '📷 3' in text` fails. Sequential run: `SEQ AFTER: ... 📷 3 attached.` (test_qa7_photos_timing_2 passes). Scratch tests: tests/e2e/qa7/photos_timing/test_qa7_photos_timing_1.py (fails on current code) and test_qa7_photos_timing_2.py (control, passes). Both ran with `uv run pytest -q -s tests/e2e/qa7/photos_timing/` (1 failed, 1 passed).
- Scratch test: tests/e2e/qa7/photos_timing/test_qa7_photos_timing_1.py
- Verifier (severity low): on_photo reads tri state before awaits and writes it back after; two concurrent album handlers overwrite each other's photo_ids. Code shows it plainly (get_data before fetch/add, update_data after). Narrow trigger (two albums at once in the diagnosis step).
- Suggested fix: Re-read state.get_data() just before the update_data, merge ids already there (dedupe, cap at DIAGNOSIS_MAX_PHOTOS), or serialise on_photo per chat with a lock.


## Also
care_log_ukrainian-1 and care_log_inputs-1 are one defect. You may add new text keys (English and Ukrainian together) to `src/plantnurse/bot/ui/copy.py`, which another agent owns: append only, with small exact edits, never reformat or reorder it; other agents may append there at the same time.

## Rules
- Every finding gets a regression test in your own tests folder that fails before your fix and passes after. The scratch tests under `tests/e2e/qa7/` are evidence only: read them, do not edit or rely on them (they are deleted after this round). If a regression can only be shown through the e2e harness, say so under Requests and name the scratch test.
- If you judge a finding wrong after reading the code and contracts, do not change code for it: say why under Deviations, citing the contract.
- English output stays as it is except where the finding is about wrong English. Ukrainian texts follow `i18n.md` §7; the apostrophe is ʼ.
- Existing tests: change an assertion only when the finding shows the asserted behaviour is the defect; list each such change under Deviations.
- Run `uv run ruff check` and `uv run ruff format` on the files you changed only (never `--fix` over the whole of `src/plantnurse/bot`: other agents edit other bot sub-packages now), `uv run mypy src/plantnurse/bot tests/bot`, and `uv run pytest -q tests/bot/plants` plus any other bot test file your change touches. The Chief runs the whole bot suite afterwards.
- Finish with the dev report format from CLAUDE.md.

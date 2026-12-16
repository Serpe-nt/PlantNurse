# Q5-bot: QA round 5 fixes

Track: bot. Every finding below was confirmed by an independent verifier (QA round 5, 2026-12-16). Fix each at its root, in the narrowest responsible place.

## You own
- `src/plantnurse/bot/**`
- `tests/bot/**`
- `tests/e2e/test_qa5_bot.py` (new; for regressions that need the harness)

## Read
`CLAUDE.md`, and the contracts each finding names (docs/contracts/). Contract lines marked "(QA round 5, 2026-12-16)" are new rulings for this round.

## Do
1. For each finding: reproduce it, fix it, and add a permanent regression test in your own tests folder that fails before the fix. A scratch test named below may be copied and adapted; the scratch folder `tests/e2e/qa5/` is deleted after this round, so nothing may import from it.
2. If you think a finding is wrong or its suggested fix breaks a contract, do not fix it: say so under Deviations, with the contract line.
3. Other agents fix other packages at the same time in this tree. Touch nothing outside your owned paths, and run only your package's checks.

## Acceptance
- Every finding below: fixed with a regression test, or argued under Deviations.
- `make check-scope PKG=bot` passes, and the new `tests/e2e/test_qa5_bot.py` passes if you add it.

## Findings
### render-queue-1 (low): Caption edits of a photo message are checked against the 4,096 message limit, not the 1,024 caption limit

File: src/plantnurse/bot/ui/out.py:487 · Contract: docs/contracts/bot-framework.md section 9.2 rule 6 (edit on a photo message with view.photo unset edits the caption) and section 3 rule 4 (1,024 units for a caption, checked before any request)

What happens: TelegramOut.edit() calls _check(view), which uses CAPTION_LIMIT only when view.photo is set. When the target is a photo message and the new view has no photo, edit() sends EditMessageCaption (photo_hint=True) with the full text but validates it against MESSAGE_LIMIT (4096). A text of 1,025 to 4,096 units therefore goes to Telegram as a caption, which Telegram rejects as too long. The edit then comes back as EditOutcome.too_long, and the caller has no fallback in that case. In the current code the navigator avoids this path (nav.py _deliver skips the edit when old_photo and not new_photo and sends a new message instead), so the defect is latent in the present callers.

Repro: Scratch test tests/e2e/qa5/render-queue/test_qa5_render_queue_1.py::test_caption_edit_respects_caption_limit: send a photo View, then out.edit(chat, photo_msg_id, View(text='a'*1500), was_photo=True) against a fake bot that rejects captions over 1024 units. The fake bot receives an EditMessageCaption with a 1,500-unit caption. Run: uv run pytest -q tests/e2e/qa5/render-queue/ -k caption_edit

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/render-queue/test_qa5_render_queue_1.py

Finder's evidence: AssertionError: caption of 1500 units sent to a photo message (1 failed, test_caption_edit_respects_caption_limit). Code: `def _check(view): limit = CAPTION_LIMIT if view.photo is not None else MESSAGE_LIMIT` in out.py; `if op.photo_hint: return await self._bot(EditMessageCaption(... caption=v.text ...))` in edit().

Verifier: edit() calls _check(view) which uses the 1,024 limit only when view.photo is set. With photo_hint the run sends EditMessageCaption with v.text, so a 1,025 to 4,096 unit text passes the check and Telegram rejects it. Breaks bot-framework.md section 3 rule 4 (limits checked before any request). Latent: the navigator avoids this path today.

Verifier's evidence: out.py edit(): self._check(view) then 'if op.photo_hint: EditMessageCaption(caption=v.text)'. Read from code only; I did not run the cited scratch test.

Suggested fix: In TelegramOut.edit, when the target is a photo message (the computed photo flag) and view.photo is None, check the text against CAPTION_LIMIT and raise ValidationFailed(text, too_long). Do this before queuing, by giving _check a caption flag.

### rooms-windows-1 (low): Typed room name after a refusal is routed to the chat, not the room flow

File: src/plantnurse/bot/flows/rooms.py:271

What happens: When finish() refuses the name (too_long or empty), on_name has already cleared the typed-text state (state.set_state(None) before answered()). The screen then shows 'What is the room called?' with preset buttons and 'Type another name', but the flow is not waiting for text. A name typed straight away is not taken by the room flow; it goes to the chat handler, which answers 'Which plant is this about?'. The member sees the question repeated, and their text is handled as a chat message. The fix would be to set SetupFlow.room_name again when the name is refused (or in refresh after the name is dropped).

Repro: tests/e2e/qa5/rooms-windows/test_qa5_rooms_windows_1.py: /home, Rooms, Add room, Type another name, send 60 x chars, Indoor room, N, Small, Open sky (notice 'too long'), then send_text('Kitchen two').

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/rooms-windows/test_qa5_rooms_windows_1.py

Finder's evidence: AssertionError: TYPED-NAME-IGNORED screen after send: Which plant is this about? (the room is not created; the test asserted 'is ready' in the screen). PICK_LINE is defined in src/plantnurse/bot/chat/constants.py:27.

Verifier: I ran the scratch test and it fails as described. on_name clears the FSM state before answered(). When finish() refuses the name, only draft.pop('name') runs and refresh shows 'What is the room called?' in non-typing mode. A name typed straight after the notice goes to the chat handler ('Which plant is this about?'). The screen has a 'Type another name' button, so the member can recover, but the typed text is mishandled as chat.

Verifier's evidence: pytest tests/e2e/qa5/rooms-windows/test_qa5_rooms_windows_1.py: AssertionError 'TYPED-NAME-IGNORED screen after send: Which plant is this about?'. rooms.py lines 246-254 and 293-297.

Suggested fix: In the ValidationFailed branch for field 'name' in finish(), call state.set_state(SetupFlow.room_name) before nav.refresh(notice=...), so question_view shows the typing prompt and the next text is taken as the name.

### weather-1 (low): City search outage notice promises a "skip" the screen does not offer

File: src/plantnurse/bot/flows/setup_city.py:45

What happens: DOWN_NOTICE says "Try again in a minute, or skip for now." It is shown by on_text via nav.refresh(notice=...) while the flow is in SetupFlow.city_text. In that state CityPickScreen.render returns only one row, cancel_button() ("✖ Cancel"). The no-candidates view offers only "🔎 Search" and Cancel. No skip button exists in the city flow (grep of bot/flows/setup_*.py finds the word only in this notice). The "Skip for now" buttons live in onboarding.py on its own screens, so the notice points the user at an option that is not on the screen where it appears. Wording only; no crash or data effect.

Repro: Make search() raise NotAvailable (geocoder down) while in the city_text state, then read the rendered view: the notice text contains "skip for now" and the rows contain only the Cancel button. Not run as a test.

Finder's evidence: setup_city.py:45 DOWN_NOTICE = "City search is not available right now. Try again in a minute, or skip for now."; CityPickScreen.render, state == SetupFlow.city_text branch: return View(text=text, rows=((cancel_button(),),), back=False). grep -rn "skip" src/plantnurse/bot/flows/setup_*.py returns only line 45.

Verifier: DOWN_NOTICE says skip for now; the city_text screen offers only Cancel. Wording mismatch only.

Verifier's evidence: setup_city.py:45 per finding; rg shows no skip button in setup flow.

Suggested fix: Change DOWN_NOTICE to 'Try again in a minute, or cancel.'

### occurrences-1 (low): Snoozed task keeps the label "snoozed to <date>" on and after the day it is due

File: src/plantnurse/bot/nudges/render.py:367 · Contract: care-rules.md section 9.4 (snooze moves the occurrence to a later day; the item counts from snoozed_until) and section 7.1 (a snoozed item counts from its snoozed_until); nothing in the contract asks for the 'snoozed to' line once that day has come

What happens: Tasks.snooze sets state=snoozed and snoozed_until. Nothing moves the state back to open when snoozed_until arrives (grep of TaskState.snoozed transitions: only tasks.py:678 sets it, and redate resets it). So on the snooze day, and on every later day while the item is still open, render.py:367 appends '↳ snoozed to <that past or current date>' to the item line, even though the item is due and shown in that message. The line is confusing for a user (the item says it was snoozed to today, or to yesterday, and is still in the list as due). Verified with the e2e harness: Monstera watering snoozed on Wed 2 Dec, then the Thu 3 Dec care message shows it as due with the line '↳ snoozed to Thu 3 Dec'; the Fri 4 Dec message, where it is overdue, still shows '↳ snoozed to Thu 3 Dec'.

Repro: tests/e2e/qa5/occurrences/test_qa5_occurrences_1.py: morning(DAY2), tap_item Monstera water, tap 'Snooze to tomorrow', morning(DAY3) and morning(DAY4), assert 'snoozed to' not in the care message text. Both tests fail on the current code.

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/occurrences/test_qa5_occurrences_1.py

Finder's evidence: AssertionError: due today but says snoozed: ['2. 💧 <b>Monstera</b> - water. About 1250–2100 ml, soak and drain. (estimate)', '   ↳ snoozed to Thu 3 Dec', ...]; second test: 'overdue, still says snoozed: [... '   ↳ snoozed to Thu 3 Dec' ...]'. 2 failed in 28.80s.

Verifier: render.py:367 prints 'snoozed to <date>' whenever state is snoozed, even when that date is today or past and the item is shown as due. Contract does not require it then. Cosmetic.

Verifier's evidence: render.py:366-367 condition has no date check; scratch test per finding.

Suggested fix: Add the snoozed line only when occ.snoozed_until is later than the message's local date.

### photos-1 (medium): AI outage during a photo comparison shows "I could not tell from this photo" instead of the compare-failed line

File: src/plantnurse/bot/nudges/sheets.py:305 · Contract: docs/contracts/ai-routes.md PhotoComparison rule 7 (unavailable gives inconclusive with reason unavailable, and the bot offers Retake). The user-facing wording is the bot's own (nudges constants COMPARE_FAILED_LINE, never used).

What happens: When the Claude API is down, PhotoComparer.compare returns inconclusive with inconclusive_reason="unavailable" (ai/compare.py lines 167 and 175). The bot's sheet renders PHOTO_WORD["inconclusive"] for every inconclusive result, ignoring the reason, so the member is told the photo itself was unclear ("I could not tell from this photo. No status was changed."). The intended outage wording, COMPARE_FAILED_LINE ("The photo is saved, but I could not compare it just now."), is defined in bot/nudges/constants.py:37 and referenced nowhere. The photo_fallback path that would map an exception to outcome "failed" is never reached for an outage, since compare does not raise AIUnavailable.

Repro: Scratch harness test: create a photo_request occurrence for Monstera, open it from the 08:00 care message, Send photo, send a photo (first photo, no earlier one, no API call), tap Retake, call h.ai.unavailable(), send a second photo. The sheet then reads the "could not tell from this photo" line.

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/photos/test_qa5_photos_1.py

Finder's evidence: uv run pytest -q -x tests/e2e/qa5/photos/test_qa5_photos_1.py -> 1 failed. Assertion: 'could not tell from this photo' is contained in the sheet text: "✅ You did this at 08:00. 🤷 I could not tell from this photo. No status was changed."; rg shows COMPARE_FAILED_LINE only defined in src/plantnurse/bot/nudges/constants.py:37.

Verifier: compare returns inconclusive with reason 'unavailable' on AIUnavailable/AIError; sheets.py renders PHOTO_WORD['inconclusive'] regardless, telling the owner the photo was unclear during an outage. COMPARE_FAILED_LINE is defined but unused.

Verifier's evidence: ai/compare.py:166-175 return _inconclusive(..., 'unavailable'); constants.py:37 unused; sheets.py:305 uses PHOTO_WORD.get(photo.outcome).

Suggested fix: Carry the inconclusive reason into the stored photo result in photo.py; in sheets.py show COMPARE_FAILED_LINE when the reason is unavailable or invalid_output, still with the Retake button.

### urgent-alerts-1 (low): Frost alert text shows "-0 °C" for a forecast minimum between -0.5 and 0 °C

File: src/plantnurse/bot/nudges/singles.py:76 · Contract: nudges.md section 3 (rendering of urgent alerts, wording a user sees); care-advisor.md section 9 (frost payload carries the forecast minimum)

What happens: alert_view formats the frost forecast minimum with f"{p.forecast_min_c:.0f}". Any value in (-0.5, 0) rounds to the string "-0", so a plain forecast of slightly below freezing reads as "down to -0 °C". The frost threshold (species minimum + 2 °C) lets such a value through, so this is reachable on a normal frost night. Heat and gust text have the same format pattern but cannot go negative, so only frost is affected. Fix: normalise the rounded value (for example add 0.0 after rounding or format with an explicit sign-aware helper) in the shared formatter.

Repro: Scratch test tests/e2e/qa5/urgent-alerts/test_qa5_urgent_alerts_1.py: balcony household, raise_alert("frost:qa5probe", UrgentAlertKind.frost, (basil,), FrostPayload(forecast_min_c=-0.4, species_min_c=10.0, first_cold_hour=...)), advance one tick, read Alex's messages.

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/urgent-alerts/test_qa5_urgent_alerts_1.py

Finder's evidence: Delivered text: '❄️ <b>Frost warning</b>\nForecast: down to -0 °C from Tue 1 Dec 23:00. Basil can take 10 °C.' Test fails at assert "-0 °C" not in texts[0]. pytest: 1 failed in 9.37s.

Verifier: f'{x:.0f}' of -0.4 gives '-0'. Reachable on a normal frost night. Cosmetic.

Verifier's evidence: singles.py:76 formats p.forecast_min_c:.0f directly.

Suggested fix: Format round(p.forecast_min_c) as an int (round returns int, so -0.4 gives 0), or add 0.0 after rounding.

### plant-card-1 (low): Archived plant card offers Check soil and Diagnose, and tapping them shows a dead-end message

File: src/plantnurse/bot/plants/__init__.py:175 · Contract: docs/contracts/bot-framework.md section 9 rule 3 (plant_card, line 427): an archived plant's card shows no Log care and no Ask. Check soil and Diagnose are not hidden for archived plants, so the card offers actions the bot then refuses.

What happens: The card for an archived plant still shows '👆 Check soil', '🩺 Diagnose', '📷 New photo' and '🖼 Photos'. Check soil has no visibility guard (only Log care and Ask are hidden when archived). Tapping Check soil and then Dry or Moist shows the question again with the text 'That item no longer exists.' The stored answer is refused, so the user gets a confusing message and the question stays on screen. Diagnose opens 'This plant is archived.' with no way forward except Back. The contract names only Log care and Ask as hidden, so this is confusing UX more than a clear contract breach; the owner should decide whether Check soil and Diagnose should also be hidden for archived plants.

Repro: Helper anna opens Basil's card, the admin archives Basil through h.services.inventory.archive, anna taps Light then Back, the card still lists '👆 Check soil'. Tapping Check soil then Dry shows 'That item no longer exists.' and the question with Dry/Moist/Wet still on screen. No care row is written.

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/plant-card/test_qa5_plant_card_2.py

Finder's evidence: Scratch run output: ARCH_CARD_ANNA buttons ['👆 Check soil', '🩺 Diagnose', '📷 New photo', '🖼 Photos', '☀️ Light', ...]; AFTER_DRY text 'That item no longer exists.\n\n👆 Basil\nHow does the soil feel a finger deep...'; CARE_ROWS []. DIAG_ARCH text 'This plant is archived.' followed by the card. Failing assert in scratch test: AssertionError: ['👆 Check soil', '🩺 Diagnose', ...] (the Check soil button is listed).

Verifier: Card for archived plant offers Check soil and Diagnose. Both are then refused (readings.py _archived() returns GONE_LINE 'That item no longer exists.'; triage says 'This plant is archived.'). Contract line 427 hides only Log care and Ask, but a visible button that dead-ends with a wrong message is real UX defect.

Verifier's evidence: plants/__init__.py: check_soil CardAction has no visible=; log_care has visible=archived_at is None. readings.py lines 567/586/661/690 refuse archived with GONE_LINE.

Suggested fix: Add visible=lambda ctx, plant: plant.archived_at is None to check_soil and diagnose card actions (and Photos upload if refused). Ask owner/contract owner to extend the line-427 sentence.

### inventory-1 (medium): Moving a plant through the bot's room step turns an unentered height into an entered-looking preset and changes its canopy height

File: src/plantnurse/bot/plants/edit.py:225 · Contract: docs/contracts/services.md §5 (Spot and height): "`place` with `height_preset` None keeps the preset and source (so an estimate stays `default`)"; "moving to another room is `place` with that room"

What happens: The room step of Edit (on_edit, act == "room") calls inv.place with height_preset=placement.height_preset and canopy_height_m=placement.canopy_height_m. For a plant whose height was never entered (height_source default, preset table, canopy 0.8 m, which is what create_plant produces), passing a non-None preset makes place() record source `preset` and recompute the canopy height from the preset (0.8 m becomes 0.9 m). The move therefore silently changes the plant's height estimate, and the estimate stops being labelled as one. The contract's keep path (height_preset None) is the one that preserves the estimate. Side effect: the default-source rule in the plant-height and canopy logic (services.md §5, 'while the height is the unentered default') no longer applies after a move.

Repro: Scratch test tests/e2e/qa5/inventory/test_qa5_inventory_3.py: load the household, create_plant in rooms[0] (height_source default), then call inventory.place with the same PlacementInput the bot builds for the room step (room_id=rooms[1].id, x_m=None, y_m=None, height_preset=cur.height_preset, canopy_height_m=cur.canopy_height_m). Then read placement_at.

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/inventory/test_qa5_inventory_3.py

Finder's evidence: BEFORE 1 default table 0.8 / AFTER 2 preset table 0.9 (room_id, height_source, height_preset, canopy_height_m). Assertion fails: AssertionError: assert <HeightSource.preset: 'preset'> is <HeightSource.default: 'default'>. Fix idea: in the room step pass only room_id, x_m=None, y_m=None, canopy_width_m (height_preset None keeps preset, source and height), or pass height_preset=None.

Verifier: Edit room step passes current height_preset and canopy_height_m to inv.place. place() treats non-None preset as an entered choice: source becomes preset and canopy recomputed (0.8 to 0.9). services.md section 5 says height_preset None keeps preset and source so an estimate stays default.

Verifier's evidence: edit.py 221-231 passes height_preset=placement.height_preset; inventory/service.py place(): preset None branch keeps source, else source = preset/entered.

Suggested fix: In the room step build PlacementInput with height_preset=None and canopy_height_m=None (room_id, x_m=None, y_m=None only), so place keeps the preset, source and height. Add a test that a default-source plant stays default after a move.

### add-plant-1 (low): Typed plant name near 4096 units breaks the room question: Something went wrong, flow dropped

File: src/plantnurse/bot/plants/intake.py:0 · Contract: CLAUDE.md Telegram convention (4,096 UTF-16 units per message); no typed-name length bound in docs/contracts

What happens: on_name (AddStates.typing, F.text) stores any text up to Telegram's 4,096-char message limit as the species name with no length check. _room then renders f"{head}\nWhere does {esc(name)} live?", which exceeds 4,096 UTF-16 units once the name is about 3,900+ units. The render fails and the user sees the generic error line; the flow falls back to Home and the typed name is lost. A 1,900-emoji name (3,832 units) renders fine. Nothing in the contracts caps species names at intake (the 40-char limit applies only to nicknames, and the default nickname is truncated silently in services/inventory/service.py:503).

Repro: Harness: send_text('/add'); tap '📝 Add without a photo'; send_text('🌿' * 2040) (4,080 UTF-16 units, a legal message). Screen becomes 'Something went wrong. Nothing was recorded twice...' + Home. With '🌿' * 1900 the room question renders (3,832 units).

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/add-plant/test_qa5_add_plant_1.py (currently passes with 1900; set to 2040 to fail)

Finder's evidence: Run 1 (2040 emoji): received text 'Something went wrong. Nothing was recorded twice; please try again.\n\n🌿 <b>PlantNurse</b>...'. Run 2 (1900 emoji): screen starts '🌱 <b>Add a plant</b>\nWhere does 🌿...' rendered_length 3832. Also 'x'*4000 gave a 4041-unit room screen without error, so the threshold is the room text, not the name alone.

Verifier: on_name accepts any text with no length bound; the room question embeds the name and exceeds 4096 units for very long names, so render fails and the flow is lost with a generic error. Reachable only by pathological input.

Verifier's evidence: intake.py on_name: name = (message.text or '').strip(); no cap before state.update_data and nav.refresh().

Suggested fix: In on_name reject or truncate names above a sane limit (e.g. 80 chars) with a notice 'Please use a shorter name.' before resolving the species.

### today-1 (low): Today silently drops due items past 30 buttons; hidden items have no route to them

File: src/plantnurse/bot/screens/today.py:0 · Contract: docs/contracts/bot-framework.md §11 item 6 (every due item grouped by room, each with a button to task_sheet or plant_card); §9.4 paging exists but Today does not use it; §9.2 Plants rows show one next action per plant only

What happens: MAX_DUE_BUTTONS = 30 caps due rows in TodayScreen.render. Items past the cap get no button and no paging. The text says '…and N more. Open Plants to see them.' but the Plants screen has one row per plant (next expected action only), so the hidden occurrences cannot be reached from Today or Plants. With a long absence (many due items) the user cannot act on the rest. Plant card reachability not verified.

Repro: uv run pytest -q -x -s tests/e2e/qa5/today/test_qa5_today_3.py : 12 plants, Basil gets all 22 kinds due today plus 4 kinds on each other plant; Today shows 30 task buttons and text '…and 65 more. Open Plants to see them.'

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/today/test_qa5_today_3.py

Finder's evidence: TOTAL_BTNS 34 TASKS 30 / TAIL …and 65 more. Open Plants to see them.

Verifier: Cap of 30 due buttons hides the rest. Contract 6 says every due item has a button. The 'Open Plants to see them' hint is wrong, because Plants and the card show only one next action per plant and no task list. Items reappear as visible ones are completed, so data is not lost, and 65 due items is a contrived load.

Verifier's evidence: today.py line 31 MAX_DUE_BUTTONS=30; lines 111-126 hide extras and append the 'Open Plants' hint; plant_card.py has no occurrence listing.

Suggested fix: Add a More button with a page param (bot-framework section 9 paging) for due items, or change the hint to say the rest appear as these are done; drop the 'Open Plants' wording.

### home-nav-1 (low): Today's Upcoming section repeats items already listed as due today

File: src/plantnurse/bot/screens/today.py:150 · Contract: docs/contracts/bot-framework.md section 4 row 'today' and section 6 item 6 (Upcoming from Engine.upcoming(today)); engine.md UpcomingDay/PlantUpcoming

**Chief ruling (bot-framework.md §11 `today`, amended): Upcoming leaves out every plant whose item is already in the due list above it.**

What happens: Today lists each due item under its room, then appends an 'Upcoming' block built from Engine.upcoming(today). That block does not skip plants whose next action is today, so the same items appear twice on one screen. In the demo household, 'Answer a question · Monstera' is in the Living room list and '• Monstera: Answer a question Tue 1 Dec' is in Upcoming, under the header 'Tue 1 Dec'. Upcoming is meant to look ahead. The contract text literally accepts this, so treat it as a UX ambiguity to decide, not a clear breach.

Repro: Run tests/e2e/qa5/home-nav/test_qa5_home_nav_2.py (it writes probe_2.json and fails on purpose). Alex sends /start, taps 📅 Today, and the 'today' key in probe_2.json shows the due list and the Upcoming block together.

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/home-nav/test_qa5_home_nav_2.py

Finder's evidence: Today text: 'Living room / ❓ Answer a question · Monstera' and then 'Upcoming / Next care day: Wed 2 Dec · 12 plants (estimate) / • Monstera: Answer a question Tue 1 Dec / • Sansevieria: Answer a question Tue 1 Dec / • Pothos: Fix a risk Tue 1 Dec ...', with the screen header '📅 Today · Tue 1 Dec'. Source: today.py _upcoming() takes every up.plants entry with next_on not None and does not filter by ctx.today.

Verifier: Upcoming block repeats plants already listed as due today, so the same item appears twice on one screen. Contract text allows it literally but it reads as a duplicate; the owner would see it.

Verifier's evidence: today.py _upcoming(): planned = [p for p in up.plants if p.next_on is not None], no exclusion of next_on <= ctx.today.

Suggested fix: Skip plants whose next_on <= ctx.today in _upcoming; keep the next-care-day line. Confirm with the owner as a contract wording point (bot-framework.md section 11 item 6).

### callback-data-1 (low): Out-of-range integer in forged callback data shows the generic error line and logs an error instead of the stale-button line

File: src/plantnurse/bot/ui/callbacks.py:69 · Contract: docs/contracts/bot-framework.md section 5 rule 2 (int worst case is 16 digits, 2^53 - 1) and rule 8 (data that does not parse gets STALE_BUTTON_LINE); section 7 rule 10 (error boundary)

What happens: _unpack_value turns any digit string into a Python int with no range check: `if base is int: return int(raw)`. The cgo path in runner.py only catches ValueError, so a 20+ digit id passes unpacking and reaches the service, where SQLite raises OverflowError. The error boundary then shows ERROR_LINE ("Something went wrong...") and logs 'update failed' with error_type OverflowError. The same happens for the plain-int factories InviteRevoke.invite_id and MemberRemoveDo.member_id (src/plantnurse/bot/flows/members.py:73-77): a forged payload with a 20-digit id gets the error line. In-range garbage (abc, empty, negative, extra fields) is handled correctly by all of these: stale or gone lines, no error. Only the out-of-range id is affected, and the bot never sends such ids itself, so this needs tampered or forged data.

Repro: Start the harness, send /start as h.alex, tap_data(screen, 'cgo:cc:99999999999999999999999999') and capture log records with message 'update failed'. Same for 'fir:99999999999999999999999' and 'fmd:99999999999999999999:0'.

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/callback-data/test_qa5_callback_data_2.py

Finder's evidence: Probe output: 'cgo:cc:99999999999999999999999999 => Something went wrong. Nothing was recorded twice; please try again.' Caplog: [('OverflowError', 'cgo')]. 'fir:99999999999999999999999' => 'Something went wrong...'; 'fmd:99999999999999999999:0' => 'Something went wrong...'. Compare 'cgo:cc:abc' => 'That button is out of date.' and 'cgo:cc:-1' => 'That item no longer exists.'

Verifier: _unpack_value does int(raw) with no range check; only ValueError is caught in the cgo path, so a 20+ digit id reaches SQLite and raises OverflowError, giving ERROR_LINE instead of STALE_BUTTON_LINE. Contract bot-framework §5 caps ints at 2^53-1. Needs forged data, so low.

Verifier's evidence: callbacks.py:69 `if base is int: return int(raw)`; runner.py:124 `except ValueError` only. Not re-run; code shows it plainly.

Suggested fix: In _unpack_value raise ValueError when the int is outside 0..2**53-1 (or abs > 2**53-1). The same factories used by fir/fmd then also give the stale line.

### people-1 (medium): Admin is shown as "Admin" forever: the bot never calls Users.touch_profile

File: src/plantnurse/services/people/service.py:132 · Contract: docs/contracts/services.md §4 and §3 (ensure_admin creates the admin with display name "Admin" until touch_profile; touch_profile updates the display name when it differs); docs/contracts/events.md (member_updated from touch_profile)

**Chief ruling (services.md Users rule 4, amended): the bot calls Users.touch_profile(sender id, sender full name) on each private update from a resolved member. It writes nothing when the name is unchanged.**

What happens: ensure_admin creates the admin row as "Admin" and the contract says that name holds "until touch_profile". In the production bot nothing calls touch_profile: grep over src/ finds the only caller in src/plantnurse/services/__init__.py-adjacent code is none, and bot/middlewares/actor.py only calls users.resolve. touch_profile is called only from tests and tests/fakes/household.py. So in a real household the admin never gets their Telegram name. The Members screen shows "Admin (you) · admin", and every care line, notice and history entry that names the admin ("done by ...", "by ...") shows "Admin". Helpers get their name at redeem_invite, so only the admin is affected. Only the demo load (load_household calls touch_profile(100001, "Alex")) hides this.

Repro: Start the harness with load=False (fresh household, admin bootstrapped from ADMIN_USER_ID by ensure_admin), send /home as alex, open Settings then Members. The member line reads "Admin (you) · admin".

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/people/test_qa5_people_1.py

Finder's evidence: Scratch test tests/e2e/qa5/people/test_qa5_people_1.py fails: AssertionError: 👥 <b>Members</b>\nAdmin (you) · admin  (assert 'Alex (you)' in ...). grep: `grep -rn touch_profile src` returns only the protocol definition and the service implementation.

Verifier: touch_profile has no caller in src. grep finds only the protocol and the implementation. The admin is created as 'Admin' and never gets their Telegram name. Members, notices and history show 'Admin' for the admin in a real household. Helpers get a name in join.py.

Verifier's evidence: grep touch_profile src: domain/services.py:177 and services/people/service.py:132 only. bot/middlewares/actor.py only resolves. services.md 91: the name is 'Admin' until touch_profile.

Suggested fix: In the bot actor middleware, call Users.touch_profile(from_user.id, from_user.full_name) for resolved members on private messages and callbacks. It is a no-op and writes no event when the name is unchanged.

### web-today-1 (low): Dashboard says nothing is due but names today as the next care day, when an early decision item sits on a preferred care day

File: src/plantnurse/web/api/dashboard.py:79 · Contract: docs/contracts/web-api.md section 10.11 rules 1, 3 and 4; docs/contracts/care-rules.md section 7 rules 1-2 (line 100: early decision item shown on Today only from its due day)

**Chief ruling (bot-framework.md §11 `today`, amended): Upcoming names the first care day after today, never today itself, and leaves out every plant whose item is already in the due list. Do this in the bot Today screen.**

What happens: With household preferred care day = today (Tuesday), and an open decision-origin watering whose due_on is tomorrow (its window already includes today), GET /api/dashboard returns due = [] because Occurrence.on_today_list hides the early item. But upcoming.next_care_day is today (2026-12-01) with next_care_day_plant_count 1, since Engine.upcoming (care_windows/part.py, care_days() plus the window-based rows) counts the early item's window. The frontend (webapp/src/screens/dashboard/Dashboard.tsx emptyDueText) then renders 'Nothing to do today. Next care day: Tuesday (1 plant).' on Tuesday itself. The text contradicts itself, and it contradicts the care message that goes out that day, which does carry the item (care-rules section 7 rule 2). The same pattern exists in the bot Today/Upcoming (bot/screens/today.py uses the same engine), so this is a shared engine and text problem, not a web-only one. Whether the Upcoming strip should skip early decision items is a contract question, so the Chief should decide before the fix.

Repro: tests/e2e/qa5/web-today/test_qa5_web_today_1.py: set preferred_care_days=(2,), create an early decision water occurrence due 2026-12-02 via make_task, then call /api/dashboard on 2026-12-01.

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/web-today/test_qa5_web_today_1.py

Finder's evidence: stdout: DUE [] EARLY 1 NEXT 2026-12-01 1 DAY0 {'day': '2026-12-01', 'is_care_day': True, 'plant_ids': [1], 'occurrence_ids': [1]}; AssertionError: Today is empty and says 'Next care day' is today: 2026-12-01 (1 plants)

Verifier: Today hides an early decision item until its due day (care-rules 7.2). Engine.upcoming still counts it, so on a preferred care day the dashboard shows 'Nothing to do today. Next care day: <today>'. The text contradicts itself. The care message that day does carry the item.

Verifier's evidence: Finding output: DUE [] and next_care_day 2026-12-01 equal to today. web-api.md 534 builds the text from upcoming.

Suggested fix: In the dashboard empty-state text, ignore a next_care_day equal to today, or use next_care_day from the first upcoming day after today. Show a 'care message today' hint when it is today. Do the same in the bot Today/Upcoming.

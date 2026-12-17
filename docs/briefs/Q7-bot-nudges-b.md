# Q7-bot-nudges-b: QA round 7 fixes

Confirmed findings from the 500-agent QA round (2026-12-16). Each was reproduced or shown in the code by a verifier. Fix each at its root, in the narrowest place that is correct.

## You own
- `src/plantnurse/bot/nudges/**`
- `tests/bot/nudges/test_q7b.py`

## Read
`CLAUDE.md`, the contracts each finding names, `docs/contracts/i18n.md` for any text change.

## Findings
### photos_inputs-2: Album partially saved in a photo request is treated as not saved
- Where: `src/plantnurse/bot/nudges/photo.py`
- Contract: bot-framework.md section 9.7 (album batch: each part passes through the pipeline); ai-routes.md PhotoComparison (both photos stay on the timeline)
- What: In photo_fallback's handle(), the loop over batch.messages stores `later = later or att` and, on ValidationFailed or TelegramAPIError from any part, sets `later = None` and stops, discarding the reference to a part that was already added. If the first part is saved and a later part fails, the code takes the 'still waiting' branch: the wait stays open, the sheet is redrawn with no notice, and the request is not completed although a photo is on the timeline. The member sends again and a second copy of that photo is stored.
- Repro: Send an album of two images on a photo request, with photos.add raising ValidationFailed for the second part (monkeypatch the service instance). Expect the first photo to count: the request completes and the sheet shows the comparison. Code path: request stays open, later is None.
- Evidence: src/plantnurse/bot/nudges/photo.py photo_fallback.handle: `later = later or att` inside the loop, then `except (ValidationFailed, TelegramAPIError): later = None` followed by `if later is None: rt.mem.waits[...] = wait; await redraw(...)`.
- Scratch test: none
- Verifier (severity low): photo.py handle(): the except clause sets later = None after earlier parts were saved. The request then stays waiting although a photo is already on the timeline, and a resend stores a duplicate. It needs an album in which one part fails, which is rare.
- Suggested fix: In the except clause, keep any attachment already saved. For example, catch inside the loop per message, skip the failing part, and only use the still-waiting branch when no part was saved.

### photos_contract-1: Photo request: a failed album part is dropped silently, the rest of the album is abandoned and the sheet gives no reason
- Where: `src/plantnurse/bot/nudges/photo.py`:96
- Contract: bot-framework.md section 9.7 (album parts each pass the pipeline; a failed file must not be lost unexplained). Consistency with photo_failure_line used by bot/plants/intake.py:297, bot/plants/triage.py:718 and bot/plants/photos.py:128.
- What: In photo_fallback, the loop over batch.messages calls deps.photos.add per part. The first exception (ValidationFailed, or TelegramAPIError from GetFile for a file Telegram will not hand over, e.g. an image document that is too big) exits the loop, so later parts of the album are never attempted. The except at lines ~104-108 sets later = None, which only means 'still waiting': the sheet is redrawn unchanged (waiting line only, no notice). Parts before the failing one are already saved on the timeline, so the member sees no evidence of what was saved and nothing tells them which photo failed. The other photo entry points (intake, triage, plant photos) show photo_failure_line(exc, lang) in this case; nudges/photo.py does not. The member has to guess and may resend the whole album, creating duplicates of the saved parts (operation IDs are per message, so the first part is not deduplicated against the resend).
- Repro: tests/e2e/qa7/photos_contract/test_qa7_photos_contract_2.py: a photo_request occurrence is due, Alex taps Send photo, then sends an album of 3 while PhotoService.add is wrapped to raise ValidationFailed on the 2nd call.
- Evidence: after - before == 1 (only part 1 saved; parts 2 and 3 never attempted), and the sheet text after the album is unchanged: '📷 Monstera · Send a photo / 📷 Send the photo now, as a photo, and I will add it to the plant.' The assertion that the member is told something went wrong fails; the count assertion passes.
- Scratch test: tests/e2e/qa7/photos_contract/test_qa7_photos_contract_2.py
- Verifier (severity low): The code plainly shows it. One bad album part aborts the loop and drops the remaining parts. The wait is re-armed with no failure line, while intake, triage and photos show photo_failure_line in the same case. Parts already saved are not reported.
- Suggested fix: Wrap each part in its own try. Keep the first saved attachment as `later` and carry on to the comparison. For parts that failed, pass photo_failure_line(exc, lang) as the notice to redraw. Re-arm the wait only when nothing was saved.

### photo_compare_contract-1: Long model evidence leaves the photo sheet stuck on "Working on it…" with no outcome and no Retake
- Where: `src/plantnurse/bot/nudges/photo.py`:135
- Contract: ai-routes.md PhotoComparison rules 4 and 7 (evidence is the visible text; the bot must show an outcome); bot ui 4096-unit message limit (CLAUDE.md Telegram conventions)
- What: CompareOutput.evidence (domain/ai.py:845) and retake_hint have no length clamp (ai/schemas/decisions.py clamp_compare only fixes inconclusive_reason). photo.py:135 passes evidence straight into PhotoResult, and sheets.py:331-332 renders it with esc(). When the rendered sheet exceeds 4096 UTF-16 units, Telegram rejects the edit as too long (ui/out.py edit branch returns EditOutcome.too_long). The redraw then does not land, so the page stays on the working line. The user sees no verdict, no Retake, and no status change explanation. A 2,830-char evidence control renders and shows its outcome, so the length limit is the trigger.
- Repro: Scratch test: start_harness, photo_request occurrence, Send photo, send_photo (earlier), Retake, then h.ai.script("photo_compare", ok(CompareOutput(outcome=worse, evidence=<4019 chars>, ...))), send_photo. Then read alex.text_of(page).
- Evidence: Long case page text ends with "Working on it…" (rendered ~67 units of working line, no verdict). Control with 2679-char evidence shows the sheet with the outcome. Assertion failed: AssertionError: 📷 <b>Monstera</b> · Send a photo (test_qa7_photo_compare_contract_2.py:57).
- Scratch test: tests/e2e/qa7/photo_compare_contract/test_qa7_photo_compare_contract_2.py
- Verifier (severity low): CompareOutput.evidence and retake_hint have no clamp. A sheet over 4096 units is rejected as too long, so the working line stays with no verdict and no Retake. It is reachable only with unrealistically long model evidence (about 4000 characters).
- Suggested fix: Clamp evidence and retake_hint in ai/schemas/decisions.py clamp_compare to about 600 characters. In the sheet renderer, truncate the shown evidence so the sheet fits MESSAGE_LIMIT.

### render_queue_ukrainian-1: Nudge page photo comparison shows English "Working on it…" to a Ukrainian member
- Where: `src/plantnurse/bot/nudges/photo.py`:159
- Contract: bot-framework.md §9.6 (working state, lang param); i18n.md (Ukrainian member gets Ukrainian screens)
- What: hold() calls working(out, chat_id, message_id=page.message_id, view=view) without lang. working() in src/plantnurse/bot/ui/working.py:39 defaults lang=Language.en, so the working line appended to the sheet is line(en,'working') = "Working on it…" instead of the Ukrainian "Працюю…" (copy.py:176). Every other working() caller in nav.py:188 passes lang=await self._rt.language(actor). The English line stays on a Ukrainian sheet for the whole photo comparison (several seconds) until redraw() replaces the sheet. Transient, but English text in a Ukrainian screen. Fix: pass lang=await rt.language(actor) in hold().
- Repro: Scratch test tests/e2e/qa7/render_queue_ukrainian/test_qa7_render_queue_ukrainian_1.py: call working(out, 42, message_id=7, view=<uk sheet>) with no lang; the EditMessageText text ends with 'Working on it…'. Control with lang=Language.uk ends with 'Працюю…' and passes.
- Evidence: AssertionError: '<b>Полив</b>\nПеревірте ґрунт сьогодні\n\nWorking on it…'.endswith('Працюю…') is False. Control test passes (1 passed). Code: nudges/photo.py:159 `return working(out, chat_id, message_id=page.message_id, view=view)`; ui/working.py:39 `lang: Language = Language.en`; copy.py:34 "Working on it…", copy.py:176 "Працюю…".
- Scratch test: tests/e2e/qa7/render_queue_ukrainian/test_qa7_render_queue_ukrainian_1.py
- Verifier (severity low): hold() calls working() without lang, so the working line is English ('Working on it…') on a Ukrainian sheet. nav.py passes the member's language.
- Suggested fix: In hold(), pass lang=await rt.language(actor) to working(). Pass it from make_ctx(...).lang if that is already at hand.

### lang_engine_uk_timing-1: Ukrainian stale-advice notice tells a clay-pebble member to check the soil
- Where: `src/plantnurse/bot/nudges/sheets.py`:97
- Contract: docs/contracts/i18n.md section 4 (rule 1: text composed for display in the reader's language, Ukrainian wording must be correct for the plant); care-rules.md section 1 (clay pebbles use the reservoir check kind, not soil)
- What: stale_changed() passes the medium to action_word(), but action_word (src/plantnurse/bot/ui/copy.py:283-285) only special-cases bark. For a clay_pebbles_reservoir plant whose advice changed to check_first, the Ukrainian notice reads 'Порада змінилася: Спершу перевірити ґрунт.' ('the advice changed: check the soil first'). A clay-pebble plant has no soil. The same wrong noun is used in the stale check text for that medium. The English 'Check the soil first' has the same root cause. Reachable: can_complete returns AdviceChanged for a watering/refill occurrence whenever guarded_advice.action is check_first (engine/evaluation/engine.py:264-272), and the reservoir refill path gives check_first (guards/copy 'verdict.check_first.*.refill').
- Repro: uv run python -I -c with sys.path 'src': stale_changed(AdviceChanged(current_action=DecisionAction.check_first, evidence=()), Language.uk, GrowingMedium.clay_pebbles_reservoir).text
- Evidence: clay_pebbles_reservoir -> Порада змінилася: Спершу перевірити ґрунт.
soil -> Порада змінилася: Спершу перевірити ґрунт.
bark -> Порада змінилася: Спершу перевірити кору.
(bot/ui/copy.py:205 'action.check_first': 'Спершу перевірити ґрунт'; no reservoir branch in action_word)
- Scratch test: none
- Verifier (severity low): action_word special-cases only bark. For a clay_pebbles_reservoir plant, the stale-advice notice says 'check the soil first' (uk: 'ґрунт'). A refill occurrence can reach AdviceChanged with check_first, because the refill guard has check_first verdicts. The accepted-list item covers the waiting line, the room walk and care risk and technique prose, not this action label. English has the same wrong noun.
- Suggested fix: Add an action.check_first_reservoir key (en 'Check the reservoir first', uk 'Спершу перевірити резервуар'). In action_word choose it when action is check_first and medium is clay_pebbles_reservoir. Add a test.

### task_sheets_inputs-1: Refill sheet's forced button says "I already watered it" (en) and "Уже полито мною" (uk)
- Where: `src/plantnurse/bot/nudges/sheets.py`:104
- Contract: docs/contracts/care-rules.md section 8 (refill is a reservoir top-up, distinct from water); nudges.md brief step 5 response table
- What: responses() builds the forced watering button for every WATERINGS kind, including TaskKind.refill, with the label btn.already, which is watering wording only. A refill task (reservoir top-up) that the member already did, after the advice changed, shows "💧 I already watered it" (en) or "💧 Уже полито мною" (uk) instead of a refill word. The normal refill button correctly uses btn.refilled, so only the forced path is wrong. The same wrong wording is on the other-member button: resolved_block() uses btn.too ("I watered it too" / "Полито й мною") for any WATERINGS kind, so a refill that someone else did shows the watering label too. Fix: pick btn.already/btn.too per kind, as done for btn.watered/btn.refilled, with refill-specific keys.
- Repro: uv run pytest -q tests/e2e/qa7/task_sheets_inputs/test_qa7_task_sheets_inputs_1.py (two tests: en and uk, both fail). The probe calls responses() with a refill occurrence and forced=True.
- Evidence: en: AssertionError: ['💧 I already watered it', "🙋 I'll do this"]  uk: AssertionError: ['💧 Уже полито мною', '🙋 Я зроблю це']. copy.py line 134: "btn.already": "💧 I already watered it"; line 348: "btn.already": "💧 Уже полито мною"; sheets.py responses(): `rows.append((already_watered(occ, rev, lang),))` under `if kind in WATERINGS`.
- Scratch test: tests/e2e/qa7/task_sheets_inputs/test_qa7_task_sheets_inputs_1.py
- Verifier (severity low): responses() uses btn.already (watering wording) for forced refill; resolved_block uses btn.too for any WATERINGS kind incl. refill.
- Suggested fix: Add btn.already_refilled and btn.too_refilled keys (en+uk) in bot/nudges/copy.py and pick by kind in already_watered() and the btn.too row, like done_label does.

### lang_care_advisor_uk_timing-1: Seasonal tip text is stored in English and never drawn: its task sheet shows only the title
- Where: `src/plantnurse/bot/nudges/sheets.py`:210
- Contract: docs/contracts/i18n.md section 5 rule 6 (care-composed English in task payloads, seasonal_advice text, shown through Translations.show); docs/contracts/care-advisor.md section 5 rule 9 (payload text)
- What: care/spots.py look_ahead stores the seasonal advice as payload text ("text": CARE.t(EN, "seasonal.scorch|brighter|dimmer", month=...)). Nothing in src/plantnurse/bot reads that payload text: render_sheet (bot/nudges/sheets.py ~295-390) only draws the title, the Done/Not now buttons, and resolved/claim/snooze lines. The Today list shows a row '🍂 Seasonal tip · Basil', and tapping it opens a sheet with no tip sentence, in English or in Ukrainian. The Ukrainian Translations.show path the contract names for this text is not wired at all, so the Ukrainian translation of the tip can never appear. Because the sheet for seasonal_advice shows no body, the advice itself is never delivered. Note: risk_fix sheets show the same gap for payload text (only the title and buttons are drawn), but I did not prove that one.
- Repro: Scratch test tests/e2e/qa7/lang_care_advisor_uk_timing/test_qa7_lang_care_advisor_uk_timing_2.py: start_harness, create a seasonal_advice occurrence via h.services.tasks.create with payload text 'From March this spot gets brighter light.', run_day, send /today, tap the '🍂 Seasonal tip' button, read the sheet. Also grep: no reader of payload['text'] under src/plantnurse/bot except handlers.py and readings.py, and none for seasonal_advice text.
- Evidence: Sheet text after tapping the seasonal tip: "🍂 <b>Basil</b> · Seasonal tip" with buttons ['✅ Done', 'Not now', '😴 Snooze to tomorrow', '← Back', '🏠 Home', '📅 Today', '🌱 Add plant']. AssertionError: seasonal tip text not on its sheet, assert 'From March this spot gets brighter light.' in '🍂 <b>Basil</b> · Seasonal tip'. Code: sheets.py line 210 `elif kind in (TaskKind.risk_fix, TaskKind.seasonal_advice): rows.append(... done / notnow ...)` adds only buttons; render_sheet builds lines from the title, wording, stale, claim, responses, recorded reading and snooze, and never from occ.payload.
- Scratch test: tests/e2e/qa7/lang_care_advisor_uk_timing/test_qa7_lang_care_advisor_uk_timing_2.py
- Verifier (severity medium): care stores seasonal_advice/risk_fix payload text (spots.py:380, risks.py:365); i18n.md rule 6 says it is shown through Translations.show, but no bot code reads it, so the tip body is never delivered.
- Suggested fix: In render_sheet, for risk_fix and seasonal_advice (and photo_request text if wanted) read occ.payload['text'] and add esc(await translations.show(text, lang)) as a body line (English path: raw text); add a test for en and uk.

### lang_care_advisor_uk_contract-1: Seasonal tip text is stored in English and never drawn, so the tip shows only its title
- Where: `src/plantnurse/care/spots.py`:380
- Contract: docs/contracts/i18n.md section 6 (care-composed English in task payloads, incl. seasonal_advice, is shown through Translations.show); docs/contracts/care-advisor.md section 5 (look-ahead advisory)
- What: look_ahead writes the advisory sentence into the occurrence payload as English (`"text": text`, built with CARE.t(EN, ...) at spots.py:362-371). Nothing in the bot, web, render or ai packages reads that payload key: the only `"text"` payload reads are unrelated (care/spots.py itself, bot/plants/readings.py stale marker). The action sheet for a seasonal_advice task (bot/nudges/sheets.py render_sheet, lines 317-330, and the button row at sheets.py:210) adds only the plant line, the task word 'Seasonal tip' (bot/ui/copy.py:94) and Done / Not now buttons. So the advice sentence (for example 'From April this spot gets strong direct sun; consider moving it back.') is never shown to any member, in English or Ukrainian. The contract says this text is displayed through Translations.show, so the Ukrainian path is also missing. tests/care/test_languages.py:440-452 only asserts the English payload string is stored, not that any screen shows it, so the gap is not caught.
- Repro: Static check: rg -n '"text"' src/plantnurse (only writer is care/spots.py:380; no reader of a seasonal payload text). rg -n -i 'consider moving it back|brighter light|dimmer light' tests src shows only the stored copy and the one payload assertion. Reading render_sheet (bot/nudges/sheets.py:295-345) shows no payload text is appended for seasonal_advice. A harness test would be: seed a seasonal_advice occurrence (look-ahead with a LightScript spring_scorch month), render its sheet via the bot for an English and a Ukrainian member, and assert the advisory sentence is present. That assertion fails on the current code.
- Evidence: spots.py:362-371: month = month_of(EN, m.month); text = CARE.t(EN, "seasonal.scorch", month=month); payload {"text": text}. sheets.py:210-212: elif kind in (TaskKind.risk_fix, TaskKind.seasonal_advice): rows.append((act(UI.t(lang, "nav.done"), ...), act(COPY.t(lang, "btn.not_now"), ...))). rg for payload text readers across bot/web/render/ai returns no seasonal or payload-text read.
- Scratch test: none
- Verifier (severity medium): render_sheet never reads occ.payload['text'] for seasonal_advice; the sheet shows only the plant line, task word and Done/Not now. The advice sentence is never shown in any language. care-advisor.md section 5 rule 9 stores the text and i18n.md rule 6 says it is shown through Translations.show.
- Suggested fix: In bot/nudges/sheets.py render_sheet, for kind seasonal_advice (and risk_fix/photo_request if they carry text) read occ.payload.get('text'), run it through c.deps.translations.show(c.lang, [text]) via shown_texts, and append esc(text) to the lines. Add a harness test that checks the sentence appears for an English and a Ukrainian member. Check the Mini App task view for the same gap.

### photo_compare_timing-1: "Send the photo now" line stays on the sheet after the 15-minute photo wait expires, and a photo sent then is not attached to the request
- Where: `src/plantnurse/bot/nudges/sheets.py`:372
- Contract: No contract states PHOTO_WAIT behaviour; bot/nudges/constants.py PHOTO_WAIT = 15 min; photo.py expiry branch (ctx.now - wait.since > PHOTO_WAIT) runs only when a photo arrives
- What: sheets.py line 372 adds the line 'Send the photo now, as a photo, and I will add it to the plant.' whenever rt.mem.waits has an entry for the chat, with no check of wait.since against PHOTO_WAIT. The expired wait is only removed inside photo_fallback when a photo arrives, so a sheet redrawn after the window still tells the member to send a photo that will be added. When the photo does arrive after the window, photo_fallback returns False, the photo is not attached to the plant (0 attachments added to Fern), and the member gets the Add-a-plant identification reply instead. Nothing is lost, but the instruction on the sheet is wrong for the rest of the window and the photo is silently misrouted.
- Repro: Scratch test: create a photo_request for Fern due today, advance to 08:00, tap the item and 'Send photo', advance the clock 20 minutes, send a photo, then read the Fern sheet text.
- Evidence: Test output: 'ATTACHED 0 PAGE: 📷 <b>Fern</b> (stressed) · Send a photo / 📷 Send the photo now, as a photo, and I will add it to the plant.' The assertion 'Send the photo now' not in text fails. The RECEIVED list shows the photo answered by '🌱 <b>Add a plant</b> I cannot identify plants right now.' (the AI fake was unavailable in that run).
- Scratch test: tests/e2e/qa7/photo_compare_timing/test_qa7_photo_compare_timing_2.py
- Verifier (severity low): sheets.py:371-372 shows the 'Send the photo now' line whenever a wait exists, without comparing wait.since with PHOTO_WAIT; photo.py only drops expired waits when a photo arrives.
- Suggested fix: In the sheet condition also require rt.clock now - wait.since <= PHOTO_WAIT (or drop the expired wait when drawing).


## Also
Another agent fixed other findings in `bot/nudges` just before you; build on its changes. lang_care_advisor_uk_timing-1 and lang_care_advisor_uk_contract-1 are one defect; fix it in the sheet renderer. For photo_compare_contract-1 another agent clamps the model text in `ai`; you make the sheet fit the message limit whatever the text. Put your regression tests in `tests/bot/nudges/test_q7b.py`. You may add new text keys (English and Ukrainian together) to `src/plantnurse/bot/ui/copy.py`, which another agent owns: append only, with small exact edits, never reformat or reorder it; other agents may append there at the same time.

## Rules
- Every finding gets a regression test in your own tests folder that fails before your fix and passes after. The scratch tests under `tests/e2e/qa7/` are evidence only: read them, do not edit or rely on them (they are deleted after this round). If a regression can only be shown through the e2e harness, say so under Requests and name the scratch test.
- If you judge a finding wrong after reading the code and contracts, do not change code for it: say why under Deviations, citing the contract.
- English output stays as it is except where the finding is about wrong English. Ukrainian texts follow `i18n.md` §7; the apostrophe is ʼ.
- Existing tests: change an assertion only when the finding shows the asserted behaviour is the defect; list each such change under Deviations.
- Run `uv run ruff check` and `uv run ruff format` on the files you changed only (never `--fix` over the whole of `src/plantnurse/bot`: other agents edit other bot sub-packages now), `uv run mypy src/plantnurse/bot tests/bot`, and `uv run pytest -q tests/bot/nudges` plus any other bot test file your change touches. The Chief runs the whole bot suite afterwards.
- Finish with the dev report format from CLAUDE.md.

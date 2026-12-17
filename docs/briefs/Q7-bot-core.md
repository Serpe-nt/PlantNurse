# Q7-bot-core: QA round 7 fixes

Confirmed findings from the 500-agent QA round (2026-12-16). Each was reproduced or shown in the code by a verifier. Fix each at its root, in the narrowest place that is correct.

## You own
- `src/plantnurse/bot/chat/**`
- `src/plantnurse/bot/flows/**`
- `src/plantnurse/bot/middlewares/**`
- `src/plantnurse/bot/screens/**`
- `src/plantnurse/bot/ui/**`
- `tests/bot/chat/**`
- `tests/bot/flows/**`
- `tests/bot/middlewares/**`
- `tests/bot/screens/**`
- `tests/bot/framework/**`
- `tests/bot/snapshots/**`

## Read
`CLAUDE.md`, the contracts each finding names, `docs/contracts/i18n.md` for any text change.

## Findings
### chat_ai_off_timing-1: Pick button for a plant archived after the question was asked starts a chat turn about that archived plant
- Where: `src/plantnurse/bot/chat/handlers.py`:118
- Contract: bot-framework.md section 3 (card_actions: an archived plant's card shows no Ask); ai-routes.md section on routing (roster is the household's non-archived plants; a mapped reply naming an archived plant is treated as no reply)
- What: on_pick and on_general (via pending candidates) call answer_about with the tapped plant_id without checking archived_at. pick_plants filters archived plants only when the pick list is built. If a plant is archived between the list and the tap, answer_about() -> serve_turn() -> ai/chat.py turn() runs a chat turn about the archived plant. on_ask, by contrast, checks plant.archived_at and redraws 'gone'. The inconsistency lets a member keep talking to an archived plant through a stale pick list. With the AI up this yields a real model answer about the archived plant and an AI call for it; with the AI down it yields the outage line.
- Repro: Run tests/e2e/qa7/chat_ai_off_timing/test_qa7_chat_ai_off_timing_2.py: alex sends 'Monstera and Fern: how often should I water them?' (lexical pick list), the admin archives Fern through h.services.inventory.archive, alex taps 'Fern' on the stale list.
- Evidence: Test output: 'AssertionError: chat turn ran about an archived plant'. Received message after the tap: "I can't reach my plant knowledge right now. Logging care and readings still works." (line.outage, produced only by TurnUnavailable from ai/chat.py _run, which runs after _validate accepts the archived plant). Code: handlers.py on_pick calls answer_about(plant_id=callback_data.plant_id) with no archived check; on_ask (same file) does check 'plant is None or plant.archived_at is not None'.
- Scratch test: tests/e2e/qa7/chat_ai_off_timing/test_qa7_chat_ai_off_timing_2.py
- Verifier (severity medium): on_pick (and on_general via pending candidates) call answer_about without an archived_at check, unlike on_ask. A stale pick for an archived plant starts a chat turn; the scratch test fails and the member gets the outage line.
- Suggested fix: In bot/chat/handlers.py on_pick, load the plant before answer_about; if missing or archived, clear pending, refresh with line 'gone' and return, as on_ask does. Do the same for the candidates path in on_general.

### lang_chat_uk_inputs-1: Confirm of a chat care suggestion with a note over 2000 chars logs the care, then reports nothing changed
- Where: `src/plantnurse/bot/chat/suggestions.py`
- Contract: ai-routes.md Chat rule 17 (Confirm writes care_entry through Care.log_care, then a non-empty note through Notes.add); ai-routes.md section 9/10 summarise clamps (no clamp on suggestion note); domain.md section 6 note limit 2,000
- What: apply_suggestion() in bot/chat/suggestions.py writes the care entry with deps.care.log_care(...) first, then deps.notes.add(actor, plant_id, p.note, source='chat') in the care_entry branch. Notes.add raises ValidationFailed('too_long') above 2000 characters (services/care_tasks/notes.py:35). The summarise path (ai/schemas/chat.py clamp()) clamps only the summary, the suggestion count and validity, so a CareEntryPayload.note of any length reaches the card. The handler (bot/chat/handlers.py:253-254) catches ValidationFailed and shows 'That change did not fit, so nothing was changed.' The care event is already written and no note is stored, so the member is told the opposite of what happened. Because the care write is idempotent on operation_id and the note check fails again on each retry, the card stays in the 'nothing was changed' state. The retry path was inferred from the code, not run.
- Repro: tests/e2e/qa7/lang_chat_uk_inputs/test_qa7_lang_chat_uk_inputs_1.py: the summarise fake returns a care_entry suggestion (water, happened_on 2026-12-15) whose note is 'QA7NOTE ' + 'x'*2500. After the idle gap, tap Confirm. Run: uv run pytest -q -x -s tests/e2e/qa7/lang_chat_uk_inputs/test_qa7_lang_chat_uk_inputs_1.py
- Evidence: TEXT Update: you watered on Tue 15 Dec?\nThat change did not fit, so nothing was changed.\nCARE_ROWS 1\nNOTE_ROWS 0  (AssertionError: 'nothing was changed' shown while len(CareEventRow)==1)
- Scratch test: tests/e2e/qa7/lang_chat_uk_inputs/test_qa7_lang_chat_uk_inputs_1.py
- Verifier (severity medium): apply_suggestion logs the care entry first, then notes.add raises ValidationFailed too_long for a note over 2000 chars; the handler maps it to 'nothing was changed' although the care event is written. The suggestion note is not clamped in the chat schema.
- Suggested fix: Clamp or truncate the suggestion note to limits.NOTE where the suggestion is saved (ai/schemas/chat.py clamp) and in apply_suggestion, so the note write cannot fail after the care write. Alternatively validate the note length before log_care.

### html_escape_state-1: Live chat draft sends raw model stream as HTML, unsanitised and unescaped
- Where: `src/plantnurse/bot/chat/turn.py`:99
- Contract: docs/contracts/bot-framework.md section 9.1 (every model-written string goes through esc before entering HTML); section 9.2 rule 6 (HTML parse mode)
- What: _Drafts.show receives head + shown, where shown is the raw TextDelta stream from ai/gateway.py:709 (event.delta.text, no sanitise). That text is passed to close_html and sent with sendMessageDraft parse_mode=HTML. The final answer is correctly passed through ai/html.sanitise (ai/chat.py:248), but the draft path is not. A model-written <br> becomes '<br></br>' after close_html, which Telegram rejects as an unsupported tag; the TelegramAPIError is caught and drafts are switched off for the rest of the turn. Impact is limited: the final answer is still delivered correctly and the typing indicator carries on, so the visible effect is the live draft stopping early. Still a violation of the esc-everything rule.
- Repro: uv run pytest -q -s tests/e2e/qa7/html_escape_state/test_qa7_html_escape_state_3.py
- Evidence: close_html('Water when dry.<br>Keep it <3 and check a & b, then <i>note') returned '...<i>note</i></br>' (contains '<br>' and '</br>'); sanitise() on the same input yields a valid form. AssertionError: '<br>' is contained here. drafts default on: config.py:62 tg_message_drafts = True.
- Scratch test: tests/e2e/qa7/html_escape_state/test_qa7_html_escape_state_3.py
- Verifier (severity low): serve_turn feeds the raw TextDelta stream to close_html and sends it with parse_mode=HTML. The final answer is sanitised in ai/chat.py but the draft is not. A model-written unsupported tag such as <br> makes Telegram reject the draft. The error is caught and drafts stop for that turn, so the only effect is a lost live preview. The final answer is unaffected.
- Suggested fix: Run the accumulated draft text through ai/html.sanitise before close_html in _Drafts.show or serve_turn. Sanitise the whole accumulated string each time, not each delta.

### rooms_windows_timing-1: A stale room-wizard button tap silently fills the next room's window answer and skips the window question
- Where: `src/plantnurse/bot/flows/rooms.py`:301
- Contract: light-weather.md §2.11 (window fit rules are checked only on the saved room); bot-framework stale-button rules (section 5 rules 2 and 8 as cited in middlewares/stale.py); StaleSetupGuard in flows/setup_common.py only guards typed-text states, not RoomPick callbacks
- What: RoomPick callbacks (on_pick) do not check that the room_setup screen is still live. After a room is saved, state.clear() empties the draft, but a window, facing, obstruction, slab or railing button tapped later (an old or repeated tap of a finished wizard) is applied by apply_answer to an empty draft and saved with state.update_data. The draft is then not empty when the member starts the next Add room: the answered question is skipped and the room is saved with a window size the member never chose for it, while the screen only shows the normal next question. The window size feeds the light and sun model, so the saved geometry is wrong without any notice. The throttle does not prevent this because the taps are seconds or minutes apart. Fix direction: ignore RoomPick (or clear a stale draft) unless the current screen is room_setup and the draft belongs to that wizard, for example by checking nav.current() as StaleSetupGuard does.
- Repro: Run tests/e2e/qa7/rooms_windows_timing/test_qa7_rooms_windows_timing_1.py: finish one indoor wizard (name, N, Small, Open sky), tap the saved 'Small' button data again on the current screen, then start Add room again, pick the name, Indoor room and N. The buttons offered are only the obstruction ones.
- Evidence: AssertionError: ('window question skipped', '... Living room · indoor · facing N / What is outside the window? ...', ['Open sky', 'Partly blocked', 'Heavily blocked', '✖ Cancel', ...]) assert 'Small' in [...]
- Scratch test: tests/e2e/qa7/rooms_windows_timing/test_qa7_rooms_windows_timing_1.py
- Verifier (severity low): I ran the scratch test and it fails as described. on_pick applies a RoomPick answer to an empty draft and stores it with state.update_data, with no check that the room_setup screen is live. The next Add room then skips the window question and saves a window size the member never chose. Reaching it needs a stale or redelivered wizard button, so it is rare, but the saved geometry is silently wrong.
- Suggested fix: In on_pick, ignore the tap and refresh with the stale-button notice unless the draft is non-empty or the flow state shows the wizard is active, for example by checking nav.current() is the room_setup screen. Alternatively, have the wizard-start handler clear any leftover draft before the first question.

### settings_inputs-1: Settings screen shows "Quiet hours 07:00 to 07:00" when quiet hours are off (start equals end)
- Where: `src/plantnurse/bot/flows/settings.py`:208
- Contract: docs/contracts/nudges.md section 2 ("start == end means no quiet hours"); docs/contracts/services.md HouseholdSettings / update_settings rule 2 (start == end accepted)
- What: The contract accepts quiet_hours_start == quiet_hours_end and defines it as no quiet hours. The Settings screen (SettingsScreen.render passes hhmm(s.quiet_hours_start) and hhmm(s.quiet_hours_end) into set.quiet_line, copy.py line 100 "🌙 Quiet hours {start} to {end} · routine cut-off {cutoff}") has no branch for equal bounds, so an admin who has turned quiet hours off sees text saying quiet hours run 07:00 to 07:00. The text reads as if quiet hours are on. The Times screen shows the same pair as separate rows with the same ambiguity. Text fix only; behaviour is correct (in_quiet_hours returns False). User-visible, no data loss.
- Repro: Run test_qa7_settings_inputs_2.py: update_settings(quiet_hours_start=07:00, quiet_hours_end=07:00), then alex sends /home and taps Settings. The Settings message text is '⚙️ Settings ... 🌙 Quiet hours 07:00 to 07:00 · routine cut-off 20:00'. The assertion that the text does not contain 'Quiet hours 07:00 to 07:00' fails.
- Evidence: AssertionError: {'message_id': 2, 'from_bot': True, 'text': '⚙️ <b>Settings</b>\n📍 City: Berlin, Germany\n🕗 Care round 08:00 · evening reminder 19:00\n🌙 Quiet hours 07:00 to 07:00 · routine cut-off 20:00\nLanguage: English', ...}
- Scratch test: tests/e2e/qa7/settings_inputs/test_qa7_settings_inputs_2.py
- Verifier (severity low): nudges.md and services.md define start equal to end as no quiet hours. The Settings line always prints 'Quiet hours 07:00 to 07:00', which reads as if quiet hours are on. The behaviour is correct and only the text is misleading.
- Suggested fix: In SettingsScreen.render, when quiet_hours_start equals quiet_hours_end, use a separate copy key such as 'Quiet hours off · routine cut-off {cutoff}' in both languages. Make the Times screen row say 'off' as well.

### logging_contract-1: Stranger's failed callback logs the callback prefix, contrary to the stranger logging rule
- Where: `src/plantnurse/bot/middlewares/errors.py`:60
- Contract: docs/contracts/bot-framework.md section 6 (rule 6: logs for a stranger carry the update type and update ID only) and section 7.10 (error boundary: user ID not for strangers; callbacks the prefix only, for members)
- What: ErrorBoundary._handle filters the update fields for a non-member down to update_id and update_type, but then adds callback_prefix from event.callback_query.data unconditionally, after that filter and regardless of membership. A stranger whose callback fails therefore gets the callback prefix in the log record. The prefix is a fixed grammar string in normal use, so this is a contract deviation with little practical exposure, not a text leak.
- Repro: uv run pytest -q -x tests/e2e/qa7/logging_contract/test_qa7_logging_contract_2.py. The probe builds an Update with a CallbackQuery from user id 4242 (data 'ZQPREFIX7:12') and runs ErrorBoundary with actor=STRANGER and a handler that raises. It asserts that the 'update failed' record has no callback_prefix attribute.
- Evidence: Test fails: the 'update failed' LogRecord carries callback_prefix (the assertion 'callback_prefix' not in recs[0].__dict__ fails). Code: extra = {**fields, 'error_type': ...} with fields filtered to update_id/update_type for strangers, then 'if event.callback_query is not None and event.callback_query.data: extra["callback_prefix"] = ...' with no membership check.
- Scratch test: tests/e2e/qa7/logging_contract/test_qa7_logging_contract_2.py
- Verifier (severity low): errors.py adds callback_prefix after the stranger filter without a membership check. bot-framework.md line 513 says a stranger's logs carry the update type and update ID only. The 7.10 text allows the prefix for callbacks generally, so the contract is ambiguous. The prefix is a fixed grammar string, so no private data leaks.
- Suggested fix: Set callback_prefix only when member is true, or only when the prefix is a registered one.

### callback_data_contract-1: Signed, underscored or spaced huge id bypasses the forged-ID check and shows 'Something went wrong'
- Where: `src/plantnurse/bot/middlewares/stale.py`:25
- Contract: bot-framework.md section 5 rule 8 (stale or unknown data redraws with STALE_BUTTON_LINE) and section 6.1 layer 6b (a numeric part above MAX_ID redraws with the stale-button line and logs no error)
- What: forged() only flags a part when part.lstrip('-') is ASCII digits. A part written as '+9007199254740993', '9_007_199_254_740_993' or with a leading space is not flagged, yet aiogram's int() parses it to the same huge value. The handler then gets an out-of-range int for a revision field (WateredCb.rev, an untyped int), the error boundary runs, and the member sees ERROR_LINE ('Something went wrong...') instead of the stale-button line. The unsigned spelling of the same id is correctly stale. Only forged data reaches this, so it is low severity. Note: the ERROR_LINE cause (likely a database overflow on the huge int) is inferred, not confirmed from the log.
- Repro: Harness: alex sends /today, then taps tap_data(screen, 'pwt:+1:+99999999999999999999:0') and 'pwt:1:9007199254740993:0'. The first shows ERROR_LINE; the second shows STALE_BUTTON_LINE.
- Evidence: probe6 result: "'pwt:+1:+99999999999999999999:0' error=True stale=False" (the test fails on this only). Probe5: 'pwt:1:9007199254740993:0' and 'plc:+9007199254740993:now' show stale. Code: forged() = `part.lstrip("-").isascii() and part.lstrip("-").isdigit() and abs(int(part)) > MAX_ID`, so '+9007...' is never flagged.
- Scratch test: tests/e2e/qa7/callback_data_contract/test_qa7_callback_data_contract_6.py
- Verifier (severity low): forged() tests only an ASCII-digit part after lstrip('-'). A part like '+99999999999999999999' passes the check, but aiogram's int() parses it. The handler then fails and the member sees ERROR_LINE instead of the stale-button line. Layer 6b requires stale handling for any numeric part above MAX_ID. Only forged data reaches this.
- Suggested fix: In forged(), strip the part and try int(part) inside try/except ValueError (this also accepts '+', '_' and spaces), after an ASCII check, then compare abs(value) > MAX_ID.

### decisions_ukrainian-1: Ukrainian status suggestion on the plant card: "стан — здорова" disagrees in gender with "стан"
- Where: `src/plantnurse/bot/screens/copy.py`:197
- Contract: i18n.md section 5/9 (Ukrainian wording: wrong gender agreement is reportable); engine.md DecisionStore decision.status_suggestion shown on the plant card
- What: The plant card's status suggestion line is built from card.suggestion_status ("{mark} Пропозиція: стан — {word} (підтверджує людина)") with word = status_word(uk, healthy) = "здорова" (src/plantnurse/bot/ui/copy.py line 197). "стан" is a masculine noun, so the predicate after the dash should be "здоровий"; "здорова" is feminine and reads as a broken agreement. stressed ("у стресі") and critical ("у критичному стані") are not affected. Only reached when a decision suggests status healthy.
- Repro: uv run pytest -q -x tests/e2e/qa7/decisions_ukrainian/test_qa7_decisions_ukrainian_1.py
- Evidence: AssertionError: * Пропозиція: стан — здорова (підтверджує людина); assert 'стан — здоровий' in '* Пропозиція: стан — здорова (підтверджує людина)'
- Scratch test: tests/e2e/qa7/decisions_ukrainian/test_qa7_decisions_ukrainian_1.py
- Verifier (severity low): 'стан — здорова' is feminine after masculine 'стан'; status.healthy uk is shared with plant-noun contexts.
- Suggested fix: In the suggestion_status uk string use a neuter/masculine word for healthy: add a separate key (e.g. status.healthy_state = 'здоровий') used only by card.suggestion_status, or reword to 'Пропозиція: позначити як {word}'.

### home_nav_state-1: Back redraws an admin-only screen for a member demoted from admin
- Where: `src/plantnurse/bot/ui/nav.py`
- Contract: docs/contracts/bot-framework.md section 8 rule 9 (Access: an admin_only screen opened as a helper opens home with PERMISSION_LINE) and rule 8 (Back pops one entry)
- What: Navigator._resolve enforces admin_only, but the Back path (back() -> _present(stack[-1], ...)) and the refresh path (refresh() -> _present) never check it. A screen pushed while the member was admin stays on the back stack after they are demoted. Back then renders it to the helper: the Settings screen (City, care round and quiet-hour times, Language) is drawn with no permission line. ensure_admin (people service, _demote_other_admins) demotes the previous admin whenever ADMIN_USER_ID changes at startup, so this happens across a restart. The same unguarded _present path also re-renders a live admin-only screen on refresh.
- Repro: Scratch test tests/e2e/qa7/home_nav_state/test_qa7_home_nav_state_1.py: alex (admin) taps /home then Settings, taps Today, then anna is made admin via h.services.users.ensure_admin(anna's telegram id). Alex is asserted to be non-admin, then taps Back. The test fails because the screen shown is the Settings screen.
- Evidence: AssertionError: demoted helper sees admin Settings: '⚙️ <b>Settings</b>\n📍 City: Berlin, Germany\n🕗 Care round 08:00 · evening reminder 19:00\n🌙 Quiet hours 22:00 to 07:00 · routine cut-off 20:00\nLanguage: English' buttons=['🌐 Language', '← Back', '🏠 Home', '📅 Today', '🌱 Add plant']  (1 failed, 14.17s). Code: nav.py _present() renders ref without any admin_only check; only _resolve() (line ~257) has it.
- Scratch test: tests/e2e/qa7/home_nav_state/test_qa7_home_nav_state_1.py
- Verifier (severity low): back() and refresh() call _present without the admin_only check that only _resolve() does. A demoted admin's Back redraws Settings (bot-framework.md 8 rule 9). Needs an admin change; Settings buttons are refused on tap, so it is a read exposure of city, times and language only.
- Suggested fix: In _present, after _screen_of(ref), if screen.admin_only and not actor.is_admin, redirect via self._resolve(HOME, None, line(lang,'permission'), lang) and clear the stack. Alternatively route back() and refresh() through _resolve for each ref.

### render_queue_timing-1: A send that times out as uncertain but lands later is never recorded, so the navigator keeps pointing at the older screen
- Where: `src/plantnurse/bot/ui/out.py`
- Contract: docs/contracts/bot-framework.md section 9.2 rule 7 (every own sent message is recorded; latest message id) and rule 4 (uncertain send)
- What: _timed() gives up after DEFAULTS.delivery_timeout and returns SendState.uncertain, but request.add_done_callback(_swallow) discards the request's eventual result. If Telegram posts the message after the timeout, _note_sent / _persist never run, so latest_message_id does not move and the keyboard record is not written. Navigator._deliver returns without saving or retiring the old screen when the send is not 'sent' (nav.py, the 'screen not sent' branch), so the next navigation edits the older message in place while the orphan screen, with live buttons and old content, stays below it. Member-removal stubs (keyboard_messages) also miss the orphan.
- Repro: Bot whose SendMessage waits on an Event; TelegramOut with a clock whose sleep() returns at once. out.send() returns uncertain; set the Event; then latest_message_id(chat) stays None instead of 501.
- Evidence: FAILED test_qa7_render_queue_timing_1.py::test_uncertain_send_that_lands_later_is_recorded: `assert None == 501` (latest_message_id after the late-landing send)
- Scratch test: tests/e2e/qa7/render_queue_timing/test_qa7_render_queue_timing_1.py
- Verifier (severity low): On a send timeout, _timed adds _swallow as the done callback, so a send that lands later is never noted. latest_message_id and the keyboards record stay stale. The navigator then edits the older screen in place and the orphan keeps live buttons. The contract says uncertain is not failed, but the late arrival can still be recorded. It is rare: it needs a Telegram reply later than 10 s.
- Suggested fix: Replace _swallow with a callback that, if the request completes with a Message, calls self._note_sent(c, message, keyboard=..., photo=...) and marks the chat dirty and persists. Keep swallowing exceptions.

### render_queue_contract-1: Edit queued after a delete is merged ahead of the delete and reported as edited; the shown record keeps a view for a deleted message
- Where: `src/plantnurse/bot/ui/out.py`:536
- Contract: docs/contracts/bot-framework.md 9.2 rule 1 (one FIFO queue per chat; operations run in the order queued) and rule 2 (coalescing only replaces pending content of the same message); rule 5 (not_found for a message to edit that is gone)
- What: TelegramOut.edit() searches the whole chat queue for a pending edit of the same message and merges into it, even when a delete of that message sits behind it. The later edit is therefore sent before the delete and its future resolves edited instead of not_found. delete() already popped shown[message_id] at queue time, but the merged edit then records a new shown view that _succeed for delete never clears. After the message is deleted, shown(chat, mid) still returns the view. pages.py (line 134) then returns not_modified without sending for a redraw of that view, and navigator _present treats edited/not_modified as a live screen and skips sending a new one. Callers of delete(): nav.py:425 and chat/handlers.py:162,177. Niche: it needs an in-window edit, a delete, and a later edit on the same message in one window.
- Repro: Scratch test tests/e2e/qa7/render_queue_contract/test_qa7_render_queue_contract_1.py: send message 10; edit 'a' goes out; edit 'b' queues and waits for the window; delete(10) queues; edit 'c' queues after the delete. Run: uv run pytest -q tests/e2e/qa7/render_queue_contract/test_qa7_render_queue_contract_1.py
- Evidence: order = ['SendMessage:start', 'EditMessageText:a', 'EditMessageText:c', 'DeleteMessage:']; f3.result() = <EditOutcome.edited> (expected not_found); after gather, out.shown(42, 10) = View(text='c') for a message that was deleted (expected None). 2 failed, 1 passed in 3.44s.
- Scratch test: tests/e2e/qa7/render_queue_contract/test_qa7_render_queue_contract_1.py
- Verifier (severity low): edit() merges into any pending edit of the same message, even when a delete of that message sits after it in the queue. That breaks FIFO (9.2 rule 1). The edit resolves edited instead of not_found, and shown() keeps a view for a deleted message. The navigator rarely edits a message it just retired, because it edits only the latest message, so this is niche.
- Suggested fix: In edit(), scan the queue from the end and stop at the first pending delete of that message_id, so the merge happens only if no delete follows the pending edit. Have delete() also clear shown[message_id] when it runs.


## Also
Other bot agents may append new text keys to `src/plantnurse/bot/ui/copy.py` while you work: edit it with small exact replacements and never reformat or reorder it.

## Rules
- Every finding gets a regression test in your own tests folder that fails before your fix and passes after. The scratch tests under `tests/e2e/qa7/` are evidence only: read them, do not edit or rely on them (they are deleted after this round). If a regression can only be shown through the e2e harness, say so under Requests and name the scratch test.
- If you judge a finding wrong after reading the code and contracts, do not change code for it: say why under Deviations, citing the contract.
- English output stays as it is except where the finding is about wrong English. Ukrainian texts follow `i18n.md` §7; the apostrophe is ʼ.
- Existing tests: change an assertion only when the finding shows the asserted behaviour is the defect; list each such change under Deviations.
- Run `uv run ruff check` and `uv run ruff format` on the files you changed only (never `--fix` over the whole of `src/plantnurse/bot`: other agents edit other bot sub-packages now), `uv run mypy src/plantnurse/bot tests/bot`, and `uv run pytest -q tests/bot/chat tests/bot/flows tests/bot/middlewares tests/bot/screens tests/bot/framework tests/bot/snapshots` plus any other bot test file your change touches. The Chief runs the whole bot suite afterwards.
- Finish with the dev report format from CLAUDE.md.

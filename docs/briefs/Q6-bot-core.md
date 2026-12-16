# Q6-bot-core: QA round 6 fixes

Confirmed findings from the 100-agent QA round (2026-12-16). Each was reproduced by a verifier. Fix each at its root, in the narrowest place that is correct.

## You own
- `src/plantnurse/bot/ui/**`
- `src/plantnurse/bot/screens/**`
- `src/plantnurse/bot/flows/**`
- `src/plantnurse/bot/middlewares/**`
- `src/plantnurse/bot/runner.py`
- `src/plantnurse/bot/container.py`
- `tests/bot/framework/**`
- `tests/bot/screens/**`
- `tests/bot/snapshots/**`
- `tests/bot/flows/**`

## Read
`CLAUDE.md`, the contracts each finding names, `docs/contracts/i18n.md` for any text change.

## Findings
### callback-data-1: Callback data with non-ASCII digits crashes the stale-data check and shows the error line
- Where: `src/plantnurse/bot/middlewares/stale.py`:23
- Contract: bot-framework.md section 8 rule 6b (stale callback data redraws with the stale-button line and logs no error); section 5 rule 8 (stale data must not reach handlers as errors)
- What: forged() calls int(part) on any part where str.isdigit() is true. str.isdigit() accepts Unicode digits such as superscripts (U+00B2, U+00B9) that int() rejects, so int() raises ValueError. The exception escapes the StaleData layer (6b) and is caught by the outer error boundary (layer 1), which logs 'update failed' and redraws the ERROR_LINE ('Something went wrong. Nothing was recorded twice; please try again.') instead of the stale-button line. Only a client that sends crafted callback data can trigger it; normal buttons never carry such parts. The same parse also runs for the cgo prefix before the on_open handler. Fix would be part.lstrip('-').isascii() and part.lstrip('-').isdigit() (or try/except ValueError) in forged().
- Repro: uv run pytest -q -x tests/e2e/qa6/callback-data  (test sends callback data 'cgo:cc:²' on the live screen; first case fails, error line shown, 'update failed' logged). Direct probe: forged('pab:²') raises ValueError: invalid literal for int() with base 10: '²'; forged('pab:-¹') raises the same.
- Evidence: uv run python -c forged('pab:²') -> RAISES ValueError invalid literal for int() with base 10: '²'; forged('pab:٣') -> False. Harness: AssertionError: 'Something went wrong. Nothing was recorded twice; please try again.' not the stale line; log: ERROR plantnurse.bot.middlewares.errors:errors.py:66 update failed
- Scratch test: tests/e2e/qa6/callback-data/test_qa6_callback_data_1.py
- Verifier (severity low): str.isdigit() is true for '²' but int() raises ValueError, so forged() crashes. The error boundary shows the generic error line instead of the stale-button line. Only crafted data triggers it.
- Suggested fix: In forged(), also require part.isascii() before int(), or wrap the int() call in try/except ValueError and treat the part as non-numeric.

### lang-commands-menu-1: Failed switch back to English leaves the Ukrainian commands and button in the chat, and startup never retries it
- Where: `src/plantnurse/bot/runner.py`:206
- Contract: docs/contracts/i18n.md section 6, rule 2 (after a change the chat's commands and menu button follow the member's language; English shows the bot-wide ones)
- What: apply_member_menu wraps DeleteMyCommands and SetChatMenuButton in one try. If DeleteMyCommands fails on the switch to English, the exception is only logged, so the chat keeps the Ukrainian command list and the Ukrainian 'Відкрити застосунок' Web App button while the member's saved language is English. SetChatMenuButton(default) is never sent. startup_hook (line 234) only re-applies members whose language is not English, so nothing repairs the chat on restart. The stale Ukrainian menu stays until the member next changes language. The English path also reports no failure to the member.
- Repro: tests/e2e/qa6/lang-commands-menu/test_qa6_lang_commands_menu_1.py: anna switches to Українська, then DeleteMyCommands is scripted to fail (h.session.script_error with times=5; note the fake matches chat_id on method.chat_id, which DeleteMyCommands lacks, so chat_id must not be passed). anna then taps Мова -> English. Saved language is en, exactly one DeleteMyCommands attempt, no default SetChatMenuButton sent. Calling startup_hook(h.container)() afterwards makes no call for her chat.
- Evidence: uv run pytest -q -x -s tests/e2e/qa6/lang-commands-menu -> STARTUP CALLS FOR CHAT: [] ; 1 passed. The test asserts the stuck state, so it passes on current code; the defect is that no recovery path exists. Code: runner.py:221 DeleteMyCommands inside the single try, :229 SetChatMenuButton after it; startup_hook loop at :266-268 filters member.language is not Language.en.
- Scratch test: tests/e2e/qa6/lang-commands-menu/test_qa6_lang_commands_menu_1.py
- Verifier (severity low): apply_member_menu puts DeleteMyCommands and SetChatMenuButton in one try; a failure on the English switch skips the button reset and is only logged. startup_hook re-applies only members whose language is not English, so a stale Ukrainian menu is never repaired. Needs a Telegram API failure to occur, so rare.
- Suggested fix: Put the command call and the menu-button call in separate try blocks, and make startup_hook call apply_member_menu for every member (English too), so a failed switch is repaired on restart.

### lang-plant-card-uk-1: Plant card 'Next' line always shows the water-drop mark, even for check-first, skip and alert advice
- Where: `src/plantnurse/bot/screens/plant_card.py`:296
- What: In PlantCardScreen._advice the next-action head is built with mark=TASK_MARK[TaskKind.water] unconditionally, so the card shows a water drop in front of 'Next: Check the soil first' (uk 'Спершу перевірити ґрунт'), 'Next: No watering needed' ('Поливати не треба') and 'Needs a look' ('Потрібен огляд'). DecisionAction has four values (water, check_first, skip, alert, domain/enums.py:113). The mark is misleading on the non-water actions in both English and Ukrainian. The render-side card (render/card.py next_text) has no icon, so the two surfaces differ.
- Repro: Read plant_card.py lines 294-301: the mark argument is the constant TASK_MARK[TaskKind.water] and does not depend on advice.action. A harness test would need a plant whose guarded_advice returns action=skip or check_first and then a search of the card text for the drop before 'Next'. Not run: this is found by code reading only.
- Evidence: plant_card.py:296-298: mark=TASK_MARK[TaskKind.water], action=action_word(lang, advice.action); enums.py:113: DecisionAction = StrEnum("DecisionAction", "water check_first skip alert"); ui/copy.py:201-204 maps action.skip to 'Поливати не треба' and action.alert to 'Потрібен огляд'.
- Scratch test: none
- Verifier (severity low): plant_card.py _advice passes mark=TASK_MARK[TaskKind.water] regardless of advice.action, so skip, check_first and alert advice show a water drop ('Next: No watering needed' with a drop). Visible in both languages. Cosmetic.
- Suggested fix: Choose the mark from advice.action: water drop for water, the check-soil mark for check_first, no mark or a neutral one for skip, a warning mark for alert.

### lang-home-today-uk-1: Ukrainian overdue line on Today puts a nominative date after "з" ("прострочено з сб, 28 лист.")
- Where: `src/plantnurse/bot/screens/today.py`:141
- Contract: docs/contracts/i18n.md §2.4 (day/day_short are nominative; the genitive is used after a day number and in month_of; "з грудня" is the stated case); §5 (Ukrainian wording must be grammatical)
- What: Today appends the overdue marker with fmt_date(lang, o.latest_on) in the default day style, which gives the nominative "сб, 28 лист.". The Ukrainian catalog entry today.overdue is " · прострочено з {date}" (src/plantnurse/bot/screens/copy.py line 131). The preposition "з" governs the genitive, so the date is in the wrong case and the phrase is ungrammatical. The contract's own rule for this case is the genitive day form (day_long "1 грудня"), which the catalog does not use. Affects every overdue task shown to a Ukrainian member.
- Repro: tests/e2e/qa6/lang-home-today-uk/test_qa6_lang_home_today_uk_2.py: set Anna to uk, create a check occurrence for the first plant with due_on=latest_on=2026-11-28, send /today to Anna. The overdue row reads "прострочено з сб, 28 лист.". The assertion fails on the current code, with the line printed.
- Evidence: Today text (uk, Anna): "👆 Перевірити ґрунт · <b>Basil</b> · прострочено з сб, 28 лист."  Test output: AssertionError: ['👆 Перевірити ґрунт · <b>Basil</b> · прострочено з сб, 28 лист.']. Code: today.py `line += COPY.t(lang, "today.overdue", date=fmt_date(lang, o.latest_on))`; copy.py line 131 `"today.overdue": " · прострочено з {date}"`.
- Scratch test: tests/e2e/qa6/lang-home-today-uk/test_qa6_lang_home_today_uk_2.py
- Verifier (severity low): today.py passes the default day style (nominative with weekday) after the preposition "з". i18n.md §2.4 says the genitive is used for "з грудня".
- Suggested fix: For uk, format the overdue date with the day_long style ("з 28 листопада"). Or use a style that needs no weekday. English can stay as is.

### lang-readings-uk-1: Bark (orchid) check task is labelled 'Check the soil' / 'Перевірити ґрунт' in Ukrainian
- Where: `src/plantnurse/bot/ui/copy.py`:133
- Contract: docs/contracts/care-rules.md section 12 (Growing media: bark uses `check` with `bark_weight`); docs/contracts/i18n.md section 3 (catalogs must say what the plant is; medium-correct wording)
- What: A bark plant's check occurrence has TaskKind.check, because Planner._check_kind returns TaskKind.reservoir_check only for clay pebbles and TaskKind.check otherwise. The task label for TaskKind.check is hard-coded to the soil noun: _UK_TASK 'check' = 'Перевірити ґрунт' (EN 'Check the soil'). A Ukrainian member with a bark plant therefore sees 'Перевірити ґрунт' on the Today task, and the nudge phrase (bot/nudges/copy.py 'phrase.check' = 'спершу перевірити ґрунт: {short}', with short = 'вага горщика й коріння') says the soil while the question asks about pot weight and roots. The medium noun 'Кора' (feminine) exists in engine/guards/copy.py but is not used for the task label. The same wrong noun appears in render/copy.py 'action.check_first' and care/copy.py 'plan.water_held' for every medium.
- Repro: uv run pytest -q -x tests/e2e/qa6/lang-readings-uk/test_qa6_lang_readings_uk_1.py (scratch test: Planner._check_kind(bark plant) is TaskKind.check; task_word(Language.uk, that kind) is 'Перевірити ґрунт'; the assert that it must not say ґрунт fails).
- Evidence: AssertionError: assert 'ґрунт' not in 'Перевірити ґрунт' (test line 13). Source: planner.py _check_kind returns TaskKind.check for non-reservoir media; bot/ui/copy.py line 133 '"check": ("Перевірити ґрунт", "перевірку ґрунту", "перевірити ґрунт")'; bot/nudges/copy.py line 273 'phrase.check' uses 'спершу перевірити ґрунт'.
- Scratch test: tests/e2e/qa6/lang-readings-uk/test_qa6_lang_readings_uk_1.py
- Verifier (severity low): The `check` task kind has one fixed soil label, but bark plants also use `check` (care-rules §12, bark_weight, pot weight and roots). So an orchid task says 'check the soil'. The glossary entry 'check the soil' is right for soil, not for bark. English has the same flaw.
- Suggested fix: Make task_word and the nudge phrase.check medium-aware (bark: 'Перевірити вагу горщика й коріння'), or use a medium-neutral wording such as 'Перевірити' plus the plant name. Do the same in the render and care 'check first' texts.

### render-queue-1: A rejected stored Telegram file ID is never forgotten or re-uploaded, so the screen silently stops updating
- Where: `src/plantnurse/bot/ui/out.py`
- Contract: docs/contracts/bot-framework.md section 9.2 rule 10 (Stored images: when Telegram rejects a stored file ID, the sender calls Render.forget_file_id / ArtLibrary.set_file_id(asset_id, None) and sends again with data); also docs/contracts/render.md section 5 (forget_file_id is called by the bot when Telegram rejects the ID, then the file is uploaded again)
- What: render_photo() in src/plantnurse/bot/insights/images.py and art_ref() return PhotoRef(file_id=...) with no data and no remember when a stored file ID exists. TelegramOut.send() and edit() (out.py) only send that ID; on TelegramBadRequest they map the error to SendResult(failed, bad_request) or EditOutcome.failed and stop. Nothing in out.py or the bot calls forget_file_id, and no retry with the file bytes happens. Render.plant_card / sun_chart / room_map keep returning the same telegram_file_id, so every later render of that image fails the same way. In nav.py _deliver the failed send only logs 'screen not sent' and returns, so the user gets no new screen and no error line. The rejected ID is only cleared by a render key change.
- Repro: Scratch test tests/e2e/qa6/render-queue/test_qa6_render_queue_2.py: a bot stub raises TelegramBadRequest('wrong file identifier/HTTP URL specified') for SendPhoto whose photo is a str (the stored ID). out.send(chat, View(text=..., photo=PhotoRef(file_id='STALE'))) returns SendResult(state=failed, error=bad_request) after exactly one SendPhoto call. The contract requires a second SendPhoto with the file uploaded from data after forgetting the ID.
- Evidence: uv run pytest -q tests/e2e/qa6/render-queue/test_qa6_render_queue_2.py -> AssertionError: (SendResult(state=<SendState.failed: 'failed'>, message_id=None, error='bad_request'), 1); the only SendPhoto call has photo='STALE'. grep: forget_file_id is defined in src/plantnurse/render/service.py:135 and in domain/render.py:68 but has no caller in src/plantnurse/bot or ui/out.py.
- Scratch test: tests/e2e/qa6/render-queue/test_qa6_render_queue_2.py
- Verifier (severity medium): bot-framework.md §9.2 rule 10 and render.md rule 5 require the sender to clear a rejected stored file ID and send again with the file bytes. out.py has no such path. images.py returns PhotoRef(file_id=...) with no data, so a rejected ID makes every later send fail. Nothing in bot calls forget_file_id or set_file_id(None).
- Suggested fix: Give PhotoRef a fallback (a loader for the data plus a forget callback), or have images.py build the PhotoRef with data and a forget callback. On TelegramBadRequest for a file-ID send, TelegramOut calls forget, reloads the data and resends once with remember set. Do the same for art.

### delivery-1: Rich-message nudge pages are never recorded as keyboard messages, so member removal does not stub them
- Where: `src/plantnurse/bot/ui/out.py`:417
- Contract: docs/contracts/bot-framework.md §7.7 and §7.8 (keyboard records; a call's Message result is recorded like a send); docs/contracts/nudges.md §6 rule 6 (removal stubs the removed member's page once)
- What: TelegramOut._succeed records a call() result with keyboard=False, unconditionally. send_view (src/plantnurse/bot/insights/rich.py:137) sends care-message pages with SendRichMessage through out.call(...) and an inline reply_markup when settings.tg_rich_messages is on. Those pages therefore never enter the keyboard_messages record. Per bot-framework.md §7.7 that record is what member removal (T22) uses to stub a removed member's messages. With the flag on, a removed member keeps live, clickable nudge buttons on the old pages. The default is off (src/plantnurse/config.py:57), so this only bites when the flag is enabled.
- Repro: Set tg_rich_messages=True, deliver a multi-item care message to Anna, then remove her with remove_member. Inspect the keyboard record for her chat: the rich page's message_id is absent, while the same page sent through out.send() is present. Not run; read from code.
- Evidence: out.py:416-418: elif op.kind == "call": if isinstance(result, Message): self._note_sent(c, result, keyboard=False, photo=bool(result.photo)). rich.py:137: message = await out.call(chat_id, method, retry_after=retry_after, timed=True) with reply_markup=to_markup(view.rows, ...) on the method.
- Scratch test: none
- Verifier (severity low): _succeed records call() results with keyboard=False. Rich pages sent through out.call carry a reply_markup, so they never enter keyboard_messages. bot-framework §7.7 says every sent message with an inline keyboard is recorded, and T22 uses that record to stub a removed member's messages. It only matters with tg_rich_messages on, which is off by default.
- Suggested fix: In the call branch, set keyboard from the request: true when the method has a non-empty reply_markup with an inline_keyboard. Add a test for the rich path.


## Rules
- Every finding gets a regression test in your own tests folder that fails before your fix and passes after. The scratch tests under `tests/e2e/qa6/` are evidence only: read them, do not edit or rely on them (they are deleted after this round). If a regression can only be shown through the e2e harness, say so under Requests and name the scratch test.
- If you judge a finding wrong after reading the code and contracts, do not change code for it: say why under Deviations, citing the contract.
- English output stays as it is except where the finding is about wrong English. Ukrainian texts follow `i18n.md` §7; the apostrophe is ʼ.
- Existing tests: change an assertion only when the finding shows the asserted behaviour is the defect; list each such change under Deviations.
- Run `uv run ruff check` and `uv run ruff format` on the files you changed only (never `--fix` over the whole of `src/plantnurse/bot`: three other agents edit other bot sub-packages now), `uv run mypy src/plantnurse/bot tests/bot`, and `uv run pytest -q tests/bot/framework tests/bot/screens tests/bot/snapshots tests/bot/flows` plus any other bot test file your change touches. The Chief runs the whole bot suite afterwards.
- Finish with the dev report format from CLAUDE.md.

# Q7-bot-insights: QA round 7 fixes

Confirmed findings from the 500-agent QA round (2026-12-16). Each was reproduced or shown in the code by a verifier. Fix each at its root, in the narrowest place that is correct.

## You own
- `src/plantnurse/bot/insights/**`
- `tests/bot/insights/**`

## Read
`CLAUDE.md`, the contracts each finding names, `docs/contracts/i18n.md` for any text change.

## Findings
### lang_insights_uk_timing-1: Regenerate tap during a running generation rejects and deletes the picture, then refuses
- Where: `src/plantnurse/bot/insights/art_settings.py`
- Contract: art.md rule 6 (refusals change nothing); the code's own comment 'refuse before rejecting: a refusal changes nothing'
- What: In the ArtAct.regenerate_ok branch of on_art, the usage() pre-check covers key, art_on and cap only. It does not check the running flag. Then it calls deps.art.reject(actor, asset_id) and only after that deps.art.regenerate(...). regenerate() calls _begin() (src/plantnurse/art/service.py:265) which raises Refused('already_running') while another generation (generate missing, restyle or an earlier regenerate) holds _busy. The reject already ran: _decide() sets the state to rejected and deletes the file (service.py ~206-240). The member gets only the refusal notice, and the picture is gone from the approved set. A stale Regenerate confirm, tapped while a 30+ second generation runs, is enough. The fix is to run the busy/cap/key gate before any reject, or to regenerate before rejecting.
- Repro: Harness test: make a keyed harness, Generate missing, Yes, then set the fake art library's running flag (art._running = True) to model a run in progress, then press the regenerate_ok callback for the pending asset.
- Evidence: Scratch test output: AssertionError: picture rejected and deleted; notice: 'A generation run is already under way. Try again in a few minutes.' ... assert <ArtState.rejected> is not <ArtState.rejected>. Same ordering in the real service: regenerate() at service.py:258-279, _begin() at line 265 after the caller's reject.
- Scratch test: tests/e2e/qa7/lang_insights_uk_timing/test_qa7_lang_insights_uk_timing_1.py
- Verifier (severity medium): regenerate_ok pre-check skips the running flag. reject() commits and deletes the file first. regenerate() then raises Refused('already_running') from _begin(). The refusal comment in the handler says a refusal changes nothing, but here it does.
- Suggested fix: Regenerate before rejecting, or add a service-level preflight (running, catalogue, no pending) that raises before any decision. Better: an ArtService method that rejects and regenerates in one guarded step, so every refusal happens before the reject commits.

### art_library_state-1: Art settings screen fails for the whole Art section when a pending picture's file is missing
- Where: `src/plantnurse/bot/insights/art_settings.py`:138
- Contract: docs/contracts/art.md rule 4 (pending() lists every pending version with its path), rule 14 (verify_store reports missing files; restore relies on it), rule 3 (a missing served file degrades to None, never an error)
- What: ArtSettingsScreen.render() reads the pending picture unguarded: PhotoRef(data=item.path.read_bytes(), ...). If the file under DATA_DIR/art is gone (manual delete, partial restore), read_bytes raises, the screen never renders, and the admin gets the generic 'Something went wrong' redraw error every time they open Settings > Art. Because the same render also draws Approve/Reject, Next, Generate missing and the Art on/off switch, the admin has no way in the bot to reject the broken picture, generate, or switch art off. Only a file restore or a manual DB fix clears it. The contract only covers missing served files (rule 3), so a missing pending file should degrade to a text-only view or a refusal, not break the screen.
- Repro: Harness with keyed fixture (tests/bot/insights/test_art.py): generate(keyed), take the first pending PendingArt, unlink its path, open_screen(keyed, ADMIN, 'ia', ArtParams()). The screen text is 'Something went wrong. Nothing was recorded twice; please try again.' and the log shows 'redraw failed'. Scratch test: tests/e2e/qa7/art_library_state/test_qa7_art_library_state_2.py (fails on the current code).
- Evidence: AssertionError: assert ('Waiting' in 'Something went wrong. Nothing was recorded twice; please try again.\n\n PlantNurse ...' or 'Nothing is waiting' in '...') ; captured log: ERROR plantnurse.bot.middlewares.errors:errors.py:66 update failed; ERROR ...errors.py:99 redraw failed
- Scratch test: tests/e2e/qa7/art_library_state/test_qa7_art_library_state_2.py
- Verifier (severity low): PhotoRef(data=item.path.read_bytes()) is unguarded and pending() does not check the file exists. A missing file raises, so the whole Art screen fails and the admin cannot reject or toggle art.
- Suggested fix: Catch OSError around read_bytes. Render the screen text-only with a note, and keep the Reject, Generate and on/off buttons. Optionally skip or flag pending items whose files are missing.

### lang_insights_uk_contract-1: Art screen offers Generate missing, with a spend confirmation, when art is off or the picture cap is reached; the tap is then refused
- Where: `src/plantnurse/bot/insights/art_settings.py`:176
- Contract: art.md section 6 (generation checks: no_key, art_off, cap_reached refusals) and section 4 usage() fields (generation_available); the regenerate gate added in 1e3df8c (line 155) applies the same rule to regenerate but not to generate
- What: The Generate button is shown whenever usage.missing > 0 (line 176). In src/plantnurse/art/service.py usage(), missing = len(_missing()) (line 147) ignores art_on and the cap, while generation_available (line 163) includes both. So with art switched off, or with generated >= cap, the admin still sees '✨ Generate missing (N)'. Its confirmation (art.confirm_title: 'This spends Meta credit ... Each picture costs about $0.01', art.confirm_generate: 'This asks Meta to draw up to N new pictures') then leads to Refused('art_off') or Refused('cap_reached') (service.py lines 309 and 317), shown as 'Art is off. Turn it on first.' or 'The picture limit is reached.'. Nothing is spent, but the screen promises a spend that cannot happen. The same commit gated the regenerate button on generation_available with the comment 'a regenerate that cannot draw would only reject', so the generate button is inconsistent with it.
- Repro: 1) Admin with a Meta key and art on opens Settings > Art: Generate button shown (missing 22). 2) Admin taps 'Turn art off' (or sets cap reached), returns to Art: the Generate button is still listed. 3) Tap it, then 'Yes, spend the credit': the bot answers with the refusal text 'Art is off. Turn it on first.' instead of hiding the button. Scratch probe: tests/e2e/qa7/lang_insights_uk_contract/test_qa7_lang_insights_uk_contract_1.py (it reaches the Art screen with 'Generate missing (22)' in the button list; the art-off state could not be forced reliably in the harness, because the fake art library keeps its own art_on flag, which disagrees with the household setting).
- Evidence: art_settings.py:155 `if usage.generation_available:  # a regenerate that cannot draw would only reject`; art_settings.py:176 `if usage.missing:`; service.py:147 `missing = len(await self._missing())`; service.py:163 `generation_available=key and art_on and generated < self.cap`. Harness output on the Art screen: buttons ['✨ Generate missing (22)', 'Turn art off', ...] and after tapping generate: 'This asks Meta to draw up to 22 new pictures. Each picture costs about $0.01.'
- Scratch test: tests/e2e/qa7/lang_insights_uk_contract/test_qa7_lang_insights_uk_contract_1.py
- Verifier (severity low): The Generate button is gated on usage.missing only. usage.missing ignores art_on and the cap, while generation_available includes both. The admin gets a spend confirmation and then a refusal.
- Suggested fix: Show the Generate button only when usage.missing and usage.generation_available. Optionally show a disabled button with the reason.

### lang_art_ukrainian-1: Ukrainian Art confirmation prints the picture price with a decimal point
- Where: `src/plantnurse/bot/insights/art_settings.py`:225
- Contract: docs/contracts/i18n.md section 2 rule 5 (fmt_number: Ukrainian uses a decimal comma); docs/contracts/art.md section 3 (ART_IMAGE_COST_USD)
- What: The Art confirmation passes the raw Decimal ART_IMAGE_COST_USD as the {cost} parameter of the Ukrainian art.confirm_title text (src/plantnurse/bot/insights/copy.py, uk entry, line ~495: "Кожна картинка коштує приблизно ${cost}."). str(Decimal('0.01')) gives '0.01', so a Ukrainian member reads a decimal point. Contract i18n.md section 2 rule 5 requires a decimal comma in Ukrainian and the codebase already routes money through fmt_number elsewhere (stats.py dollars(), spend.py). English output is unaffected. The same number is also not run through fmt_number in the English text, which is fine.
- Repro: Scratch test tests/e2e/qa7/lang_art_ukrainian/test_qa7_lang_art_ukrainian_1.py: start_harness with meta_api_key, open Settings > Art, switch alex to Language.uk, tap 'Generate missing', assert '0,01' in the confirmation text.
- Evidence: Test output (assertion failed):
'⚠️ <b>Це витрачає кредит Meta</b>\nЦе просить Meta намалювати до 33 нових картинок. Кожна картинка коштує приблизно $0.01.\nСтворено ілюстрацій: 0 із 500 дозволених · 0 чекають на рішення'
FAILED test_uk_art_confirm_price_uses_decimal_comma: AssertionError
- Scratch test: tests/e2e/qa7/lang_art_ukrainian/test_qa7_lang_art_ukrainian_1.py
- Verifier (severity low): The raw Decimal ART_IMAGE_COST_USD is passed as cost, so Ukrainian reads $0.01. i18n.md requires a decimal comma in Ukrainian.
- Suggested fix: Pass cost=fmt_number(lang, float(ART_IMAGE_COST_USD), 2) from plantnurse.i18n, and keep the dollar sign in the copy.

### art_library_contract-3: Generate-missing notice says pictures wait for a decision when none were made
- Where: `src/plantnurse/bot/insights/art_settings.py`:274
- Contract: docs/contracts/art.md rule 7 (stopped_on_errors after PROVIDER_FAILURE_STOP consecutive failures, stopped_at_cap) and rule 11 (failed rows are not pending)
- What: The generate_ok branch shows COPY.n(lang, 'art.generated', len(report.generated)) and ignores report.failed, report.stopped_on_errors and report.stopped_at_cap. When the provider is down, the admin sees 'Generated 0 pictures. They wait for your decision.' with no reason; the same happens when the cap stops the run before any picture is made. Nothing waits in that case, and the message gives no hint that the run stopped early.
- Repro: Script the provider to return 'error' three times for missing keys and tap Generate in Settings > Art. generate_missing returns generated=() and stopped_on_errors=True; the notice built from len(report.generated) is the 'art.generated' plural 'other' form at copy.py:257-260 with count 0.
- Evidence: Code: art_settings.py:273-275 'report = await deps.art.generate_missing(actor)' / 'notice = COPY.n(lang, "art.generated", len(report.generated))' / 'await nav.back(notice=notice)'. copy.py:257-260 'art.generated': {'one': 'Generated {count} picture. It waits for your decision.', 'other': 'Generated {count} pictures. They wait for your decision.'}. The report fields stopped_on_errors and failed are never read in the bot.
- Scratch test: none
- Verifier (severity low): The generate_ok notice uses only len(report.generated). When the run is stopped by errors or the cap and nothing was made, the admin reads 'Generated 0 pictures. They wait for your decision.' with no reason. report.failed, stopped_on_errors and stopped_at_cap are never read.
- Suggested fix: When report.generated is empty or report.stopped_on_errors or report.stopped_at_cap is set, add a notice that says the provider failed or the cap stopped the run. Add copy keys in English and Ukrainian.

### lang_art_timing-1: Regenerate with a failed provider result tells the admin a new picture was generated
- Where: `src/plantnurse/bot/insights/art_settings.py`:280
- Contract: docs/contracts/art.md rule 8 (regenerate returns pending, or failed after rule 11) and rule 11 (a second rejection records a failed row, not counted); the screen text must match the result
- What: On the regenerate confirmation (ArtAct.regenerate_ok), the handler rejects the shown pending picture, then calls deps.art.regenerate(). ArtService.regenerate() returns an ArtAsset whose state is failed when the provider result is empty or fails the output check twice (service.py _attempt, lines ~351-412). The handler ignores that state and always shows COPY 'art.regenerated' = 'A new picture was generated. It waits for your decision.' Result: the admin's picture is gone, no new picture is waiting, and the screen claims one is. The Ukrainian copy 'Нову картинку створено. Вона чекає на ваше рішення.' has the same problem. The admin is then likely to think a picture is waiting and look for it.
- Repro: Scratch test tests/e2e/qa7/lang_art_timing/test_qa7_lang_art_timing_1.py: generate the missing set (keyed fixture), script the fake provider with two empty results, tap 'Regenerate this one' then 'Yes, spend the credit'. The pending count drops 22 to 21, no pending version exists for that key, and the screen still reads 'A new picture was generated.'
- Evidence: Test output: SCREEN: 'A new picture was generated. It waits for your decision.' ... PENDING before/after: 22 21 same key pending: 0; AssertionError: 'A new picture was generated' is contained here. Code: art_settings.py handler 'elif act is ArtAct.regenerate_ok: ... await deps.art.regenerate(actor, asset_id) ... await nav.back(notice=COPY.t(lang, "art.regenerated"))' with no check of the returned asset.state.
- Scratch test: tests/e2e/qa7/lang_art_timing/test_qa7_lang_art_timing_1.py
- Verifier (severity medium): regenerate() returns an ArtAsset whose state may be failed. The handler ignores it and always shows 'A new picture was generated', although the old picture was rejected and nothing is waiting.
- Suggested fix: Capture the returned asset. If asset.state is not ArtState.pending, show a failure notice (new copy key in English and Ukrainian: no new picture could be made, try again). Show the success notice only for pending.

### lang_art_contract-1: Regenerate on a pending picture rejects it even when the run is refused as already_running
- Where: `src/plantnurse/bot/insights/art_settings.py`:288
- Contract: docs/contracts/art.md rule 6 (each refusal changes nothing; already_running is checked before any change) and rule 8
- What: In build_router, the regenerate_ok branch first calls deps.art.reject(actor, asset_id) (wrapped in suppress(Refused)) and only then calls deps.art.regenerate(). When a generation run is already in progress, regenerate() refuses with Refused("already_running"), but the pending picture has already been rejected, so its file is deleted and it disappears from the approval queue. The refusal notice (art.r.already_running) is then shown as if nothing happened. The Regenerate button is offered during a run because generation_available does not look at the running flag. Result: an admin who taps Generate missing and then Regenerate on a waiting picture loses that picture without deciding on it.
- Repro: uv run pytest -q -x tests/e2e/qa7/lang_art_contract/test_qa7_lang_art_contract_1.py . The test uses the fake art switch, generates pending pictures, sets the fake library's _running flag (a run in progress), then taps Settings > Art > Regenerate this one > Yes, spend the credit and checks that the first pending asset is still pending.
- Evidence: AssertionError: ('refused regenerate (already_running) rejected the pending picture', ...) assert [19, 20, 15, 16, 17, 21, ...] == [18]. Asset 18, the picture the admin was shown, is no longer in pending() after the refused regenerate. Code path: art_settings.py:286-289 (usage checks, then 'with suppress(Refused): await deps.art.reject(actor, asset_id)' followed by 'await deps.art.regenerate(actor, asset_id)').
- Scratch test: tests/e2e/qa7/lang_art_contract/test_qa7_lang_art_contract_1.py
- Verifier (severity medium): art_settings.py regenerate_ok checks key, art_on, cap but not already_running, then rejects the pending asset before regenerate(). art.md rule 6 says already_running refuses with no change; reject first loses the picture.
- Suggested fix: Do not reject before regenerate succeeds on the running check. Expose a running flag in art usage (or pre-check) and refuse already_running before reject; or have the bot catch Refused from regenerate and re-approve/restore the pending state. Best: art library adds a combined regenerate-replacing-pending path that checks all refusals first.

### lang_insights_uk_state-1: Help's data section tells members only that scenery prompts go to Meta; species names also go to Meta and the art disclosure is never shown in Help
- Where: `src/plantnurse/bot/insights/copy.py`:63
- Contract: docs/contracts/art.md section 3 rule 17 and section 6 item 20 ("Help with `disclosure`": Help (T50) shows disclosure(lang)); i18n.md for the Ukrainian wording
- What: Art sends a species name to Meta for species illustrations (art/prompts.py:29-30 builds C.SPECIES_SUBJECT.format(species=...)), and the contract's disclosure text (domain/art.py:58, DISCLOSURE_TEXT at :68) says 'Species names and scenery descriptions are sent to Meta'. Help's data text (copy.py:63 en, :324 uk, rendered by help.py data_text at line 138) says only 'Scenery prompts go to Meta only while art is on' / 'Описи для ілюстрацій — до Meta', so species names are left out. Help.py never calls deps.art.disclosure(), so the contract's Help disclosure is not shown there at all; only Settings > Art shows it (art_settings.py:207-209). A member reading Help gets an incomplete list of what leaves the household.
- Repro: uv run pytest -q tests/e2e/qa7/lang_insights_uk_state/test_qa7_lang_insights_uk_state_2.py (two scratch assertions: help.providers names species; help.py references disclosure). Both fail on current code.
- Evidence: AssertionError: Plant photos, plant chat and care context go to Anthropic. City coordinates go to Open-Meteo. Scenery prompts go to Meta only while art is on. ... (no 'species'); and 'Help does not consume art.disclosure()' with inspect.getsource(help.py) lacking 'disclosure'. Meta receives the species name: art/prompts.py:30 C.SPECIES_SUBJECT.format(species=_species_text(rest)).
- Scratch test: tests/e2e/qa7/lang_insights_uk_state/test_qa7_lang_insights_uk_state_2.py
- Verifier (severity low): Help never calls deps.art.disclosure() though art.md rule 17/20 says Help shows it; help.providers omits species names sent to Meta.
- Suggested fix: In help.py data_text append esc(await deps.art.disclosure(lang=lang)) when not None, and drop or reword the Meta sentence in help.providers to avoid duplication.

### lang_cost_contract-1: English count of one renders as '1 calls' on the Stats screen (cost line, per-route cache rows, unknown-price line)
- Where: `src/plantnurse/bot/insights/copy.py`:261
- What: The English catalog entries for the plural keys calls, calls_of and calls_unknown use the same template for the 'one' and 'other' forms (calls: {"one": "{count} calls", "other": "{count} calls"}; calls_of identical; calls_unknown has 'calls had an unknown price' in both forms). plural_category('en', 1) returns 'one', so any count of exactly 1 is rendered as '1 calls'. Stats screen callers reach these keys directly: stats.py line 97 (total calls line), line 108 (calls_unknown), line 129 (stats.cache_row via calls_of, shown as '• {route}: {pct} of {calls}'), and line 141 (stats.warn). A route or month with one AI call therefore shows e.g. 'translate: 0% of 1 calls'. Ukrainian entries have proper one/few/many forms, so the defect is English only. Fix: give the English 'one' form its singular noun ('{count} call', and '{count} call had an unknown price.').
- Repro: Run the scratch test: uv run pytest -q -x tests/e2e/qa7/lang_cost_contract/test_qa7_lang_cost_contract_1.py. Calls COPY.n(Language.en, 'calls', 1) and COPY.n(Language.en, 'calls_of', 1) and asserts '1 call'.
- Evidence: AssertionError: assert '1 calls' == '1 call'  (test_english_single_call_count_agrees, FAILED). copy.py lines 261-265: "calls": {"one": "{count} calls", "other": "{count} calls"}, "calls_of": {"one": "{count} calls", "other": "{count} calls"}. i18n.py plural_category: en -> 'one' if n == 1 else 'other'.
- Scratch test: tests/e2e/qa7/lang_cost_contract/test_qa7_lang_cost_contract_1.py
- Verifier (severity low): English 'one' forms of calls, calls_of, calls_unknown reuse the plural noun, giving '1 calls'.
- Suggested fix: Set English one forms to '{count} call', '{count} call' and '{count} call had an unknown price.'.

### reports_monthly_inputs-1: Health report shows a plant's current nickname, not the one from when the report was built
- Where: `src/plantnurse/bot/insights/health_report.py`:76
- Contract: docs/contracts/care-advisor.md section 8, ReportPlant.name: "nickname when the report was built"
- What: report_lines() prefers the live inventory nickname (names.get(int(p.plant_id), p.name)) over the name stored in the report. The stored report keeps the old name, but the screen shows the new one. The contract says the name is the nickname at build time. The effect is user-visible: a renamed plant shows its new name in an old month's report. The contract does not say the live name should win, so this breaks the stated rule.
- Repro: Scratch test tests/e2e/qa7/reports_monthly_inputs/test_qa7_reports_monthly_inputs_4.py: run_day to 2027-01-01 builds the December report (plant 1 is 'Monstera'); rename plant 1 to 'Renamed Fig' via h.services.inventory.update_facts; open Health report as alex.
- Evidence: BUILT NAME Monstera / SCREEN FIRST LINE ['▫️ <b>Renamed Fig</b>: stable 🟢'] / STORED NAME Monstera
- Scratch test: tests/e2e/qa7/reports_monthly_inputs/test_qa7_reports_monthly_inputs_4.py
- Verifier (severity low): report_lines prefers the live nickname over the stored ReportPlant.name, contradicting 'nickname when the report was built'.
- Suggested fix: Use p.name always in report_lines; drop the live-name map (or use it only when the stored name is empty).

### lang_readings_uk_ukrainian-1: History shows every reading as 'Перевірка ґрунту' (soil check), also for reservoir and bark plants
- Where: `src/plantnurse/bot/insights/history.py`:89
- Contract: care-rules.md section 1 (check kinds by medium: reservoir and bark have their own checks); i18n.md section 3 rule 1 and section 7 (medium words in every surface)
- What: entry_parts() builds the label of every Reading entry with COPY.t(lang, "history.soil", label=...), whose Ukrainian text is "Перевірка ґрунту: {label}" (src/plantnurse/bot/insights/copy.py:405). The prefix is unconditional, so a Ukrainian member's history of a clay-pebble reservoir plant reads "Перевірка ґрунту: Мало води" and a bark plant reads "Перевірка ґрунту: Легкий, коріння сріблясте". The noun is wrong for the medium: a reservoir check is not a soil check, and the bark check is on the pot and roots. The English copy says "Soil check: ..." for the same entries, so the fault is shared, but in Ukrainian it is the medium noun the owner asked to be checked (ґрунт vs резервуар/кора). Only the answer label is medium-specific; the prefix is not.
- Repro: Scratch test: build a real plantnurse.domain.services.Reading (check_kind reservoir, level low) for a clay_pebbles_reservoir plant and a bark plant; call plantnurse.bot.insights.history.entry_parts(deps, plant_id, (at, 'read', reading), 'Europe/Kyiv', Language.uk) with deps.care_advisor.check_wording returning care.wording.wording_for(medium, None, 14.0, lang=lang); assert 'ґрунт' not in what.
- Evidence: AssertionError: Перевірка ґрунту: Мало води  (reservoir, level low)
AssertionError: Перевірка ґрунту: Легкий, коріння сріблясте  (bark, level light_silvery)
2 failed, 1 passed-free; run: uv run pytest -q tests/e2e/qa7/lang_readings_uk_ukrainian/test_qa7_lang_readings_uk_ukrainian_2.py
- Scratch test: tests/e2e/qa7/lang_readings_uk_ukrainian/test_qa7_lang_readings_uk_ukrainian_2.py
- Verifier (severity low): history.soil prefix is unconditional, so reservoir and bark readings read as soil checks in English and Ukrainian; care-rules defines medium-specific checks.
- Suggested fix: Use a neutral prefix by check_kind/medium (e.g. 'Check: {label}' / 'Перевірка: {label}') or take the check noun from check_wording's wording object.

### lang_insights_uk_ukrainian-1: Stats screen formats Ukrainian token and count figures with its own thousands separator, bypassing fmt_number
- Where: `src/plantnurse/bot/insights/stats.py`:51
- Contract: docs/contracts/i18n.md section 2 item 5 (fmt_number: no thousands separator in either language) and section 3 item 5 (numbers through fmt_number)
- What: count() in the stats screen inserts a thousands separator for every Ukrainian figure: a no-break space (U+00A0) in Ukrainian and a comma in English. The Ukrainian stats figures (tokens line, cost rows, route rows) therefore show grouped digits, which the i18n contract does not allow, and they do not go through fmt_number. English output is unchanged by the contract's rule 3.2, so only the Ukrainian path is in conflict. Impact is a formatting deviation, not a wrong number, so the severity is low.
- Repro: uv run python tests/e2e/qa7/lang_insights_uk_ukrainian/probe_tmp.py (prints count(1234567, Language.uk) next to fmt_number(Language.uk, 1234567, 0)). The stats.py count() call sites are at lines 102-104 (tokens line, i/o/c).
- Evidence: count(1234567, uk) -> '1\xa0234\xa0567'; fmt_number(uk, 1234567, 0) -> '1234567'. stats.py:51-53: sep = "," if lang is Language.en else chr(0xA0); re.sub(...). i18n.md line 40: 'no thousands separator in either'.
- Scratch test: tests/e2e/qa7/lang_insights_uk_ukrainian/probe_tmp.py
- Verifier (severity low): i18n.md section 2 item 5 says no thousands separator in either language. stats.count() adds a comma in English and a no-break space in Ukrainian. The finding is wrong that English is unaffected: the English comma deviates too. The deviation is cosmetic.
- Suggested fix: Make count() return fmt_number(lang, n, 0), or get an owner decision that Stats token counts may be grouped and put that in i18n.md.


## Also
lang_insights_uk_timing-1 and lang_art_contract-1 may be one defect; check. You may add new text keys (English and Ukrainian together) to `src/plantnurse/bot/ui/copy.py`, which another agent owns: append only, with small exact edits, never reformat or reorder it; other agents may append there at the same time.

## Rules
- Every finding gets a regression test in your own tests folder that fails before your fix and passes after. The scratch tests under `tests/e2e/qa7/` are evidence only: read them, do not edit or rely on them (they are deleted after this round). If a regression can only be shown through the e2e harness, say so under Requests and name the scratch test.
- If you judge a finding wrong after reading the code and contracts, do not change code for it: say why under Deviations, citing the contract.
- English output stays as it is except where the finding is about wrong English. Ukrainian texts follow `i18n.md` §7; the apostrophe is ʼ.
- Existing tests: change an assertion only when the finding shows the asserted behaviour is the defect; list each such change under Deviations.
- Run `uv run ruff check` and `uv run ruff format` on the files you changed only (never `--fix` over the whole of `src/plantnurse/bot`: other agents edit other bot sub-packages now), `uv run mypy src/plantnurse/bot tests/bot`, and `uv run pytest -q tests/bot/insights` plus any other bot test file your change touches. The Chief runs the whole bot suite afterwards.
- Finish with the dev report format from CLAUDE.md.

# Q6-bot-nudges: QA round 6 fixes

Confirmed findings from the 100-agent QA round (2026-12-16). Each was reproduced by a verifier. Fix each at its root, in the narrowest place that is correct.

## You own
- `src/plantnurse/bot/nudges/**`
- `tests/bot/nudges/**`

## Read
`CLAUDE.md`, the contracts each finding names, `docs/contracts/i18n.md` for any text change.

## Findings
### photos-1: First photo for a photo request says "I could not tell from this photo" when no comparison ran
- Where: `src/plantnurse/bot/nudges/copy.py`:156
- Contract: ai-routes.md PhotoComparison rule 2 and conformance 5 (no_earlier_photo: no API call); bot copy "photo.inconclusive" is used for every inconclusive outcome
- What: When a plant has no earlier photo, PhotoComparison.compare returns inconclusive with reason no_earlier_photo and makes no API call. photo_fallback (bot/nudges/photo.py, the PhotoResult built from found_result.outcome) maps that to the generic outcome inconclusive, and the sheet shows photo.inconclusive ("I could not tell from this photo. No status was changed."). The member is told a comparison was judged unclear, though nothing was compared. The wording is misleading for a plain first photo, which the member did nothing wrong to produce. A dedicated line (for example, saying this is the first photo, so there is nothing to compare yet) would fix it; the Retake button remains.
- Repro: Plant monstera with no earlier photo. Create a photo_request occurrence due today, open the nudge page, tap Send photo, send an album of 3 (or one photo). The sheet shows the "could not tell" line. h.ai.calls('photo_compare') is 0.
- Evidence: Scratch test tests/e2e/qa6/photos/test_qa6_photos_1.py::test_album_for_photo_request fails at its new assertion: AssertionError: ... "🤷 I could not tell from this photo. No status was changed." The same run prints COMPARE CALLS: 0 and ATTS: 3. Grep: src/plantnurse/ai/compare.py:85 returns inconclusive "no_earlier_photo"; src/plantnurse/bot/nudges/copy.py:156 and :366 hold the only photo.inconclusive text.
- Scratch test: tests/e2e/qa6/photos/test_qa6_photos_1.py
- Verifier (severity low): no_earlier_photo makes no comparison, yet the sheet shows the generic 'could not tell from this photo' line. The text is wrong for a first photo.
- Suggested fix: In bot/nudges/photo.py keep the reason no_earlier_photo on the PhotoResult. Add a catalog line in en and uk, such as 'First photo saved, nothing to compare yet'. Show it in place of photo.inconclusive for that reason.

### lang-cost-1: Spend notice says spend is "over" the threshold when both shown figures read the same
- Where: `src/plantnurse/bot/nudges/copy.py`:219
- What: SpendWatch.check (src/plantnurse/ai/spend.py) fires when spend_usd >= threshold, so the first crossing can be a few cents above the threshold. The notice then formats both amounts to two decimals with money() (bot/nudges/singles.py:270), so spend 10.004 and threshold 10 render as "$10.00" and "$10.00", yet the admin.spend text ("AI spend for {month} is ${spend}, over the ${threshold} threshold.", and the Ukrainian "понад поріг") says it is over. The text contradicts its own numbers. Same wording problem on the Ukrainian line. Possible fix: say "reached" (or "at or over") instead of "over".
- Repro: uv run pytest -q tests/e2e/qa6/lang-cost/test_qa6_lang_cost_1.py::test_spend_notice_does_not_say_over_when_shown_figures_are_equal
- Evidence: AssertionError: AI spend for 2026-12 is $10.00, over the $10.00 threshold.  (params spend='10.00', threshold='10.00')
- Scratch test: tests/e2e/qa6/lang-cost/test_qa6_lang_cost_1.py
- Verifier (severity low): SpendWatch fires at spend >= threshold, and money() rounds both figures to 2 decimals. The text can read '$10.00, over the $10.00 threshold'.
- Suggested fix: Reword admin.spend in en and uk to 'reached' ('сягнули порога'), or 'at or over'.

### care-message-1: Bulk-watering button counts only visible waterings, but its confirmation also marks waterings hidden behind a More button
- Where: `src/plantnurse/bot/nudges/handlers.py`:393
- Contract: docs/contracts/nudges.md section 3 rule 11 (items past the per-plant cap sit behind the plant's More button) and section 6 rule 4 (a MoreLink's occurrences are pinned to the page carrying its button); the bulk count is computed in src/plantnurse/bot/nudges/render.py:882 from shown items only
- What: In care_page the 'Mark N waterings done' button is built from `waterings = [s for s in shown ...]` (render.py:882), i.e. only items visible on the page. When the user taps it, on_bulk (handlers.py:393-398) iterates over `page.occurrence_ids`, which includes every occurrence pinned to the page, including items behind a More link. So the confirmation counts more waterings than the button promised, and it marks hidden waterings done when the user confirms. Repro: Monstera has four rank-2 items due the same day (check, reservoir_check, pest_inspection, water created last), so the watering ranks last and lands behind More. Pothos has a water and a refill, both visible. The button reads 'Mark 2 waterings done', and tapping it gives 'Mark 3 waterings done?' with the list '• Pothos • Pothos • Monstera'.
- Repro: uv run pytest -q -x tests/e2e/qa6/care-message/test_qa6_care_message_1.py (scenario: monstera watering behind More; pothos water and refill visible; tap the bulk button; compare the counts)
- Evidence: AssertionError: button said 2, confirmation says 3: '💧 <b>Mark 3 waterings done?</b>\n• Pothos\n• Pothos\n• Monstera\nChecks, chores, follow-ups, photos and alerts stay open.'  assert 3 == 2
- Scratch test: tests/e2e/qa6/care-message/test_qa6_care_message_1.py
- Verifier (severity medium): The bulk button count comes from the shown items only (render.py:882). The 'ask' handler iterates every page.occurrence_ids, which includes items pinned behind a More link. Confirming therefore marks watering the owner was never shown as done.
- Suggested fix: Make the bulk preview and its confirmation cover only the waterings visible on the page. Either store the shown watering ids on the page or in rt.mem when the care page is rendered, or exclude ids that belong to a MoreLink via more_items. Alternatively include the hidden waterings in the button count and the page list.

### cadence-q-1: Stale cadence button overrides an answer given on the Chores screen (second answer accepted)
- Where: `src/plantnurse/bot/nudges/handlers.py`:532
- Contract: care-rules.md §7 rule 11: "Any answer, Keep included, is final"; nudges.md §7 rule 9; the on_cadence docstring itself says "an answer already given changes nothing"
- What: on_cadence claims the answer only through answer_key (package_state key cadence_answered:<plant>:<kind>). An answer given through Engine.set_chore_cadence from the Chores screen (bot/plants/chores.py, on_back_to_normal, or any other member answer) writes only the engine's cadence_chosen: key (engine/care_windows/cadence.py mark_chosen), never answer_key. So when a still-visible question's old Keep/Half/Stop button is tapped later, set_if_absent wins, the question still passes the `asked` check, and set_chore_cadence runs again, overwriting the earlier answer. The member gets a normal re-render instead of the cadence.stale line. The question's buttons also stay live on every page after the Chores-screen answer. Fix idea: have on_cadence (or answered_code / question_items) also refuse when Cadences.chosen(plant, kind) is true, and show the stale line.
- Repro: Scratch test tests/e2e/qa6/cadence-q/test_qa6_cadence_q_1.py: lapse a rotate chore until the cadence question is delivered (reuses run_until_asked from test_qa3_reask); call Engine.set_chore_cadence(alex, plant, rotate, stopped) (the Chores-screen path); tap the old Keep button on the question's page as anna; then check cadences.get(plant, rotate).
- Evidence: uv run pytest -q -x tests/e2e/qa6/cadence-q/test_qa6_cadence_q_1.py -> FAILED: AssertionError: a second answer (Keep) overrode the first (Stop); assert <ChoreCadence.normal: 'normal'> is <ChoreCadence.stopped: 'stopped'>
- Scratch test: tests/e2e/qa6/cadence-q/test_qa6_cadence_q_1.py
- Verifier (severity medium): on_cadence claims only the bot's own answer_key. An answer given through the Chores screen sets only the engine's cadence_chosen key. A stale Keep, Half or Stop button then wins set_if_absent and overwrites the earlier answer. That breaks 'Any answer is final' (care-rules.md §7 rule 11) and the handler's own docstring.
- Suggested fix: In on_cadence, before the claim, refuse with cadence.stale when deps.engine cadences.chosen(plant, kind) is true, or when the stored cadence differs from normal. Make answered_code and question_items fall back to the engine's chosen state so the buttons disappear after a Chores-screen answer.

### lang-stale-callbacks-1: Page notice kept as English text and redrawn after the member switches to Ukrainian
- Where: `src/plantnurse/bot/nudges/pages.py`:135
- Contract: docs/contracts/i18n.md §3 rules 1 and 3 (every text drawn in the receiver's language at draw time), §6.1 (messages stay as they were only until their next redraw), §4.1 (display text composed on read)
- What: keep_notice() stores the already-composed notice string in rt.mem.notices (runtime.py:58-60) and returns that stored string on any redraw that passes notice=None (for example when another member's change redraws the page through show_list). The string is composed in the tapper's language when the tap happens (for example handlers.py:322 COPY.t(lang, 'line.thanks_recorded')). After the member switches to Ukrainian, the next redraw with no new notice still shows the old English line until that member taps the page again (a tap clears it, handlers.py:146). A Ukrainian member can therefore see an English notice on a Ukrainian page. Only the stored text is wrong; no crash, no data loss. Severity is low because it needs a notice set in English, a language switch, and a redraw by someone else's change before any tap.
- Repro: Unit probe: keep_notice(rt, page, line(Language.en,'stale_button')) then keep_notice(rt, page, None) returns the English text. Expected the Ukrainian text after a language switch. Probe at tests/e2e/qa6/lang-stale-callbacks/test_qa6_lang_stale_callbacks_1.py (run: uv run pytest -q -x -s tests/e2e/qa6/lang-stale-callbacks/test_qa6_lang_stale_callbacks_1.py).
- Evidence: REDRAW NOTICE: That button is out of date. | uk: Ця кнопка застаріла.  /  AssertionError: assert 'That button is out of date.' == 'Ця кнопка застаріла.'
- Scratch test: tests/e2e/qa6/lang-stale-callbacks/test_qa6_lang_stale_callbacks_1.py
- Verifier (severity low): keep_notice stores composed text, so a redraw without a new notice can show the old language after a language switch. i18n.md §3 requires text drawn in the receiver's language at draw time. It needs a rare sequence and the text is transient.
- Suggested fix: Store a (catalog key, params) pair in mem.notices instead of the string. Compose it with the current language in keep_notice at draw time. Or drop stored notices when the member's language changes.

### lang-cadence-uk-1: Latin Q1/Q2 labels on cadence questions in a Ukrainian care message
- Where: `src/plantnurse/bot/nudges/render.py`:599
- What: When a care message carries two or more cadence questions, QuestionShown gets the label f"Q{i}" and it is put in the question line and in the button labels (question_rows adds the same lead, "Q1 Залишити"). For a Ukrainian member this leaves a Latin token in the text. The Latin-letter sweep (latin_offenders) flags it, and neither i18n.md nor nudges.md mentions a Q-label allowance (the allow-list is names, wall codes A-D, units and model ids). Taste-level, so low; the Lead decides whether a Ukrainian label such as a number or a word is wanted.
- Repro: Ukrainian member (Language.uk for alex and anna), rotate and clean_leaves both lapsed on the same plant, run_day until a care message carries 2 cadence_questions, then latin_offenders(sent_to(h, anna)).
- Evidence: latin_offenders returned {'Q': '🌿 Догляд за рослинами ... 1. 👆 Monstera — спершу перевірити ґрунт ... 2. 🔍 Monstera — оглянути на шкідників ...'}; the assertion 'Latin leftovers in Ukrainian' failed. Probe: tests/e2e/qa6/lang-cadence-uk/test_qa6_lang_cadence_uk_2.py (fails on the current code).
- Scratch test: tests/e2e/qa6/lang-cadence-uk/test_qa6_lang_cadence_uk_2.py
- Verifier (severity low): The 'Q1' and 'Q2' labels are Latin tokens in Ukrainian text and buttons. They are not on the i18n.md §3 rule 3 allow-list (names, units, OK) and the Latin sweep flags them.
- Suggested fix: Use a plain digit label such as '1.' or a Ukrainian word like 'Питання 1'. Alternatively use language-neutral emoji numerals for the cadence question labels in both languages.

### more-list-1: More list stays open after its plant is purged, showing a 'More for this plant' header with no items and only Back
- Where: `src/plantnurse/bot/nudges/render.py`:913
- Contract: docs/contracts/nudges.md section 3 rule 10 (items of a purged plant are left out when rendering) and rule 11 (the list is rendered with current state)
- What: more_view() builds the list from the frozen care-message content and drops each item whose occurrence or plant is gone (unit_shown returns None). When every item is gone it still renders the title with the fallback name 'this plant' and a Back button, so a user who had the list open sees an empty, dead-end list. The stale 'Undone.' notice from an earlier undo also stays above it. Nothing in the contract asks for the header to remain when no item is left. Impact is confusing text, not data loss.
- Repro: Run test_qa6_more_list_2 (scratch): open More for Monstera with 3 items behind it, archive and purge the plant via h.services.inventory, advance the clock 30 s and settle. The page then reads 'Undone. / More for this plant' with only a Back button.
- Evidence: AFTER PURGE Undone.\n\n📋 <b>More for this plant</b>\nBTN4 ['← Back']
- Scratch test: tests/e2e/qa6/more-list/test_qa6_more_list_2.py
- Verifier (severity low): Code shows more_view renders the title and Back when every item is dropped. Edge case after purge; text-only impact. I did not rerun the scratch test.
- Suggested fix: In nudges/render.py more_view, when no item survives, return the care message's normal view (or refresh the parent screen) instead of an empty titled list. Drop the stale notice.


## Rules
- Every finding gets a regression test in your own tests folder that fails before your fix and passes after. The scratch tests under `tests/e2e/qa6/` are evidence only: read them, do not edit or rely on them (they are deleted after this round). If a regression can only be shown through the e2e harness, say so under Requests and name the scratch test.
- If you judge a finding wrong after reading the code and contracts, do not change code for it: say why under Deviations, citing the contract.
- English output stays as it is except where the finding is about wrong English. Ukrainian texts follow `i18n.md` §7; the apostrophe is ʼ.
- Existing tests: change an assertion only when the finding shows the asserted behaviour is the defect; list each such change under Deviations.
- Run `uv run ruff check` and `uv run ruff format` on the files you changed only (never `--fix` over the whole of `src/plantnurse/bot`: three other agents edit other bot sub-packages now), `uv run mypy src/plantnurse/bot tests/bot`, and `uv run pytest -q tests/bot/nudges` plus any other bot test file your change touches. The Chief runs the whole bot suite afterwards.
- Finish with the dev report format from CLAUDE.md.

# Q7-ai: QA round 7 fixes

Confirmed findings from the 500-agent QA round (2026-12-16). Each was reproduced or shown in the code by a verifier. Fix each at its root, in the narrowest place that is correct.

## You own
- `src/plantnurse/ai/**`
- `tests/ai/**`

## Read
`CLAUDE.md`, the contracts each finding names, `docs/contracts/i18n.md` for any text change.

## Findings
### lang_cost_state-2: Cache-read warning counts failed calls with zero tokens, unlike the chat invariant
- Where: `src/plantnurse/ai/ledger_queries.py`:201
- Contract: ai-routes.md section 7 LedgerQueries rule 3 (flagged iff calls >= 20 and measured_ratio < expected_min) and section 8 rule 1 (an unavailable or date_guard call still writes a row with zero tokens); section 12 ai.cache_watch
- What: cache_reads() aggregates every row of the month with no error filter, so calls that never reached the model (error_kind 'unavailable', 'date_guard', 'rejected', refused) count as calls with prompt_tokens 0 and read_ratio 0.0. cache_warnings() then flags a route such as daily_decision once 20 such rows exist in the month. ai/cache_watch.py check_ratios (lines 206-225) writes the per-month marker cache_warning:<month>:<route> on that flag, so the false warning is logged once and kept for the month. The chat invariant in the same package (check_chat_turn) filters error_kind IS NULL, so the two checks disagree on what a call is.
- Repro: Static: during a Claude outage, record 20 daily_decision rows with error_kind='unavailable' and zero tokens (ai/ledger.py record_call writes one row per failed call per section 8 rule 1). Then cache_warnings(month) returns flagged=True for daily_decision with measured_ratio 0.0, and the admin Stats screen (bot/insights/stats.py lines 133-144) shows the 'only 0.0% of input was read from cache' warning. Not run as a test.
- Evidence: ledger_queries.py:201-210 cache_reads loops over _month_rows(month) with groups[row.route].add(row) and no error_kind filter; ledger_queries.py:322-340 cache_warnings uses those calls as the flag count; cache_watch.py:221 'if row.error_kind.is_(None)' appears only in check_chat_turn (lines ~120-130).
- Scratch test: none
- Verifier (severity low): cache_reads counts every ledger row, including unavailable, date_guard and rejected rows with zero tokens. During an outage of 20 or more calls in a month, cache_warnings flags daily_decision at a ratio of 0.0. The admin Stats screen then shows a false cache warning, and cache_watch stores the monthly marker. check_chat_turn already filters error_kind IS NULL, so the two checks disagree.
- Suggested fix: In cache_reads, count and sum only rows with error_kind IS NULL (or at least skip rows with no attempts) for the read-ratio calls and the flag. Keep spend totals unchanged. Add a ledger-queries test: 20 unavailable rows are not flagged.

### weekly_review_state-1: Batch whose retrieve keeps failing is never cancelled, so it blocks every later weekly batch for good
- Where: `src/plantnurse/ai/review.py`
- Contract: docs/contracts/ai-routes.md section 11.4: a batch still not ended 24 hours after creation is cancelled and its items retried directly once
- What: In WeeklyReviewer.collect(), the 24-hour cancel branch is reachable only when gateway.batch_ended() returns False. If batch_ended() raises an AIError (retrieve fails: transient, or a permanent error such as a 404 for a batch ID the API no longer knows), the except AIError clause returns at once. The batch stays in package_state under BATCH_KEY, is never cancelled and never cleared, and its items are never retried. _submit() then refuses every later run (it logs 'weekly review batch still open; none created' whenever _load() is not None), so no later weekly batch is created. The state survives a restart, so the block is permanent. Impact is latent today because WEEKLY_REVIEW_MODE is 'direct'; it becomes a silent stop of all weekly reviews as soon as batch mode is switched on.
- Repro: tests/e2e/qa7/weekly_review_state/test_qa7_weekly_review_state_1.py: save an open batch with created_at = now, make gateway.batch_ended raise AIUnavailable, advance the clock 1, 2 and 30 days, calling reviewer.collect() each time, then assert the cancel was called and the state cleared.
- Evidence: Test result: AssertionError: assert [] == ['msgbatch_stuck'] (right contains one more item). Captured log: three times 'WARNING plantnurse.ai.review:review.py:165 weekly review batch not read'. Cancel was never called and _load() stayed non-None after 30 days.
- Scratch test: tests/e2e/qa7/weekly_review_state/test_qa7_weekly_review_state_1.py
- Verifier (severity low): collect() puts batch_ended() inside try/except AIError: return, so the 24 h cancel branch is unreachable while retrieve keeps failing. _submit then refuses new batches. Latent: mode is direct by default.
- Suggested fix: Check the age before or independent of the retrieve result. If now - created_at >= BATCH_MAX_AGE, cancel (ignore AIError from cancel), retry the items directly and clear, even when batch_ended raised.

### photo_compare_inputs-1: Photo comparison sheet overflows the 4096-unit Telegram limit with long model text and sticks on "Working on it…" with no Retake button
- Where: `src/plantnurse/ai/schemas/decisions.py`:86
- Contract: docs/contracts/ai-routes.md PhotoComparison rule 7 and §3 rule 3 (caps); docs/contracts/bot-framework.md (Telegram 4,096 UTF-16 per message); docs/contracts/i18n.md §5 (photo_compare evidence and retake hint are model-written)
- What: clamp_compare() only fixes inconclusive_reason; CompareOutput.evidence and retake_hint are passed through with no length cap, and the caps list in ai-routes.md §3 gives no cap for them. The nudge sheet (bot/nudges/sheets.py ~lines 326-337) appends the evidence and the hint as-is after the page text. When the two together push the message past 4096 UTF-16 units, the sheet redraw fails: the sheet stays on the working line "Working on it…", the Retake button (only added in the inconclusive/failed/first branch) is never drawn, and the user has no way forward on that page. Binary search in the scratch test: evidence and hint of 1,500 characters each render fine (rendered text 3,179 units); 2,000 each leaves the sheet stuck on "Working on it…" with only "← Back to the list". The same applies to any outcome, since evidence is always shown. Note that the photo itself is saved and the comparison recorded before the redraw, so only the display breaks.
- Repro: Run the scratch test with environment QA7_N=2000 QA7_E=2000 (the test reads these two variables, so it needs them set): uv run pytest -q -x tests/e2e/qa7/photo_compare_inputs/test_qa7_photo_compare_inputs_1.py. Flow: Alex (admin) opens the Monstera photo_request, taps Send photo, sends a first photo (outcome first, no API call), taps Retake, scripts photo_compare to answer inconclusive with evidence and retake_hint of 2,000 characters, then sends a second photo. Result: the sheet text ends with "Working on it…", buttons are only "← Back to the list". With 1500/1500 the same flow shows the retake hint and the Retake button.
- Evidence: FINAL '📷 <b>Monstera</b> · Send a photo\n✅ You did this at 08:00.\n\nWorking on it…'  /  LEN 67 LONGEST 418  /  BTN ['← Back to the list']   (2000/2000 run). With 1500/1500: LEN 3179, and the page shows the hint text. Earlier unit run with about 3,500 characters each showed the same stuck state.
- Scratch test: tests/e2e/qa7/photo_compare_inputs/test_qa7_photo_compare_inputs_1.py
- Verifier (severity low): Code shows evidence and retake_hint are appended uncapped (sheets.py ~331-337), and clamp_compare caps neither. Over 4096 units the redraw fails and Retake is lost. Needs about 2,000 characters in each field, which a real model reply will not produce, so the impact is small.
- Suggested fix: Cap evidence and retake_hint in clamp_compare (for example 600 characters, cut at a word with an ellipsis) using the Clamps helper. Optionally make the sheet fall back to a short text plus the Retake button when the render is too long.

### species_knowledge_timing-1: Trademark and numero signs turn into letters in the species key, so the genus seed row is skipped
- Where: `src/plantnurse/ai/species.py`
- Contract: docs/contracts/ai-routes.md, Protocol SpeciesKnowledge, rules 1, 2, 6 (keys are the name's letters; seed check for every generated profile)
- What: normalise() runs NFKD per character and keeps the first ASCII component. Compatibility symbols whose decomposition starts with ASCII are therefore turned into letters: U+2122 (TM) becomes 'TM', U+2116 (No) becomes 'No'. 'Monstera™ deliciosa' keys to 'monsteratm deliciosa'; profile_key gives 'monsteratm', which has no seed row. The seed check (toxicity raised to seed, watering and light differs) is then never applied, so a model answer milder than the seed's 'toxic' for cats and dogs is stored unflagged. The same plant without the mark keys to 'monstera' and gets the seed. The brand mark is common on plant labels.
- Repro: uv run pytest -q tests/e2e/qa7/species_knowledge_timing/test_qa7_species_knowledge_timing_1.py -k trademark
- Evidence: AssertionError: assert 'pothostm marble' == 'pothos marble'. Direct check: normalise('Monstera™ deliciosa') -> 'monsteratm deliciosa', profile_key 'monsteratm', row_for -> None; normalise('Monstera deliciosa') -> 'monstera deliciosa', row monstera, toxicity_cats toxic.
- Scratch test: tests/e2e/qa7/species_knowledge_timing/test_qa7_species_knowledge_timing_1.py
- Verifier (severity low): _fold_char NFKD-decomposes the symbol and keeps the ASCII part: TM becomes 'tm' and No becomes 'no'. 'Monstera™ deliciosa' then keys to 'monsteratm deliciosa', and the seed row is missed. Needs a person to type the mark.
- Suggested fix: In _fold_char, fold only letter characters: if unicodedata.category(ch) is not a letter (Lu, Ll, Lo, Lm) or ch is a compatibility symbol (category So), return a space. Alternatively strip U+2122, U+00AE, U+00A9 and U+2116 before folding.

### species_knowledge_ukrainian-1: Ukrainian guillemets «» are not treated as cultivar quotes, so the cultivar name leaks into the species key
- Where: `src/plantnurse/ai/species.py`:45
- Contract: docs/contracts/ai-routes.md SpeciesKnowledge rule 1 (normalise removes quoted cultivar names); domain.md §1 SpeciesKey
- What: _QUOTED only matches ' " ` ´ ‘ ’ “ ”. Ukrainian typography quotes cultivars with «». Those characters are not removed, so the cultivar word becomes the species epithet. Consequences: a Ukrainian member's typed name gets a different species_key than the same name typed with ASCII quotes, synonyms miss, and for a genus whose seed says care_differs_by_species (dracaena, begonia), profile_key keeps the epithet, so a separate unseeded, unreviewed profile is generated per cultivar (extra API call, no seed check). Probe: normalise('Монстера «Таї»') -> 'монстера таї'; normalise('Ficus «Audrey»') -> 'ficus audrey'; normalise("Ficus 'Audrey'") -> 'ficus'.
- Repro: uv run pytest -q tests/e2e/qa7/species_knowledge_ukrainian/test_qa7_species_knowledge_ukrainian_1.py
- Evidence: FAILED test_guillemet_cultivar_is_dropped_monstera: AssertionError: assert 'монстера таї' == 'монстера'; FAILED test_guillemet_cultivar_is_dropped_latin: assert 'ficus audrey' == 'ficus'; FAILED test_guillemet_cultivar_with_ukrainian_word: assert 'кактус зелений' == 'кактус'. 3 of 4 probe tests fail.
- Scratch test: tests/e2e/qa7/species_knowledge_ukrainian/test_qa7_species_knowledge_ukrainian_1.py
- Verifier (severity medium): _QUOTED in ai/species.py lacks guillemets and low-9 quotes. Contract rule 1 removes quoted cultivar names. A Ukrainian member's quoted cultivar becomes the epithet and gives a different key.
- Suggested fix: Add «, », „ (and optionally ‚, ‹, ›) to the _QUOTED character class. Treat « as an opener and » as its closer, or keep one symmetric set. Add a test for «Таї».

### species_knowledge_ukrainian-2: A key cut at 64 characters keeps a trailing space, so it is not equal to its own normalisation
- Where: `src/plantnurse/ai/species.py`:60
- Contract: docs/contracts/domain.md §1 SpeciesKey (equal to its own normalisation, no trailing space); ai-routes.md SpeciesKnowledge rule 1
- What: normalise ends with f"{genus} {epithet}".strip()[:64].rstrip("-"). The [:64] slice runs after strip(), so when character 64 is a space the result ends with a space. The key is then not equal to normalise(key). Needs a first token of about 63 letters, so reach is narrow (typed names are capped at 80 by NAME_MAX).
- Repro: uv run pytest -q tests/e2e/qa7/species_knowledge_ukrainian/test_qa7_species_knowledge_ukrainian_2.py
- Evidence: normalise('Ж'*63 + ' абв') -> 'жжж... ' (64 chars, trailing space). FAILED: assert key == key.strip(). Fix would be strip() after the slice.
- Scratch test: tests/e2e/qa7/species_knowledge_ukrainian/test_qa7_species_knowledge_ukrainian_2.py
- Verifier (severity low): normalise returns f"{tokens[0]} {epithet}".strip()[:64].rstrip("-"). With a 63-letter genus the cut leaves a trailing space. The key is not its own normalisation, which breaks the domain.md SpeciesKey rule. Narrow reach.
- Suggested fix: Change the return to f"{tokens[0]} {epithet}".strip()[:64].rstrip("- ").

### lang_summaries_timing-1: Parked session is folded into the summary with a later session's date
- Where: `src/plantnurse/ai/summarise.py`:50
- Contract: docs/contracts/ai-routes.md section 9 rule 3 (parked sessions) and section 4 (summarise input: 'the household-local date of the session'); docs/contracts/i18n.md section 5 rule 1 is not violated
- What: Summariser.fold() writes one SESSION DATE for the whole fold, taken from conv.last_activity_at. When a stale session's summary fails in the turn path (ChatService._live -> _end -> close fails -> park), the session moves to `pending` and keeps its old turns. The member's next message starts a new session, and that turn sets last_activity_at to today. When the new session later ends, close(live=True) folds the parked session together with it and stamps every turn with the new session's date. The summarise model is told that 'I watered it yesterday' was said on the later day, so any care_entry proposal it extracts gets happened_on one day too late, and that proposal is offered to the member as a suggestion. Fix direction: one date per session, or the date of the earliest pending session, passed per turn.
- Repro: Scratch test tests/e2e/qa7/lang_summaries_timing/test_qa7_lang_summaries_timing_1.py: monstera chat turn 'I watered it yesterday' on day 1; clock +35 min with h.ai.unavailable() and turn 'Still there?' (parks S1); h.ai.available(); clock to day 2; turn 'Second day question'; advance_by 41 min. The summarise request that carries S1's text has SESSION DATE 2026-12-02, while S1 was 2026-12-01.
- Evidence: uv run pytest -q -x tests/e2e/qa7/lang_summaries_timing/test_qa7_lang_summaries_timing_1.py -s
FOLD ['SESSION DATE: 2026-12-02'] True
DATES ['2026-12-02'] expected 2026-12-01 watered in fold: True
E  AssertionError: S1 turns folded with SESSION DATE ['2026-12-02'], S1 was 2026-12-01
E  At index 0 diff: '2026-12-02' != '2026-12-01'
1 failed. Code: summarise.py fold() 'on = (conv.last_activity_at or self._clock.now())...' and chat.py _live/_end/park, and the idle job chat.py close_idle_sessions 'if stale: close(latest)' which folds pending with live.
- Scratch test: tests/e2e/qa7/lang_summaries_timing/test_qa7_lang_summaries_timing_1.py
- Verifier (severity medium): fold() stamps one SESSION DATE from conv.last_activity_at for all folded sessions. A parked earlier session is folded with the later session's date. The summarise model then reads 'yesterday' relative to the wrong day, and care suggestions come out a day late. I reran the scratch test and it still fails.
- Suggested fix: Give each session its own date, for example from its first or last message timestamp. Emit a 'SESSION DATE' line before each session's turns in fold(), or stamp each turn line with its local date.

### lang_summaries_inputs-1: Pending chat session summarised with the date of the newer live session
- Where: `src/plantnurse/ai/summarise.py`:73
- Contract: ai-routes.md Chat rule 12 (summaries fold ended sessions; care_entry happened_on is worked out from the session date); ai-routes.md Chat rule 3 (a stale session not yet summarised is summarised first)
- What: fold() sets SESSION DATE from conv.last_activity_at (line ~73: on = (conv.last_activity_at or now)...). That field belongs to the conversation, not to the session being folded. The idle job (chat.py close_idle_sessions, the elif branch 'elif latest.pending: close(latest, live=False)') retries a parked failed session while a newer live session exists. Any new turn saves last_activity_at = now (chat.py ~line 291 save_state(..., last_activity_at=self._clock.now())). So a session that failed to summarise on Monday, followed by a member message on Tuesday that starts a new session, is folded on Wednesday with SESSION DATE = Tuesday. The model resolves 'yesterday' or 'on Monday' in that session against the wrong day, so a care_entry proposal can carry a wrong happened_on, which is stored as a pending suggestion (write_summary) and offered to the member.
- Repro: 1) Make the summarise route fail (outage) for a member's session that goes idle on day 1 (park moves it to pending). 2) On day 2 the member sends a message: a new live session starts and save_state sets last_activity_at to day 2. 3) Restore the service; the next close_idle_sessions run calls close(live=False) for the pending session. 4) Inspect the summarise input: 'SESSION DATE' is day 2, not day 1. A harness or unit probe on Summariser.fold with a conv whose pending session dates differ from last_activity_at shows the wrong date in the input_text.
- Evidence: summarise.py fold(): 'on = (conv.last_activity_at or self._clock.now()).astimezone(zone).date()' and f"SESSION DATE: {on.isoformat()}". chat.py close_idle_sessions: 'elif latest.pending: await self._summariser.close(latest, live=False)'. chat.py _run success path: 'await self._conversations.save_state(conv.id, session_id=snapshot.id, state=state, last_activity_at=self._clock.now())'. Not run as a test: the window needs a failed summary followed by a new turn, which I did not build in the harness within budget.
- Scratch test: none
- Verifier (severity low): fold() uses conv.last_activity_at, a conversation field. A parked pending session retried after a newer live session started gets the newer date as SESSION DATE. Code plainly shows it.
- Suggested fix: Store the session's own last-activity date in the pending entry (or snapshot) when parking, and have fold use the date of the oldest/last session being folded, not conv.last_activity_at.

### lang_translate_job_timing-1: Outage during retry-alone costs a try; three outages retire a good text for good
- Where: `src/plantnurse/ai/translations.py`
- Contract: docs/contracts/i18n.md §5 rule 3 (a batch is tried at most 3 times; cap of 3 tries) and the code's own _outage contract (an outage costs no try)
- What: In _translate_batch the retry-alone path calls self._count_try([row.id]) BEFORE self._call. If that alone call raises AIUnavailable (a non-timeout outage), _outage() only counts a try for APITimeoutError and returns False, so the pre-counted try is never refunded. An outage therefore costs a try. After 3 such outages the row has attempts=3, queued() drops it, and the text stays English until the next GLOSSARY_VERSION, though no model ever answered it. The batch-level outage path does not have this problem because it counts nothing before the call.
- Repro: Scratch test tests/e2e/qa7/lang_translate_job_timing/test_qa7_lang_translate_job_timing_1.py::test_qa7_outage_during_retry_alone_costs_no_try. Script run 1: batch answer(GOOD_WATER, BAD_MIST), then unavailable() for the alone retry. Runs 2 and 3: answer(BAD_MIST), then unavailable(). Each run ends with report.stopped True. Then assert attempts of MIST == 0.
- Evidence: FAILED: assert 3 == 0 (attempts of the MIST row after three outages). Single-run debug showed JobReport(calls=2, translated=1, failed=0, stopped=True) with attempts MIST=1 after one outage, confirming the pre-count is kept.
- Scratch test: tests/e2e/qa7/lang_translate_job_timing/test_qa7_lang_translate_job_timing_1.py
- Verifier (severity low): _translate_batch counts a try before the retry-alone call. If that call raises, _outage counts nothing (non-timeout), so the try is not refunded. This contradicts _outage's own docstring that an outage costs no try. Three such runs retire a good text. It needs a batch item that fails checks first, so it is rare.
- Suggested fix: Count the try after the alone call returns (success finish with tries=0 already; on failure the failed=True branch sets MAX_TRIES). Move the _count_try([row.id]) to after the call, or in the AIError branch skip it; on timeout _outage already counts one.

### lang_translate_job_contract-1: Outage on the retry-alone call costs a try; three outages retire a text to failed
- Where: `src/plantnurse/ai/translations.py`:318
- Contract: i18n.md section 5 rule 3 (a batch is tried at most 3 times) and ai-routes.md section 12 row ai.translate ('an outage ends the run without counting a try')
- What: In _translate_batch, the retry-alone loop calls _count_try([row.id]) BEFORE calling _call(). If that alone call then raises a non-timeout AIError (an outage, e.g. AIUnavailable from a connection drop or 5xx), _outage() counts nothing more, but the pre-count already burned a try for an item that never got an answer. Each run where an item fails its checks in a batch and its retry hits an outage adds one try; after three such runs queued() no longer returns the row, and it stays English permanently (until a glossary bump), although no model ever answered for it. The same pre-count also makes a timed-out alone call count two tries (pre-count plus _outage), which is a smaller double count.
- Repro: tests/e2e/qa7/lang_translate_job_contract/test_qa7_lang_translate_job_contract_1.py: queue WATER and MIST; script a batch answer with a bad MIST (tags and numbers dropped) and then unavailable() for the retry. run_job() stops, and the MIST row has attempts=1 where 0 is expected. The second test repeats the outage pattern for three runs and finds queued(UK) empty, where the text should still be queued.
- Evidence: test 1: AssertionError: assert [('Полийте сь...1), (None, 1)] == [('Полийте сь...1), (None, 0)] / At index 1 diff: (None, 1) != (None, 0). test 2: AssertionError: assert [] == ['Mist the <b>leaves</b> twice (about 2.5 ml).'] / Right contains one more item. Code: translations.py lines ~311-320: 'await self._count_try([row.id])' precedes 'alone = await self._call([row.source], report)'; the except branch calls _outage, which only counts for timeouts.
- Scratch test: tests/e2e/qa7/lang_translate_job_contract/test_qa7_lang_translate_job_contract_1.py
- Verifier (severity low): _translate_batch calls _count_try([row.id]) before the alone retry; _outage then refunds nothing, so an outage on the retry still costs a try. ai-routes.md section 12 says an outage counts no try. Three such runs retire the text to English.
- Suggested fix: Count the try only after the alone call returns (success needs none, a failed check counts it via the existing failed=True path), or count before and uncount in _outage for non-timeout errors. Avoid the double count on timeout.


## Also
lang_translate_job_timing-1 and lang_translate_job_contract-1 are one defect; so are lang_summaries_timing-1 and lang_summaries_inputs-1. For photo_compare_inputs-1, clamp `evidence` and `retake_hint` in `clamp_compare`; another agent makes the bot sheet fit the message limit.

## Rules
- Every finding gets a regression test in your own tests folder that fails before your fix and passes after. The scratch tests under `tests/e2e/qa7/` are evidence only: read them, do not edit or rely on them (they are deleted after this round). If a regression can only be shown through the e2e harness, say so under Requests and name the scratch test.
- If you judge a finding wrong after reading the code and contracts, do not change code for it: say why under Deviations, citing the contract.
- English output stays as it is except where the finding is about wrong English. Ukrainian texts follow `i18n.md` §7; the apostrophe is ʼ.
- Existing tests: change an assertion only when the finding shows the asserted behaviour is the defect; list each such change under Deviations.
- Run `make check-scope PKG=ai`.
- Finish with the dev report format from CLAUDE.md.

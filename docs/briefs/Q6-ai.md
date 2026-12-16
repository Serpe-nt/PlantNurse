# Q6-ai: QA round 6 fixes

Confirmed findings from the 100-agent QA round (2026-12-16). Each was reproduced by a verifier. Fix each at its root, in the narrowest place that is correct.

## You own
- `src/plantnurse/ai/**`
- `tests/ai/**`

## Read
`CLAUDE.md`, the contracts each finding names, `docs/contracts/i18n.md` for any text change.

## Findings
### species-knowledge-1: ASCII apostrophe inside a Ukrainian word splits the species key into two tokens
- Where: `src/plantnurse/ai/species.py`:25
- Contract: docs/contracts/ai-routes.md SpeciesKnowledge rule 1 (Keys); docs/contracts/domain.md section 1 (SpeciesKey: genus, or genus plus epithet, single spaces)
- What: _TOKEN = [^\W\d_]+(?:-[^\W\d_]+)*, so the ASCII apostrophe (U+0027), which people type for Ukrainian ' in words like Сансев'єрія, м'ясна, в'язкий, is a word break. normalise() then takes the second half as the species epithet, giving the key 'сансев єрія'. resolve() returns that key, the intake stores it on the plant, and pregenerate_profile calls get_or_create('сансев єрія'), which spends an API call on a non-existent species and stores a profile under that key. A bogus key is a contract violation: the key is supposed to be genus plus epithet from the name.
- Repro: uv run pytest -q tests/e2e/qa6/species-knowledge/test_qa6_species_knowledge_1.py::test_ascii_apostrophe_inside_ukrainian_word_keeps_one_token
- Evidence: AssertionError: 'сансев єрія' / assert ' ' not in 'сансев єрія'
- Scratch test: tests/e2e/qa6/species-knowledge/test_qa6_species_knowledge_1.py
- Verifier (severity low): _TOKEN splits at U+0027, so Ukrainian words with a typed ASCII apostrophe become two tokens and the key gets a bogus epithet; a profile is generated for it.
- Suggested fix: Before tokenising, delete or fold letter-adjacent apostrophes (U+0027, U+2019, U+02BC) inside words, then keep the existing quote-stripping for real quote pairs; or allow them inside _TOKEN.

### species-knowledge-2: Two ASCII apostrophes in one name delete the words between them
- Where: `src/plantnurse/ai/species.py`:21
- Contract: docs/contracts/ai-routes.md SpeciesKnowledge rule 1 (quoted cultivar names are removed; nothing else)
- What: _QUOTED = ['"`´‘’“”].*? pairs any two apostrophes as a quoted cultivar, so everything between them is deleted. In 'Сансев'єрія м'ясна' the span from the first ' to the second ' is removed, leaving 'сансев' + 'ясна'. A typed Ukrainian name with two apostrophes therefore resolves to a wrong key, and the bogus profile is generated for it. Only text in real quote pairs should be cut, and a letter-adjacent apostrophe is not a quote.
- Repro: uv run pytest -q tests/e2e/qa6/species-knowledge/test_qa6_species_knowledge_1.py::test_two_ascii_apostrophes_do_not_eat_the_name
- Evidence: AssertionError: 'сансев ясна' == 'сансев єрія' (normalise("Сансев'єрія м'ясна") returned 'сансев ясна', the first ' to the second ' span removed)
- Scratch test: tests/e2e/qa6/species-knowledge/test_qa6_species_knowledge_1.py
- Verifier (severity low): _QUOTED pairs any two apostrophes, so a name with two ASCII apostrophes inside words loses the span between them and gets a wrong species key.
- Suggested fix: Only treat an apostrophe or quote as an opening quote when it is not between two letters (use a lookbehind/lookahead for letter-adjacent U+0027 and U+2019), and treat letter-adjacent ones as part of the word.

### lang-summaries-1: Rolling summary is not forced into English when the turns are Ukrainian, so a summary can be written in Ukrainian (i18n.md 5 rule 1 broken)
- Where: `src/plantnurse/ai/summarise.py`:73
- Contract: docs/contracts/i18n.md section 5 rule 1 ("Rolling summaries stay English."); docs/contracts/ai-routes.md summarise route
- What: Summariser.fold adds the line "WRITE THE SUMMARY IN ENGLISH." only when Summariser._ukrainian(conv) is true, i.e. when the member's language setting is Ukrainian or the live snapshot says uk. The summarise prompt (src/plantnurse/ai/prompts/summarise_v1.md, Part 1) tells the model to write the summary "in the language the member used". So an English-setting member who types Ukrainian turns gets a request with no English instruction, and the model is free to write the rolling summary in Ukrainian. The same gap appears for a session parked to pending (conv.live is None after park) whose member has since switched back to English: _ukrainian is false, so again no English line. The rolling summary is later fenced into B/S for every future chat, so the wrong language persists. The English requirement should not depend on the member's setting, or the prompt should say English unconditionally.
- Repro: Scratch test: an English member (HELPER default) sends a Ukrainian message in a plant chat, then rig.idle() runs the summarise job. The summarise request body must contain the English instruction.
- Evidence: pytest -q -x tests/e2e/qa6/lang-summaries  ->  FAILED test_qa6_english_member_ukrainian_turns_summary_asked_in_english: assert 'WRITE THE SUMMARY IN ENGLISH.' in json.dumps(body). The body's Part 1 instruction reads "Write plain text, no markup, in the language the member used." and the request contains the Ukrainian turn fenced as <data label="member_turn">Як часто поливати папороть?</data>.
- Scratch test: tests/e2e/qa6/lang-summaries/test_qa6_lang_summaries_1.py
- Verifier (severity low): i18n.md 5 rule 1 says rolling summaries stay English, but the English line is added only when the member setting or live snapshot is Ukrainian; the prompt says write in the member's language, so an English-setting member typing Ukrainian can get a Ukrainian summary.
- Suggested fix: Always add 'WRITE THE SUMMARY IN ENGLISH.' in Summariser.fold (drop the _ukrainian condition), or change the prompt to say English and bump its version; update any pinned wire snapshot for summarise.

### lang-translate-job-1: A mid-batch outage throws away the good translations already paid for in that batch
- Where: `src/plantnurse/ai/translations.py`
- Contract: docs/contracts/i18n.md section 5 rules 3-4 and ai-routes.md section 12 (ai.translate: an outage ends the run without counting a try)
- What: In SqlTranslations._translate_batch, the loop over the batch result handles rows in order. When row k fails its per-item check, the code makes the retry-alone call. If that call raises an AIError (a non-timeout outage), the code does `return await self._outage(error, [row.id], report)`, which returns False. The loop ends there, so the rows after k that already came back valid from the batch call are never passed to _finish and are not stored. Their text is discarded, and the batch call's cost was already spent. The next run (120 s later) sends the same batch again, so the same paid-for items are re-sent while the outage lasts. Items before k are saved, so the result depends on where the bad item sits in the batch.
- Repro: Scratch test tests/e2e/qa6/lang-translate-job/test_qa6_lang_translate_job_1.py: queue [WATER, MIST] (WATER is 'Water it today.', MIST is the 2.5 ml sentence). Script the batch answer as (LONG, GOOD_MIST), so item 1 fails its check and item 2 is valid. Script the retry-alone call as unavailable(). Run job. MIST's row is left with text None, attempts 0. Expected GOOD_MIST to be stored.
- Evidence: uv run pytest -q -x -s tests/e2e/qa6/lang-translate-job/test_qa6_lang_translate_job_1.py -> STORED {'Water it today.': (None, 1), 'Mist the <b>leaves</b> twice (about 2.5 ml).': (None, 0)} CALLS 2 JobReport(calls=2, translated=0, failed=0, stopped=True); AssertionError: paid-for good translation was thrown away, assert None == 'Обприскайте <b>листя</b> двічі (приблизно 2,5 мл).'
- Scratch test: tests/e2e/qa6/lang-translate-job/test_qa6_lang_translate_job_1.py
- Verifier (severity low): In _translate_batch an outage in a retry-alone call returns early, so later valid items already returned by the batch call are not stored. No data lost, just paid translations re-sent next run (120 s).
- Suggested fix: Two-pass: first _finish every valid item in the batch result, then do the retry-alone calls for failing ones, stopping on outage.


## Rules
- Every finding gets a regression test in your own tests folder that fails before your fix and passes after. The scratch tests under `tests/e2e/qa6/` are evidence only: read them, do not edit or rely on them (they are deleted after this round). If a regression can only be shown through the e2e harness, say so under Requests and name the scratch test.
- If you judge a finding wrong after reading the code and contracts, do not change code for it: say why under Deviations, citing the contract.
- English output stays as it is except where the finding is about wrong English. Ukrainian texts follow `i18n.md` §7; the apostrophe is ʼ.
- Existing tests: change an assertion only when the finding shows the asserted behaviour is the defect; list each such change under Deviations.
- Run `make check-scope PKG=ai`.
- Finish with the dev report format from CLAUDE.md.

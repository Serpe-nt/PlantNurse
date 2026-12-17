# Q7-engine-guards: QA round 7 fixes

Confirmed findings from the 500-agent QA round (2026-12-16). Each was reproduced or shown in the code by a verifier. Fix each at its root, in the narrowest place that is correct.

## You own
- `src/plantnurse/engine/guards/**`
- `tests/engine/test_guards.py`
- `tests/engine/test_languages.py`
- `tests/engine/test_qa7_guards.py`

## Read
`CLAUDE.md`, the contracts each finding names, `docs/contracts/i18n.md` for any text change.

## Findings
### lang_engine_uk_inputs-2: Rain hold in Ukrainian nests parentheses: '(... был дощ (3 мм))'
- Where: `src/plantnurse/engine/guards/advice.py`:108
- Contract: i18n.md section 4 rule 1; hold.with_evidence format in src/plantnurse/engine/guards/copy.py
- What: When a rain hold has an amount, the evidence line from 'rain.amount' ends with its own parenthesis, and 'hold.with_evidence' wraps the whole evidence in another pair, so the bot shows a double-nested parenthesis in the hold line for every rain-blocked outdoor plant with a measured amount. The English form has one pair. Cosmetic, but it reads broken.
- Repro: uv run python tests/e2e/qa7/lang_engine_uk_inputs/probe_qa7_1.py (prints the composed string)
- Evidence: За останні 24 години був дощ: перед поливом перевірте. (За даними погоди, сьогодні о 10:00 був дощ (3 мм))
- Scratch test: tests/e2e/qa7/lang_engine_uk_inputs/probe_qa7_1.py
- Verifier (severity low): uk rain.amount ends in '({amount} мм)' and hold.with_evidence wraps the evidence in another pair, so the line shows nested parentheses. English has no inner pair.
- Suggested fix: Drop the inner parentheses in the uk rain.amount text, e.g. 'За даними погоди, {when} випало {amount} мм дощу' or '{when} був дощ, {amount} мм'.

### lang_engine_uk_contract-2: Rain evidence attached to unrelated check-first holds
- Where: `src/plantnurse/engine/guards/advice.py`:122
- Contract: engine.md section 1 (Hold.evidence supports Hold.reason; Evidence built in English per rule 2, same in both languages)
- What: In build_advice the evidence for a water hold is chosen as: blocker, else watering_blocks, else the last rain event whenever facts.rain is non-empty. That fallback applies to any verdict with a guard, including check_first.none and check_first.stale, whose reason has nothing to do with rain. A rain-exposed outdoor plant with no check yet therefore shows 'Check before any watering: no check yet.' with rain evidence attached. Same logic in both languages; it reads as a non-sequitur in Ukrainian too.
- Repro: Rain-exposed outdoor plant, rain inferred in last 24 h, no reading in the cycle, call guarded_advice: the hold evidence is the rain event. Not run as a test.
- Evidence: advice.py: 'elif facts.rain: why.append(wording.rain_evidence(facts.rain[-1], facts, lang))' sits after the blocker and watering_blocks branches with no check on verdict.guard. Not verified by a failing test.
- Scratch test: none
- Verifier (severity low): In build_advice the rain evidence is added in an elif after blocker and watering_blocks, for any verdict with a guard. check_first.none and check_first.stale are such verdicts. A rain-exposed plant with rain inferred and no reading shows 'check before watering: no check yet' with rain evidence.
- Suggested fix: Attach rain evidence only when verdict.guard == G_RAIN (use that test in place of 'elif facts.rain').

### lang_engine_uk_contract-1: Ukrainian estimate for a reservoir plant says 'ready for watering' while the task is a refill
- Where: `src/plantnurse/engine/guards/copy.py`
- Contract: i18n.md section 3 rule 3 and section 4; engine.md section 1 rule 2 (display text per reader, estimate wording)
- What: UK catalog key estimate.ready is 'імовірно, до {day} буде готово до поливу', used for every medium. For clay_pebbles_reservoir the estimated ready day is a refill day (the same plant's UK hold says 'доливати ще рано', i.e. refill). So the UK text tells a reservoir keeper that the plant is ready for watering, while the English reads neutrally 'probably ready by'. Mismatch of task word in the same card. Only the reservoir case is wrong; bark ('light and silvery' = ready to water) and soil are fine.
- Repro: Scratch test tests/e2e/qa7/lang_engine_uk_contract/test_qa7_lang_engine_uk_contract_3.py: pothos_reservoir, Anna uk, one fine reservoir check by Alex, then guarded_advice(lang=uk).
- Evidence: EN estimates: 'probably ready by Tue 1 Dec (estimate)'. UK hold: 'За останні 24 години води в резервуарі було достатньо: доливати ще рано. (Резервуар у нормі, сьогодні о 07:00 — Alex)'. UK estimates: 'імовірно, до вт, 1 груд. буде готово до поливу (орієнтовно)'.
- Scratch test: tests/e2e/qa7/lang_engine_uk_contract/test_qa7_lang_engine_uk_contract_3.py
- Verifier (severity low): The uk estimate.ready text says 'готово до поливу' for every medium. For a clay-pebbles reservoir plant the action is a refill, and the uk hold on the same card says 'доливати'. The English text is neutral, so only uk names the wrong task.
- Suggested fix: Pass the plant's medium to estimate_evidence and add a reservoir variant of the uk key, e.g. 'імовірно, до {day} буде пора доливати воду'. Alternatively make the uk text neutral: 'імовірно, до {day} буде готово'.

### lang_engine_uk_inputs-1: Ukrainian estimate line says 'to watering' for clay-pebbles reservoir plants, whose ready day is a refill day
- Where: `src/plantnurse/engine/guards/wording.py`:88
- Contract: i18n.md section 4 rule 1 (guarded_advice composes Evidence.summary in lang); engine.md section 7 (clay pebbles learn the refill interval from 'empty or low')
- What: estimate_evidence takes no medium, so every plant with an estimated ready day gets the same Ukrainian line from the 'estimate.ready' key in src/plantnurse/engine/guards/copy.py UK table: 'імовірно, до {day} буде готово до поливу'. For a clay_pebbles_reservoir plant the ready day is the refill day, and the same advice's verdicts say 'доливати воду' (refill), so the estimate line names the wrong action in Ukrainian. The English 'probably ready by {day}' is neutral and does not have this problem. Not reproducible through the harness because the demo reservoir plant has no ready day, so the probe calls the wording function directly.
- Repro: uv run pytest -q tests/e2e/qa7/lang_engine_uk_inputs/test_qa7_lang_engine_uk_inputs_1.py
- Evidence: AssertionError: імовірно, до вт, 5 січ. буде готово до поливу (орієнтовно). Same advice for a reservoir plant: COPY.t(uk,'verdict.check_first.none.refill') = 'Перш ніж доливати воду, потрібна перевірка: її ще не було.'
- Scratch test: tests/e2e/qa7/lang_engine_uk_inputs/test_qa7_lang_engine_uk_inputs_1.py
- Verifier (severity low): estimate.ready UK text is fixed 'до поливу' for every medium. Verdict keys are medium-specific (refill). English text is neutral. Wording wrong for clay-pebbles reservoir plants when a ready day exists.
- Suggested fix: Pass the medium/method to estimate_evidence and add 'estimate.ready.refill' in the UK table ('імовірно, до {day} буде пора доливати воду'), or make the UK line neutral ('імовірно, готово до {day}').

### estimator_ukrainian-1: Ukrainian plant card says an overdue estimated ready date will still come ("буде готово") and gives no past-date wording
- Where: `src/plantnurse/engine/guards/wording.py`:98
- Contract: engine.md section 236 (estimates marked as such, display-ready wording) and i18n.md section 7 (evidence composed on read in the member's language); care-rules.md estimate semantics
- What: The guard evidence line 'estimate.ready' is used unconditionally for any est.ready_on (wording.py:98). Its Ukrainian text is 'імовірно, до {day} буде готово до поливу' (copy.py:109), i.e. 'probably by {day} will be ready for watering'. When the watering is old and the estimated ready day is already past, the Ukrainian card tells the member that a past day is still in the future. The English text ('probably ready by {day}') has the same problem in weaker form. The fallback decision in engine/evaluation/decide.py:81 already has a separate 'ready <= today' branch, but the guard wording has none. Reproduced with a watering 30 days before the clock date: the Monstera card reads 'Імовірно, до ср, 11 лист. буде готово до поливу (орієнтовно).' on Tue 1 Dec, while the 'Далі' line already shows 'Спершу перевірити ґрунт · вт, 1 груд.'. The same past date is also shown as 'Probably ready by Wed 11 Nov (estimate)' in English.
- Repro: Anna set to Language.uk. world(e2e_factory, ['monstera','rosemary','pelargonium','fern']); water(h, h.alex, 'monstera', happened_at=now-30d); crawl(h, h.anna); inspect the Monstera plant card text.
- Evidence: UK card: '👆 Monstera · Перевірити ґрунт | Полито нд, 1 лист., о 06:00 — Alex. Імовірно, до ср, 11 лист. буде готово до поливу (орієнтовно).' Clock date is 2026-12-01. Plant card detail: '• імовірно, до ср, 11 лист. буде готово до поливу (орієнтовно)'. EN card: 'Probably ready by Wed 11 Nov (estimate).' Source: guards/copy.py:47 and :109, guards/wording.py:98, decide.py:81 (has the past branch, guards wording does not).
- Scratch test: tests/e2e/qa7/estimator_ukrainian/test_qa7_estimator_ukrainian_2.py
- Verifier (severity low): estimate_evidence uses the future-tense line even when ready_on <= today. decide.py fallback has a separate past branch, the guard wording has none. Ukrainian 'буде готово' with a past date is wrong tense; English 'probably ready by' past date is merely odd.
- Suggested fix: Give estimate_evidence the local date; when ready_on <= today use a separate key ('imовірно, вже готово до поливу (орієнтовно)' / 'probably ready now (estimate)') with no date.

### guards_contract-1: Reservoir plant in trouble or dormant is advised a standalone half feed, outside the refill exception
- Where: `src/plantnurse/engine/guards/rules.py`:201
- Contract: docs/contracts/care-rules.md section 4, rule 8: no feeding for stressed, critical or dormant plants, except (a) half-strength feeding for a nutrient deficiency diagnosis and (b) the dilute nutrients a reservoir plant gets with every refill. The exception (b) is tied to refills.
- What: feed_verdict returns FeedAdvice.half for every restricted clay-pebbles reservoir plant (stressed, critical or dormant), with no refill and no diagnosis. The feed advice then drives standalone feed chores: engine/care_windows/planner.py applies a feed chore when st.guards.feed is not held (around line 583 and the spring round at line 938), and withdraw_inapplicable (line 980) withdraws a feed only when it is held. So a critical or dormant reservoir plant keeps a separate feed task, which is feeding outside the one exception the contract allows for reservoirs (with every refill). The contract text does not clearly say that a half advice must still create a standalone task, so this is a contract-reading finding, not a certain bug.
- Repro: uv run pytest -q -x tests/e2e/qa7/guards_contract/test_qa7_guards_contract_1.py. feed_verdict(medium=clay_pebbles_reservoir, status=critical, dormant=False, diagnosis=None) returns half. The same holds for dormant=True with a healthy status. The planner's feed-applies check (planner.py ~583) reads only that the advice is not held.
- Evidence: tests/e2e/qa7/guards_contract/test_qa7_guards_contract_1.py::test_critical_reservoir_plant_is_not_advised_standalone_feed: AssertionError: assert <FeedAdvice.half: 'half'> is <FeedAdvice.held: 'held'>. rules.py:200-201: `if medium is GrowingMedium.clay_pebbles_reservoir: return FeedVerdict(FeedAdvice.half, None)  # the dilute nutrients with every refill`. The chore gate is planner.py ~583: `return due.month in st.feeding_months and st.guards.feed is not FeedAdvice.held`. The end-to-end chore creation was not run.
- Scratch test: tests/e2e/qa7/guards_contract/test_qa7_guards_contract_1.py
- Verifier (severity medium): feed_verdict gives half to every restricted reservoir plant. The planner's feed chore gate (planner.py _chore_applies line 583, withdraw 980) only checks 'not held', so a stressed, critical or dormant reservoir plant keeps a standalone feed chore. care-rules section 4 rule 8 allows reservoir nutrients only with every refill, so a standalone feed breaks the no-feeding rule. Reached by code reading; the end-to-end chore creation was not run.
- Suggested fix: Keep the half advice for the refill text, but for a restricted reservoir plant create no standalone feed chore and withdraw an open one. For example, make _chore_applies and the withdraw check treat a reservoir plant whose status is in TROUBLE_STATUSES or which is dormant as feed-held. Alternatively, return a separate flag from feed_verdict that says 'with refill only'.


## Also
lang_engine_uk_contract-1 and lang_engine_uk_inputs-1 are one defect. Another agent fixes `care_windows`, `evaluation` and `job_runner` in the engine at the same time.

## Rules
- Every finding gets a regression test in your own tests folder that fails before your fix and passes after. The scratch tests under `tests/e2e/qa7/` are evidence only: read them, do not edit or rely on them (they are deleted after this round). If a regression can only be shown through the e2e harness, say so under Requests and name the scratch test.
- If you judge a finding wrong after reading the code and contracts, do not change code for it: say why under Deviations, citing the contract.
- English output stays as it is except where the finding is about wrong English. Ukrainian texts follow `i18n.md` §7; the apostrophe is ʼ.
- Existing tests: change an assertion only when the finding shows the asserted behaviour is the defect; list each such change under Deviations.
- Run `uv run ruff check` and `uv run ruff format` on the files you changed, `uv run mypy src/plantnurse/engine tests/engine`, and `uv run pytest -q` on your own test files plus the engine tests your change touches. Another engine agent works at the same time, so a failure in their area is theirs; the Chief runs the whole engine suite afterwards.
- Finish with the dev report format from CLAUDE.md.

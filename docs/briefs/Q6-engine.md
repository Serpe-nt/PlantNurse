# Q6-engine: QA round 6 fixes

Confirmed findings from the 100-agent QA round (2026-12-16). Each was reproduced by a verifier. Fix each at its root, in the narrowest place that is correct.

## You own
- `src/plantnurse/engine/**`
- `tests/engine/**`

## Read
`CLAUDE.md`, the contracts each finding names, `docs/contracts/i18n.md` for any text change.

## Findings
### undo-1: Admin void of a watering after a re-evaluation leaves the plant with no watering task, while the guard says water now
- Where: `src/plantnurse/engine/care_windows/planner.py`
- Contract: docs/contracts/services.md Care undo/void rule 4 (void reopens the occurrence it completed); docs/contracts/care-rules.md section 9 rule 3 (undo reopens the occurrence) and section 10 decision row (a decision that applies creates its item)
- What: Watering is completed at 08:05 (care:5). The engine re-evaluates 40 minutes later; the new decision (id 5) is made after the watering and its guard advice is skip because of the 12-hour hold. The admin then voids care:5. The occurrence is reopened (open, due 2026-12-01, latest 2026-12-02), but the next reconcile supersedes it at the same moment (state superseded, resolved_at = void time). After the void, guarded_advice reports action water, next_on 2026-12-02, holds empty, so a watering is due. Yet no water or refill occurrence is open for the plant, even after another 31 minutes and a further reconcile. The plant's watering task has disappeared and nothing brings it back. The root cause in the planner was not traced; the symptom is reproduced end to end. The user-level undo (10-minute window) does not reach this path in the probe, because the re-evaluation comes after the collapse window. So this is an admin void after re-evaluation.
- Repro: uv run pytest -q -x tests/e2e/qa6/undo/test_qa6_undo_2.py -s. Steps: load demo monstera with a scripted water decision, seed cycles, advance to DAY2 08:05, complete the open water occurrence with TaskResponse.watered (override_stale=True), advance 40 minutes, reconcile, admin care.void on the care entry, reconcile again, open_for_plant shows no water/refill.
- Evidence: GUARD_BEFORE_VOID: action=skip, holds=(Hold(kind='water', reason='The last watering was less than 12 hours ago. (Watered today at 08:05 by Alex)')). GUARD_AFTER_VOID: action=water, next_on=2026-12-02, holds=(). VOID: undone=True reopened_occurrence_ids=(11,). OCC_AFTER_VOID: open 2026-12-01 2026-12-02. OCC_AFTER_RECONCILE: superseded. AFTER_RECON_NOW []; AFTER_31MIN_MORE []. AssertionError: [] has len 0, expected 1.
- Scratch test: tests/e2e/qa6/undo/test_qa6_undo_2.py
- Verifier (severity medium): Reproduced: I ran the scratch test, which fails. After the admin void the guard says water (next_on 2026-12-02, no holds), the occurrence is reopened, then reconcile supersedes it, and no water occurrence is open even 31 minutes later. This breaks services.md void rule 4 and care-rules section 9 rule 3. The decision was made after the watering and stored as a guard-held skip, so it is stale once the watering is voided.
- Suggested fix: Make a care void or undo of a water/refill entry mark decisions made after that entry as stale (re-queue the plant for evaluation), and in the planner's reconcile do not supersede an open occurrence because of a guard-made skip when guarded_advice now says water. Treat a decision whose guard hold depended on a voided entry as having no say, and create the occurrence from the guarded advice's next_on.

### estimator-1: Veto readings train the learned factor as if they were not-ready
- Where: `src/plantnurse/engine/estimator/model.py`:52
- Contract: engine.md section 7 rule 7 ("with none but a not-ready reading at or after the unlearned estimate"); care-rules.md section 1 rule 3 ("Not ready" means not_ready only); care-rules.md section 1 table and rule 4 (clay pebbles: "fine" is veto, never overwatering evidence; engine.md rule 7 says clay pebbles learn the refill interval from "empty or low" only)
- What: observation() counts any reading whose meaning is not ready, so a veto (wet soil or bark, or a reservoir 'fine') at or after the unlearned estimate is treated as a not-ready observation. That yields (days+1)/unlearned, which stretches the interval and pushes the estimated ready day later. Per contract only not_ready should count. A wet-soil or full-reservoir reading therefore lengthens the watering interval, which the contract forbids.
- Repro: Scratch test tests/e2e/qa6/estimator/test_qa6_estimator_1.py: one cycle starting day 0 with a single veto reading at day 9, unlearned estimate 8.0. observation() returns 1.25 instead of None, and learned_factor() returns 1.25 instead of 1.0.
- Evidence: AssertionError: assert 1.25 is None  (observation(c, 8.0) with meaning=<ReadingMeaning.veto>). Code: `late = [r for r in cycle.readings if r.meaning is not ReadingMeaning.ready and days(r.happened_at) >= unlearned_days]`.
- Scratch test: tests/e2e/qa6/estimator/test_qa6_estimator_1.py
- Verifier (severity medium): engine.md section 7 rule 7 counts only a not-ready reading for the learned factor. care-rules section 1 rule 3 defines not-ready as not_ready only, and rule 4 says a fine reservoir is never overwatering evidence. The code counts veto too, so wet-soil readings stretch the interval. The docstring repeats the error.
- Suggested fix: Change the filter to `r.meaning is ReadingMeaning.not_ready`. For clay pebbles, count only empty/low as ready. Fix the docstring and add a test with a veto reading alone returning None.

### decisions-2: Guard-held reason is cut to 140 characters without counting the clamp
- Where: `src/plantnurse/engine/evaluation/decide.py`:135
- Contract: docs/contracts/engine.md section 3 rule 4 (line ~299): clamps include 'reason <= 140 characters cut at a word with an ellipsis ... counting each clamp (in clamped_fields and in the monthly counter)'
- What: In build_decision, when a guard changed the action, the displayed reason is built as cut(why, REASON_MAX) at line 135 and no 'reason' clamp is recorded. Only the advisor/estimator branch (line 138-140) appends 'reason' to clamps. A long guard hold reason is therefore truncated silently: it is missing from clamped_fields and from the clamps_<YYYY-MM> counter, which the contract says count every clamp.
- Repro: Call build_decision with a proposal whose action is water and advice.holds containing a water hold with reason of 200 characters; the guard branch runs (line 131-136). The result's reason is 140 characters, but clamped_fields contains no 'reason'. Not run as a test (unit probe not written, low severity).
- Evidence: decide.py:135 'reason = cut(why, k.REASON_MAX)' with no clamps.append; decide.py:138-140 'reason = cut(proposal.reason, k.REASON_MAX); if reason != proposal.reason: clamps.append("reason")'.
- Scratch test: none
- Verifier (severity low): engine.md section 3 rule 4 says to count each clamp, including reason cut to 140 characters. The guard branch cuts the hold reason without recording the clamp, so clamped_fields and the monthly counter undercount. Plain from the code.
- Suggested fix: In the guard branch, `reason = cut(why, k.REASON_MAX)` then `if reason != why: clamps.append("reason")`.

### decisions-1: Input hash changes when only time passes: a weekly review's trend ages out after 14 days
- Where: `src/plantnurse/engine/evaluation/state.py`:76
- Contract: docs/contracts/engine.md section 2 'The input hash' (line 213): 'A plant whose inputs did not change has the same hash from one day to the next', and the removal list there does not include status_trend; section 8/section 3 selection (line 294): 'Unchanged plants with a future review date make no advisor call.'
- What: core_state reads Health.latest_review and sets status_trend to the review's trend only while the review is at most 14 days old (state.py line ~76-80, STATUS_TREND_MAX_AGE), else 'unclear'. The trend field is not in the engine.md hash exceptions (hours_ago, days_ago, days_since_watering, estimate.ready_on, humidity_need, local_date), so when the review ages past 14 days the plant's hash changes with no input change. The next morning run then treats the plant as changed: it makes a fresh advisor call and stores a new decision, and a carried decision made before is dropped. Cost and an unexplained re-decision for an unchanged plant.
- Repro: Scratch test tests/e2e/qa6/decisions/test_qa6_decisions_1.py: start_harness, health.record_review(SYSTEM, monstera, WeeklyReview(trend=improving,...)), h1 = engine.input_hash(monstera), h.clock.advance(15 days), h2 = engine.input_hash(monstera), assert h1 == h2. Control test_qa6_decisions_2.py (same without the review) passes, so the review aging is the cause.
- Evidence: Failing run: AssertionError: hash changed only because 15 days passed (status_trend aged out); '2205f740b271...' != 'f94451a7155b...'. Control without review: 1 passed.
- Scratch test: tests/e2e/qa6/decisions/test_qa6_decisions_1.py
- Verifier (severity low): engine.md line 186 says status_trend ages to unclear after 14 days, while the hash rule (line 213) removes only the listed time fields and says unchanged inputs keep the same hash. The two clash. The effect is one extra advisor call and decision per plant when a review ages out.
- Suggested fix: Drop status_trend from the input hash like the other time-only fields, or send the advisor the review's age bucket without hashing it. Alternatively note in engine.md section 2 that the aged-out trend is meant to re-decide once.

### estimator-2: Overdue water-change next date is left in the past
- Where: `src/plantnurse/engine/guards/advice.py`:83
- Contract: engine.md section 1 (guarded advice: next_on is the expected next watering or check day) and section 7 rule 9 (upcoming, next expected action); the soil path in the same function clamps with max(due, today)
- What: For water culture, _next_on returns last water change + 7 days with no clamp to today. When the water change is already due (action water), the next date is a past date. The plant card then shows, for example, 'Dec 8 (estimate)' on Dec 16, and the Upcoming next-action line can show the same past date. Soil and check plants are clamped, so water culture is inconsistent.
- Repro: Scratch test tests/e2e/qa6/estimator/test_qa6_estimator_2.py: water-culture plant, last water change 2026-12-01, today 2026-12-16, action water. _next_on returns 2026-12-08.
- Evidence: AssertionError: datetime.date(2026, 12, 8) is None or ... >= datetime.date(2026, 12, 16). Consumers: bot/plants/common.py:155-156 and bot/screens/plant_card.py:300-304 display advice.next_on as an estimate.
- Scratch test: tests/e2e/qa6/estimator/test_qa6_estimator_2.py
- Verifier (severity low): _next_on for water culture returns last water change + 7 days with no clamp to today. The soil path clamps with max(due, today). An overdue water change therefore shows a past 'next' date.
- Suggested fix: Wrap the water-culture result in max(..., today).

### guards-1: Reservoir (clay pebbles) holds say watering, not refill, in English and Ukrainian
- Where: `src/plantnurse/engine/guards/copy.py`
- Contract: docs/contracts/care-rules.md section 4, intro: "for clay pebbles read refill"; care-rules section 4 rule 1 and the check_first.none/stale keys already split by watering vs refill
- What: The guard texts for latest_not_ready, not_ready_recent and rain are shared across media. For a clay-pebbles reservoir plant the action is refill, but the hold text says watering. Ukrainian: 'За останньою перевіркою поливати ще рано.' and 'перед поливом перевірте' (verb and noun of watering). English: 'It rained in the last 24 hours: check before watering.' The wet_veto and check_first keys already have per-medium or per-word variants, so these three were missed. Shown on the care message, plant card and action sheet for reservoir plants when a hold applies.
- Repro: uv run pytest -q tests/e2e/qa6/guards/test_qa6_guards_2.py (two tests fail on the current code). Calls engine.guards.rules.water_verdict with medium clay_pebbles_reservoir, then v.text(Language.uk).
- Evidence: AssertionError: За останньою перевіркою поливати ще рано. (latest_not_ready, reservoir, status stressed, reading not_ready 2h ago); AssertionError: За останні 24 години був дощ: перед поливом перевірте. (rain, reservoir, healthy). 2 failed.
- Scratch test: tests/e2e/qa6/guards/test_qa6_guards_2.py
- Verifier (severity low): care-rules section 4 says to read refill for clay pebbles. The latest_not_ready, not_ready_recent and rain hold texts say watering in en and uk for reservoir plants. Other keys already have per-medium variants.
- Suggested fix: Add reservoir variants of these three keys in engine/guards/copy.py (en and uk) and choose by medium, as wet_veto does.

### time-dst-1: next_morning skips the repeated quiet-hours end on the Berlin fall-back day, delaying quiet-hours messages by a day
- Where: `src/plantnurse/engine/nudge_planning/times.py`:47
- Contract: docs/contracts/nudges.md section 2 (quiet_end_after and next_morning definitions, lines 34-35): next_morning(x) is the first instant after x whose local clock time is quiet_hours_end
- What: next_morning computes candidate = local(day, quiet_hours_end) with local_to_utc, which maps a repeated wall time to its first occurrence. When x falls in the second occurrence of that wall time (the fold), the candidate is the first occurrence, which is <= x, so the code jumps to the next day's quiet_hours_end. Example: quiet hours 22:00 to 02:30; an instant at 02:10 CET on 2026-10-25 (01:10 UTC) is quiet, but the first instant after it reading 02:30 Berlin is 02:30 CET = 01:30 UTC the same day, which the code skips. The result is that a routine message released in that window is held until 2026-10-26 02:30 instead of 2026-10-25 02:30 CET. The window is narrow: it needs a quiet_hours_end inside the repeated hour (02:00 to 02:59) and an instant in that hour on the change day. The default end 07:00 is not affected.
- Repro: uv run pytest -q tests/e2e/qa6/time-dst/test_qa6_time_dst_1.py::test_second_0230_is_the_next_morning_after_a_quiet_instant_in_the_fold (Rules with Europe/Berlin, quiet_hours_start 22:00, quiet_hours_end 02:30, x = 2026-10-25 01:10 UTC). The sweep test test_quiet_end_after_sweep_over_dst_days (every 5 minutes over 2026-10-24 to 10-27) also fails on the same case.
- Evidence: AssertionError: assert datetime(2026, 10, 26, 1, 30, tzinfo=utc) == datetime(2026, 10, 25, 1, 30, tzinfo=utc) where datetime(2026,10,26,1,30) = quiet_end_after(datetime(2026,10,25,1,10,tzinfo=utc)). Root cause: next_morning's `if candidate <= instant` check after self.local(day, quiet_hours_end) at times.py:46-52, and local_to_utc in clock.py:81-95 returns the first occurrence for repeated times.
- Scratch test: tests/e2e/qa6/time-dst/test_qa6_time_dst_1.py
- Verifier (severity low): next_morning uses local_to_utc, which maps a repeated wall time to its first occurrence. An instant in the fold after that first occurrence skips to the next day. This breaks the nudges.md definition (first instant after x with local time quiet_end). It is only reachable when quiet_hours_end is in 02:00-02:59 on the Berlin fall-back day.
- Suggested fix: In next_morning, if candidate <= instant, also try the fold=1 occurrence of the same wall time on that day (UTC) and use it when it is after instant, before falling back to the next day.


## Rules
- Every finding gets a regression test in your own tests folder that fails before your fix and passes after. The scratch tests under `tests/e2e/qa6/` are evidence only: read them, do not edit or rely on them (they are deleted after this round). If a regression can only be shown through the e2e harness, say so under Requests and name the scratch test.
- If you judge a finding wrong after reading the code and contracts, do not change code for it: say why under Deviations, citing the contract.
- English output stays as it is except where the finding is about wrong English. Ukrainian texts follow `i18n.md` §7; the apostrophe is ʼ.
- Existing tests: change an assertion only when the finding shows the asserted behaviour is the defect; list each such change under Deviations.
- Run `make check-scope PKG=engine`.
- Finish with the dev report format from CLAUDE.md.

# Q5-web: QA round 5 fixes

Track: web. Every finding below was confirmed by an independent verifier (QA round 5, 2026-12-16). Fix each at its root, in the narrowest responsible place.

## You own
- `src/plantnurse/web/**`
- `tests/web/**`
- `webapp/**`

## Read
`CLAUDE.md`, and the contracts each finding names (docs/contracts/). Contract lines marked "(QA round 5, 2026-12-16)" are new rulings for this round.

## Do
1. For each finding: reproduce it, fix it, and add a permanent regression test in your own tests folder that fails before the fix. A scratch test named below may be copied and adapted; the scratch folder `tests/e2e/qa5/` is deleted after this round, so nothing may import from it.
2. If you think a finding is wrong or its suggested fix breaks a contract, do not fix it: say so under Deviations, with the contract line.
3. Other agents fix other packages at the same time in this tree. Touch nothing outside your owned paths, and run only your package's checks.

## Acceptance
- Every finding below: fixed with a regression test, or argued under Deviations.
- `make check-scope PKG=web` passes, and `make check-web` passes.

## Findings
### web-today-1 (low): Dashboard says nothing is due but names today as the next care day, when an early decision item sits on a preferred care day

File: src/plantnurse/web/api/dashboard.py:79 · Contract: docs/contracts/web-api.md section 10.11 rules 1, 3 and 4; docs/contracts/care-rules.md section 7 rules 1-2 (line 100: early decision item shown on Today only from its due day)

**Chief ruling (web-api.md Today, amended): the next care day shown with the dashboard is the first care day after today, never today itself, as in the bot. Fix the API (src/plantnurse/web/api/dashboard.py) and, if the text is composed in the webapp, the webapp text.**

What happens: With household preferred care day = today (Tuesday), and an open decision-origin watering whose due_on is tomorrow (its window already includes today), GET /api/dashboard returns due = [] because Occurrence.on_today_list hides the early item. But upcoming.next_care_day is today (2026-12-01) with next_care_day_plant_count 1, since Engine.upcoming (care_windows/part.py, care_days() plus the window-based rows) counts the early item's window. The frontend (webapp/src/screens/dashboard/Dashboard.tsx emptyDueText) then renders 'Nothing to do today. Next care day: Tuesday (1 plant).' on Tuesday itself. The text contradicts itself, and it contradicts the care message that goes out that day, which does carry the item (care-rules section 7 rule 2). The same pattern exists in the bot Today/Upcoming (bot/screens/today.py uses the same engine), so this is a shared engine and text problem, not a web-only one. Whether the Upcoming strip should skip early decision items is a contract question, so the Chief should decide before the fix.

Repro: tests/e2e/qa5/web-today/test_qa5_web_today_1.py: set preferred_care_days=(2,), create an early decision water occurrence due 2026-12-02 via make_task, then call /api/dashboard on 2026-12-01.

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/web-today/test_qa5_web_today_1.py

Finder's evidence: stdout: DUE [] EARLY 1 NEXT 2026-12-01 1 DAY0 {'day': '2026-12-01', 'is_care_day': True, 'plant_ids': [1], 'occurrence_ids': [1]}; AssertionError: Today is empty and says 'Next care day' is today: 2026-12-01 (1 plants)

Verifier: Today hides an early decision item until its due day (care-rules 7.2). Engine.upcoming still counts it, so on a preferred care day the dashboard shows 'Nothing to do today. Next care day: <today>'. The text contradicts itself. The care message that day does carry the item.

Verifier's evidence: Finding output: DUE [] and next_care_day 2026-12-01 equal to today. web-api.md 534 builds the text from upcoming.

Suggested fix: In the dashboard empty-state text, ignore a next_care_day equal to today, or use next_care_day from the first upcoming day after today. Show a 'care message today' hint when it is today. Do the same in the bot Today/Upcoming.

### webapp-ui-1 (low): Refused code no_claim reaches the screen as raw text when a claim is released twice or after it expired

File: webapp/src/care/hooks.ts:15 · Contract: web-api.md section 7 (Refused body `{"error": "<code>"}`) and section 13 rule 3 (the client maps refusals to text a person reads); the REFUSED map comment says its codes are the Refused codes of the care endpoints

What happens: DELETE /api/occurrences/{id}/claim raises Refused("no_claim") (src/plantnurse/services/care_tasks/tasks.py:720, via _live_claimant from release_claim at :728) when the claim is no longer active, e.g. it expired or was already released on another screen. The web layer returns 409 {"error":"no_claim"}. On the client, toError (webapp/src/api/client.ts:95) turns that into ApiError('refused', message='no_claim'). careError (care/hooks.ts:28) looks up REFUSED['no_claim'], which is absent from the map (keys at lines 16-23 do not include it), so it falls back to describeError, which returns the raw message 'no_claim'. useAction (care/hooks.ts:50-52) then shows that string in the screen's error line. The release path is reachable: the OccurrenceItem.can_release_claim flag can be stale on a screen the member has not reloaded. Fix: add no_claim (and the other care refusal codes, e.g. unchanged, one_level_at_a_time, system_cannot_improve, not_pending) to REFUSED with a plain sentence, or make the fallback a generic message instead of the raw code.

Repro: Helper claims a watering, releases it, then releases it again (the second tap is the stale-screen case). The server answers 409 with error no_claim; the client then shows 'no_claim'.

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/webapp-ui/test_qa5_webapp_ui_1.py

Finder's evidence: Scratch test tests/e2e/qa5/webapp-ui/test_qa5_webapp_ui_1.py passes (1 passed): after claim and release, the second DELETE /api/occurrences/{water}/claim returns status 409 and json()['error'] == 'no_claim'. Client mapping: client.ts:95 `new ApiError('refused', body?.error ?? 'refused', status, body)`; care/hooks.ts:28 `REFUSED[error.message] ?? describeError(error)`, and REFUSED has no no_claim key.

Verifier: REFUSED in care/hooks.ts has no no_claim key, so careError falls back to describeError. That returns error.message, which is the raw code 'no_claim'. The server does return 409 no_claim on a second release. A person would see 'no_claim' in the error line.

Verifier's evidence: webapp/src/care/hooks.ts lines 16-23 list the keys, and no_claim is not among them. client.ts describeError returns error.message for an ApiError. The grep for no_claim in webapp/src finds nothing.

Suggested fix: Add 'no_claim: "Nobody holds this task any more."' to REFUSED in webapp/src/care/hooks.ts. Add the other care Refused codes with plain sentences too: unchanged, one_level_at_a_time, system_cannot_improve, not_pending. Optionally make careError show a generic sentence for an unknown refused code instead of the raw code.

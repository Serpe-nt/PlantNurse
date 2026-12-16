# Q5-care-services: QA round 5 fixes

Track: care-services. Every finding below was confirmed by an independent verifier (QA round 5, 2026-12-16). Fix each at its root, in the narrowest responsible place.

## You own
- `src/plantnurse/care/**`
- `tests/care/**`
- `src/plantnurse/services/**`
- `tests/services/**`

## Read
`CLAUDE.md`, and the contracts each finding names (docs/contracts/). Contract lines marked "(QA round 5, 2026-12-16)" are new rulings for this round.

## Do
1. For each finding: reproduce it, fix it, and add a permanent regression test in your own tests folder that fails before the fix. A scratch test named below may be copied and adapted; the scratch folder `tests/e2e/qa5/` is deleted after this round, so nothing may import from it.
2. If you think a finding is wrong or its suggested fix breaks a contract, do not fix it: say so under Deviations, with the contract line.
3. Other agents fix other packages at the same time in this tree. Touch nothing outside your owned paths, and run only your package's checks.

## Acceptance
- Every finding below: fixed with a regression test, or argued under Deviations.
- `make check-scope PKG=care` and `make check-scope PKG=services` passes.

## Findings
### care-log-1 (low): "X is gone" can close a symptom before it was observed (Earlier today / Yesterday)

File: src/plantnurse/bot/plants/carelog.py:238 · Contract: docs/contracts/services.md §1 rule 4 (check_when only bounds the future); care-rules.md §8 (symptom_gone closes symptoms "recorded before it"); services.md §2 record/close symptom

**Chief ruling (services.md symptoms rule, amended): close_symptom moves a closed_at earlier than the symptom's observed_at up to observed_at. Fix in the service, not only in the bot.**

What happens: In _log, the GONE branch passes the member's chosen time straight to close_symptom(closed_at=happened). happened comes from when_to_time: "Earlier today" is now-3h clamped to midnight, "Yesterday" is now-24h. Nothing compares closed_at with the symptom's observed_at, so a symptom recorded at 09:00 and marked gone at 10:00 with "Earlier today" is closed at 07:00, before it was observed. The same happens with "Yesterday" for a symptom recorded today. The result is a closed symptom whose closed_at precedes observed_at, which corrupts the symptom history and the symptoms(since=...) and health views built on it. The service-level check (check_when) only refuses future times. Fix would be to clamp closed_at to >= observed_at in close_symptom or in the bot, or to refuse it with a ValidationFailed.

Repro: Run tests/e2e/qa5/care-log/test_qa5_care_log_1.py: record_symptom now (observed 2026-12-01 05:00 UTC), then close_symptom with closed_at = now - 24h.

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/care-log/test_qa5_care_log_1.py

Finder's evidence: AssertionError: closed.closed_at = 2026-11-30 05:00 UTC, sym.observed_at = 2026-12-01 05:00 UTC (Symptom(... observed_at=2026-12-01..., closed_at=2026-11-30 05:00 UTC, closed_by=1)). Test: tests/e2e/qa5/care-log/test_qa5_care_log_1.py. Test fails on current code, 1 failed in 10.08s.

Verifier: close_symptom only runs check_when (future bound). closed_at can precede observed_at; bot passes when_to_time result ('Yesterday' = now-24h) directly.

Verifier's evidence: care_tasks/health.py close_symptom: row.closed_at = check_when(tx.now, closed_at, 'closed_at'), no comparison with row.observed_at. carelog.py _log GONE branch passes closed_at=happened.

Suggested fix: In close_symptom clamp closed_at to max(closed_at, row.observed_at) (or raise ValidationFailed('closed_at','before_observed')); add a test.

### health-pests-1 (medium): Pest diagnosis creates two open isolate items for one plant

File: src/plantnurse/care/recovery.py:509 · Contract: care-rules.md §6 row 2 and §11 rule 3 (each typed action becomes a day-0 item); care-advisor.md §7 rule 1 (pest start creates an isolate)

What happens: A pest diagnosis whose actions include isolate gets two open isolate occurrences due the same day: one from the pest protocol (origin pest_protocol, source_ref protocol:<id>) and one from the rescue plan (origin rescue_checkpoint, source_ref diagnosis:<id>). Recovery._decide returns TaskKind.isolate for DiagnosisAction.isolate with no check for an active pest protocol (only treat_pests checks ctx['pest']). Result: the plant's item list shows isolate twice. The care message dedups in the probe, so the visible duplicate is in the item list, not the message.

Repro: tests/e2e/qa5/health-pests/test_qa5_health_pests_1.py: world(['fern']), jump_to 2026-12-04 07:30, health.record_diagnosis(SYSTEM, fern, MITES) with MITES actions=[isolate], settle, open_items(fern, isolate).

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/health-pests/test_qa5_health_pests_1.py

Finder's evidence: ISOLATE_ITEMS [(3, 'pest_protocol', 2026-12-04, 'protocol:2'), (5, 'rescue_checkpoint', 2026-12-04, 'diagnosis:1')]; AssertionError: ['pest_protocol', 'rescue_checkpoint'] assert 2 == 1

Verifier: Reproduced: a pest diagnosis with action isolate yields two open isolate items due the same day (pest_protocol and rescue_checkpoint). Contract line 420 suppresses only treat_pests under an active protocol, so isolate is not deduplicated. The owner sees the plant's items list with isolate twice.

Verifier's evidence: pytest probe fails: ['pest_protocol', 'rescue_checkpoint'] assert 2 == 1; items (3, pest_protocol, protocol:2), (5, rescue_checkpoint, diagnosis:1).

Suggested fix: In Recovery._decide, when a pest protocol is active for the plant, return no item for DiagnosisAction.isolate (same as treat_pests). Alternatively make the rescue isolate and the protocol isolate share an idempotency key. Update care-advisor.md §420 accordingly (Chief).

### care-advisor-1 (low): Clearing a plant's position (room-only placement) closes an open cold_draught risk

File: src/plantnurse/care/risks.py:0 · Contract: docs/contracts/care-advisor.md section 2.2 rule 2 ("Unknown never closes a risk") and the 2.1 cold_draught row (opens only for an indoor plant with a known position)

What happens: _j_cold_draught returns Judgement(False) when the placement has no coordinates (place is None or place.x_m is None or place.y_m is None). Judgement(False) is the 'known false' result, so evaluate() closes an open cold_draught risk with condition_gone and cancels its risk_fix occurrence. A placement without coordinates is an unknown position, not a known absence of a window. PlacementInput accepts x_m=None and y_m=None (domain/services.py:368-369), so the user can place a plant in a room without a position and lose the risk and its fix task. When the position is set again, the risk reopens as a new record. Judgement(None) would leave the risk as it is. The same pattern should be checked in _j_pot_too_large, which already returns None for a missing canopy width.

Repro: Scratch test tests/e2e/qa5/care-advisor/test_qa5_care_advisor_1.py on the demo household: pick an indoor plant with a window that opens for airing within 1 m, serve the rain-week forecast (it has frost nights), evaluate_risks shows cold_draught open (precondition passes). Then call inventory.place with PlacementInput(room_id=same room, x_m=None, y_m=None). evaluate_risks no longer lists cold_draught.

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/care-advisor/test_qa5_care_advisor_1.py

Finder's evidence: pytest output: AssertionError: unknown position closed cold_draught (rule 2: unknown never closes); assert <StandingRiskKind.cold_draught> in {<StandingRiskKind.too_dark>}. Code at risks.py _j_cold_draught: 'if plant.outdoor or place is None or place.x_m is None or place.y_m is None: return Judgement(False)'.

Verifier: Reproduced: placing the plant in the room with x_m/y_m None closes an open cold_draught risk. _j_cold_draught returns Judgement(False) for unknown position, but contract care-advisor §2.2 rule 2 says unknown never closes a risk.

Verifier's evidence: pytest probe fails: cold_draught missing after place(x_m=None,y_m=None); risks.py:134 returns Judgement(False) when place.x_m is None.

Suggested fix: In _j_cold_draught return Judgement(None) (unknown) when the placement exists but lacks x_m/y_m. Keep Judgement(False) for outdoor plants. Decide the no-placement-at-all case per contract, probably None too.

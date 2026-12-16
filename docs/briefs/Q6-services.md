# Q6-services: QA round 6 fixes

Confirmed findings from the 100-agent QA round (2026-12-16). Each was reproduced by a verifier. Fix each at its root, in the narrowest place that is correct.

## You own
- `src/plantnurse/services/**`
- `tests/services/**`

## Read
`CLAUDE.md`, the contracts each finding names, `docs/contracts/i18n.md` for any text change.

## Findings
### occurrences-1: Undo of a snoozed-then-completed task reopens it with the snooze window, so it vanishes from today's list
- Where: `src/plantnurse/services/care_tasks/care.py`:483
- Contract: docs/contracts/care-rules.md §9.3 (Undo: reopens the occurrence it completed with its original window, overdue if that window has passed); §9.4 (snooze moves the window)
- What: Snooze (services/care_tasks/tasks.py snooze, ~line 686-692) overwrites earliest_on to the snooze day and extends latest_on. Completing the snoozed item keeps that window. Undo (_reopen_and_cancel, care.py ~483-486) sets state=open and clears snoozed_until but leaves earliest_on/latest_on at the snoozed window, not the original. Result: the reopened item is not due today (includes() false, overdue check uses latest_on which is now the future day) and reappears only on the snooze day, one day late. Reconcile/planning does not repair it on the same day (the same-day reconcile_occurrences call left it hidden in the probe). Real care is not lost; the reminder is.
- Repro: Scratch test tests/e2e/qa6/occurrences/test_qa6_occurrences_1.py: Monstera watering open (window 30 Nov to 2 Dec), morning of 2 Dec, snooze to 3 Dec, complete as watered, undo the care record via h.services.care.undo, then check due_on(2 Dec). Also test_qa6_occurrences_2.py (adds a 5 minute advance and reconcile_occurrences(h.container, 2 Dec); still hidden).
- Evidence: BEFORE 2026-11-30 2026-12-02 2026-12-02 open; after snooze+complete: done earliest_on=2026-12-03 latest_on=2026-12-03; AFTER undo: open earliest_on=2026-12-03 latest_on=2026-12-03 original_latest_on=2026-12-02 snoozed_until=None; DUE TODAY False; AssertionError: undone watering invisible today. Second probe after reconcile_occurrences: DUE TODAY False.
- Scratch test: tests/e2e/qa6/occurrences/test_qa6_occurrences_1.py
- Verifier (severity medium): care-rules section 9.3 says undo reopens the occurrence with its original window. Undo leaves the snoozed earliest_on and latest_on in place, so the reopened task is not due today and reappears one day late.
- Suggested fix: In care.py _reopen_and_cancel, restore the window from before the snooze. Persist the pre-snooze earliest_on, or recompute it with Engine.window_for for the original due day. Set latest_on to original_latest_on and clear snoozed_until. Leave a window that has already passed so the item shows as overdue.

### claims-1: Stale 'I'll water this' tap takes over an expired-unconfirmed claim from its claimant
- Where: `src/plantnurse/services/care_tasks/tasks.py`:701
- Contract: docs/contracts/care-rules.md section 9, rule 5: after expiry only the claimant is asked 'Did you water it?' and until they answer others see 'claimed, not confirmed'
- What: TaskService.claim() only refuses when claim_state is active and the claimant is someone else. When the claim is expired_unconfirmed, any member's claim overwrites claimant_id, sets claim_state back to active, and resets the 2-hour TTL. The original claimant is no longer asked, the item shows '<other> is on it' instead of 'claimed, not confirmed', and the expired claim is silently transferred. The bot hides the button for other members while the claim is unconfirmed, but a button on an older copy of the sheet still calls the handler (handlers.py claim branch, line ~245), so this is reachable from the UI.
- Repro: tests/e2e/qa6/claims/test_qa6_claims_1.py: Alex opens the Monstera sheet and keeps its 'I'll water this' button. Anna claims. Clock advances to 10:15 (claim expired). Alex taps the stale button via tap_data.
- Evidence: after claim: Claim(member_id=1, claimed_at=2026-12-02 09:15, expires_at=11:15, state=ClaimState.active) on occurrence 7; assertion expected expired_unconfirmed with Anna as claimant. Test fails.
- Scratch test: tests/e2e/qa6/claims/test_qa6_claims_1.py
- Verifier (severity low): TaskService.claim refuses only when claim_state is active and the claimant differs. An expired_unconfirmed claim is overwritten by anyone, which breaks care-rules section 9 rule 5: only the claimant is asked, and others see 'claimed, not confirmed' until the claimant answers. Reachable through a stale button, since sheets.py shows the claim button only when the claim is None or released, but handlers.py line 245 calls claim() without checking.
- Suggested fix: In claim(), refuse with Refused("already_claimed") when claim_state is in (active, expired_unconfirmed) and claimant_id differs from the actor. Add a test with a stale button after expiry.

### people-1: Demoting the previous admin emits no member_updated event, against services.md section 3
- Where: `src/plantnurse/services/people/service.py`:134
- Contract: docs/contracts/services.md, Users section, item 3: "member_updated when a role changed"
- What: ensure_admin demotes every other admin to helper in _demote_other_admins (lines 127-134), which only sets role and flushes; it writes no event. The contract requires member_updated whenever a role changes, and the old admin's role does change. The existing test tests/services/test_users.py:188-196 (test_ensure_admin_moves_the_role_to_the_configured_user) asserts the opposite, that the member_updated count stays the same, so the code and its test agree with each other but not with the contract. No bot subscriber reads these events today, so the user sees nothing. The fix is either to emit member_updated for each demoted member or to amend the contract to say so.
- Repro: Read service.py ensure_admin and _demote_other_admins: the demoted row is changed with no tx.emit. tests/services/test_users.py:188-196 asserts len(member_updated) == updated_before after ensure_admin(777001) demotes alex.
- Evidence: _demote_other_admins: for other in (...).scalars(): other.role = Role.helper; await tx.session.flush()  (no tx.emit). Test: assert len(await world.events("member_updated")) == updated_before  # one event: the join
- Scratch test: tests/e2e/qa6/people/test_qa6_people_2.py
- Verifier (severity low): services.md section 3 item 3 says member_updated is written when a role changed. _demote_other_admins changes other.role to helper and emits nothing. The existing test asserts the opposite and encodes the deviation. No subscriber reads the event today, so the owner sees nothing.
- Suggested fix: Make _demote_other_admins emit MemberUpdatedEvent for each demoted member, in the same transaction as the promotion. Update test_ensure_admin_moves_the_role_to_the_configured_user to expect the extra event. The new-user branch then emits member_joined plus member_updated for the old admin.


## Rules
- Every finding gets a regression test in your own tests folder that fails before your fix and passes after. The scratch tests under `tests/e2e/qa6/` are evidence only: read them, do not edit or rely on them (they are deleted after this round). If a regression can only be shown through the e2e harness, say so under Requests and name the scratch test.
- If you judge a finding wrong after reading the code and contracts, do not change code for it: say why under Deviations, citing the contract.
- English output stays as it is except where the finding is about wrong English. Ukrainian texts follow `i18n.md` §7; the apostrophe is ʼ.
- Existing tests: change an assertion only when the finding shows the asserted behaviour is the defect; list each such change under Deviations.
- Run `make check-scope PKG=services`.
- Finish with the dev report format from CLAUDE.md.

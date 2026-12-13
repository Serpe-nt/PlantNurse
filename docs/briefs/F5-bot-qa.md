# F5 — Bot QA fixes (QA round 2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## Contracts
`docs/contracts/services.md` Inventory rule 8 (a fact is never moved from answered to skipped or unknown; the service now ignores such calls), `docs/ACCEPTANCE.md` 5.6, 5.8, 9.3.

## You own
`src/plantnurse/bot/**`, `tests/bot/**`. Chief-only: `domain/**`, `tests/fakes/**`, `tests/contracts/**`.

## Findings to fix (each probe becomes a regression test in tests/bot/)
- Q5: on the Add plant result screen, Done and Back reopen the last fact question. Probes `/tmp/claude-1000/s/757701967501/scratchpad/qa-bot/test_p1.py`, `test_p2.py::test_done_after_all_skipped`. Done leaves Add plant (to where Add plant was opened from, as before the facts loop); Back from the result screen does not land on a dead question.
- Q6: Skip or "I don't know" on a later screen of a fact discards the earlier screens' answers (typed pot size lost at drainage; spot distance lost at side). Probe `/tmp/claude-1000/s/757701967501/scratchpad/qa-bot/test_p5.py`. Save what was answered on earlier screens; the fact counts as answered when its first screen was answered; the skipped sub-answer stays unknown.
- Q7 (bot side): Edit, Height and size: "Not now" on the stand screen advances instead of leaving; a second one skips the answered fact. Probes `/tmp/claude-1000/s/757701967501/scratchpad/qa-bot/test_p6.py`, `/tmp/claude-1000/s/757701967501/scratchpad/qa-services/bot/test_edit_skip.py`. In Edit, "Not now" leaves the question back to Edit without changing anything; "I don't know" on a sub-screen skips only that sub-screen. Same for Edit's spot, pot and medium buttons.
- Q12: a late repeat tap on an earlier fact question hijacks the Add loop; a stale Skip flips an answered fact. Probes `/tmp/claude-1000/s/757701967501/scratchpad/qa-bot/test_p2.py::test_stale_answer_hijack`, `::test_stale_skip`. A tap whose fact or stage does not match the live flow is answered with a short "Already answered." and changes nothing (add a flow token or stage to IqCb within 64 bytes).
- Q13: typed sizes have no plausibility check. Probe `/tmp/claude-1000/s/757701967501/scratchpad/qa-bot/test_p3.py`. A comma followed by exactly 3 digits ("1,000") is refused with a hint to type it without a separator; a plant height under 5 cm or a pot width under 4 cm asks to confirm ("1.5 cm, is that right?" with "Yes" and "Type again").
- Q14: Diagnose after a "Worse" comparison, and Triage generally, opens for an archived plant. Probe `/tmp/claude-1000/s/757701967501/scratchpad/qa-bot/test_p7.py`. Refuse with "This plant is archived." and no AI call.
- Q15: Add plant asks the window distance in a room with no window; in a multi-window room the spot is accepted but no position stored. Probe `/tmp/claude-1000/s/757701967501/scratchpad/qa-bot/test_p4.py`. No window: do not ask the spot screens; set the spot fact unknown. Several windows: ask which window first (compass labels), then distance and side.
- Q23: the Add plant height answer writes two placements (set_height then update_facts). Write the plant height first, then the stand, so one placement results when the preset is new.

## Acceptance criteria
1. Each finding has a regression test; existing bot tests and snapshots pass (update snapshots only where these changes show, and say which).
2. Callback data stays within 64 bytes; all new text goes through the escape helper.

## Verification
`make check-scope PKG=bot`.

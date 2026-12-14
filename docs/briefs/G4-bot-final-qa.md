# G4 — Bot, final QA round (2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## Contracts
`docs/contracts/services.md` Inventory rules 8 and 9, Tasks rule 6 (`Refused("not_open_yet")`); `docs/contracts/ai-routes.md` Identification rule 3 (Pl@ntNet scores are on their own scale).

## You own
`src/plantnurse/bot/**`, `tests/bot/**`.

## Findings to fix
Each hunter probe named below lives in the scratchpad, which may not survive; port each scenario into a regression test in the repository (it must fail before your change and pass after). Probes are in `/tmp/claude-1000/s/757701967501/scratchpad/qa2-bot/` (test_a.py to test_j.py with its conftest.py).
- B1 (medium): an Add plant question left with Back or Home keeps its live flow, which then takes over a later Edit question (or the card's lazy question) for the same plant and fact. Probe `test_b.py::test_s1_back_mid_add_then_edit_via_screen`. A question opened fresh from Edit or the card starts its own flow.
- B2: "Type a height" (stand, exact) and the plant width have no plausibility confirm. Probe `test_g.py::test_g1_exact_and_width_implausible`. Confirm under 5 cm, as for the plant height.
- B3: a stale "I don't know" tap on the small-size confirm screen saves the unconfirmed value. Probe `test_a.py::test_s3_confirm_stale_dontknow`. While a confirm is pending accept only its Yes and Type again.
- B4: Skip on the stand then a typed plant height leaves the height fact skipped, and both questions come back. Probe `test_a.py::test_s6_skip_stand_then_ph`. When the height question comes back, ask only the stand if the plant height is already known.
- B5: in Edit, "I don't know" on an answered fact silently does nothing (`test_g.py::test_g3_edit_multiwindow`). Do not offer "I don't know" on the first screen in Edit when the fact is answered.
- The 🌱 Add plant button on the Add result screen does nothing (`test_h.py::test_h3`): it starts a new Add plant.
- A task-based intake question for height needs "Not now" twice (`test_h.py::test_h2`): "Not now" on the first screen puts off the whole question.
- Archived guard missing on `TriSymCb`, `TriReadCb`, `RescueCb`, `CancelFollowCb` and the triage photo handler: answer "This plant is archived." and do nothing.
- No test covers the snooze handler's `Refused("not_open_yet")`: add one (it must show the refusal line, not an error).
- W1: a Pl@ntNet-only pick stores Pl@ntNet's score as `species_confidence` (`bot/plants/intake.py` ~287 and ~329), shown as "% sure". Store None for a `plantnet` candidate; the card then shows no percentage.
- Check the "send photo now" wait in `bot/nudges/sheets.py` ~337 when its photo request is superseded by a newer one (care now supersedes): the photo must attach to the open request or be answered clearly; fix if it fails.
- Flaky: `tests/bot/insights/test_card.py::test_the_note_goes_to_the_species_method_once_and_the_screen_shows_it_is_working` failed once under full-suite load (`assert 1 >= 2` on SendChatAction count after a bounded 2 s poll). Make it robust without weakening what it checks.

## Acceptance criteria
1. A regression test per item; existing tests and snapshots pass (say which snapshots changed and why).
2. Callback data within 64 bytes; all new text through the escape helper.

## Verification
`make check-scope PKG=bot`.

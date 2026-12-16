# Q6-bot-plants: QA round 6 fixes

Confirmed findings from the 100-agent QA round (2026-12-16). Each was reproduced by a verifier. Fix each at its root, in the narrowest place that is correct.

## You own
- `src/plantnurse/bot/plants/**`
- `src/plantnurse/bot/chat/**`
- `tests/bot/plants/**`
- `tests/bot/chat/**`

## Read
`CLAUDE.md`, the contracts each finding names, `docs/contracts/i18n.md` for any text change.

## Findings
### plant-card-1: Archived plant's card offers Second opinion to the admin, and tapping it is refused with 'That item no longer exists.'
- Where: `src/plantnurse/bot/plants/__init__.py`
- Contract: docs/contracts/bot-framework.md section 9 (card_actions visibility, line ~429: an archived plant's card hides Log care, Ask, Check soil, Diagnose because they are refused; QA round 5 rule 'offers nothing that is then refused')
- What: The card_actions entry 'second_opinion' (plants/__init__.py ~line 225) is visible to any admin with no archived check. The archived card therefore shows '🔎 Second opinion', and the tap is answered with the GONE line instead of a result. The QA round 5 rule removed Diagnose from archived cards for this reason, but the sibling AI action was left in. Also visible on the archived card: '📷 New photo' (accepted; a photo is stored on the archived plant timeline), '✏️ Edit' and 'This profile looks wrong'. Only Second opinion was confirmed to be refused.
- Repro: Admin Alex opens Aloe card, archives Aloe via h.services.inventory.archive, taps '☀️ Light' then '← Back' so the archived card is rendered. Buttons include '🔎 Second opinion'. Tap it: the last message is 'That item no longer exists.'
- Evidence: Probe output: BUTTONS ['📷 New photo', '🖼 Photos', '✏️ Edit', '🔎 Second opinion', '☀️ Light', '🕘 History', '🧐 This profile looks wrong', '📱 Open in app', ...]; then RESULT second-opinion => That item no longer exists. Assertion 'no longer exists' not in last fails.
- Scratch test: tests/e2e/qa6/plant-card/test_qa6_plant_card_1.py
- Verifier (severity medium): I reran the probe and it fails. The archived card offers Second opinion to the admin, and the tap is refused with the GONE line. The code at plants/__init__.py has visible=ctx.actor.is_admin with no archived check. This breaks the contract rule that archived cards hide actions that are refused.
- Suggested fix: In plants/__init__.py change the second_opinion visible to lambda ctx, plant: ctx.actor.is_admin and plant.archived_at is None. Add 'and no Second opinion' to the card_actions sentence in the contract (Chief).

### lang-add-plant-uk-1: Pl@ntNet-only candidates show a percentage in the add-plant candidate buttons
- Where: `src/plantnurse/bot/plants/intake.py`:160
- What: In _cands, every candidate's button label gets `· {round(conf*100)}%`, including candidates whose source is plantnet. on_add (line 411-412) says Pl@ntNet's score is on its own scale and is deliberately not shown as '% sure', and it stores conf=None for those candidates. The candidate list ignores that rule, so a Pl@ntNet-only guess reads as a confidence figure comparable to Claude's. Wording a member sees is misleading. No contract text states the display rule, so the evidence is the code's own stated intent plus the failing probe.
- Repro: uv run pytest -q -x tests/e2e/qa6/lang-add-plant-uk/test_qa6_lang_add_plant_uk_1.py. Calls AddPlantScreen._cands with one claude candidate (0.9) and one plantnet candidate (0.31, common None).
- Evidence: assert '%' not in plantnet[0] fails: AssertionError: Monstera deliciosa · 31% · from Pl@ntNet
- Scratch test: tests/e2e/qa6/lang-add-plant-uk/test_qa6_lang_add_plant_uk_1.py
- Verifier (severity low): I reran the probe and it fails. _cands in plants/intake.py appends round(conf*100)% to every candidate, including source plantnet. on_add stores conf=None for those because the score is on its own scale, and ai-routes.md says Pl@ntNet-only candidates are never ranked against Claude confidences. The label therefore shows a percentage that looks comparable to Claude's.
- Suggested fix: In intake.py _cands, add the ' · N%' part only when cand.get('src') != 'plantnet'. Pl@ntNet-only labels keep the name plus the source suffix.

### add-plant-1: Cancel tapped during photo identification is undone: the Add plant flow reopens with candidates
- Where: `src/plantnurse/bot/plants/intake.py`:264
- Contract: bot-framework.md section 8 (navigation rules) and section 7 item 7 (a cancel clears flow state and opens the previous screen); the busy screen's own Cancel button (AddStates.busy, _cancel in render) is the member's documented way out
- What: ingest() sets AddStates.busy, calls nav.open('add_plant') and awaits fetch_file and _identify inside nav.working(). The busy screen shows a Cancel button, and on_add's 'cancel' branch does state.clear() and nav.back(). Nothing stops ingest() from continuing afterwards: it calls state.update_data(atts=..., pick=...), _identify(), then state.set_state(AddStates.cands) and nav.refresh(). So a Cancel tapped while identification is still running is overwritten, and the Add plant screen with 'I cannot identify plants right now' comes back after the member chose to leave. The attached photo stays as an unlinked upload. With the real Claude API, identification takes seconds, so the busy window is real. The same photo+Cancel pair in a normal sequence (Cancel after the screen is shown) works, so this is only the overlap.
- Repro: Run tests/e2e/qa6/add-plant/test_qa6_add_plant_5.py: AI down, open Add plant, enqueue a photo and a Cancel callback in one batch (h.settle(together=True), as the polling loop delivers them), then check the live screen.
- Evidence: AssertionError: Cancel undone, Add plant flow is open again: '🌱 <b>Add a plant</b>\nI cannot identify plants right now.' ['⌨ Type the name instead', '🔁 Try again', '✖ Cancel', '← Back', '🏠 Home', '📅 Today', '🌱 Add plant']  (1 failed). Control run without the race: Cancel after the screen is shown returns to the previous screen.
- Scratch test: tests/e2e/qa6/add-plant/test_qa6_add_plant_5.py
- Verifier (severity medium): I reran the probe and it fails. Photos skip the per-user throttle and queue (framework section 5 rule 5), so a Cancel callback can run while ingest awaits identification. ingest then sets AddStates.cands and calls nav.refresh without checking that the flow is still busy, which reopens Add plant after the member cancelled.
- Suggested fix: In plants/intake.py ingest, before the final set_state and refresh (and before the error-branch refresh), re-read the state. If it is no longer AddStates.busy, return without touching state or the screen. Optionally check the same after _identify so a cancelled flow does not store results.

### setup-q-2: Pot size typed with Cyrillic 'х' as the multiplication sign is refused
- Where: `src/plantnurse/bot/plants/sizes.py`:18
- What: _POT accepts only 'x', '×' and '*' as separators ([x×*]). Ukrainian keyboard users commonly type Cyrillic 'х' (U+0445), which is refused with the pot hint ('наприклад 18 × 16'). The member must find the Latin letter or the × sign. Low severity: a retry works.
- Repro: uv run pytest -q tests/e2e/qa6/setup-q/test_qa6_setup_q_6.py::test_cyrillic_x_accepted_in_pot (scratch file, fails on current code)
- Evidence: assert parse_pot("18 х 16") == (18.0, 16.0) -> AssertionError: assert None == (18.0, 16.0) (parse_pot('18 х 16') returned None)
- Scratch test: tests/e2e/qa6/setup-q/test_qa6_setup_q_6.py
- Verifier (severity low): _POT separator class is [x×*]; Cyrillic 'х' (U+0445) is not matched, so '18 х 16' returns None. Read in sizes.py line 18.
- Suggested fix: Add х (and Х) to the separator class in _POT in bot/plants/sizes.py; add a test for '18 х 16'.

### lang-number-input-1: Bot typed sizes reject Cyrillic unit "см" (and "мм"), while the hint asks for cm
- Where: `src/plantnurse/bot/plants/sizes.py`:25
- Contract: none stated explicitly; the Ukrainian hint copy (bot/plants/copy.py hint.pot, hint.plant_height, q.typed.pot) says "Введіть розмір у см" and the task spec requires Cyrillic units (см, мм) in every typed-number step
- What: _POT and _ONE only accept an optional Latin "cm" after the number (`(?:cm)?`, IGNORECASE). A Ukrainian member who types the unit as written, "60 см", "18 × 16 см" or "60см", gets parse_cm/parse_pot = None and the hint "Введіть висоту в см, число від 1 до 1000." is shown again, which reads as if the unit was the problem. "мм" is not accepted anywhere in these steps. Same root cause in lazy.py _typed_answer, which calls these parsers.
- Repro: uv run pytest -q tests/e2e/qa6/lang-number-input/test_qa6_lang_number_input_1.py (3 of 4 fail; the decimal-comma case passes)
- Evidence: 3 failed, 1 passed: parse_cm('60 см', 1000.0) -> None (expected 60.0); parse_pot('18 × 16 см') -> None; parse_cm('60см', 1000.0) -> None. Cause: sizes.py `_ONE = re.compile(rf"{_NUMBER}\s*(?:cm)?", re.IGNORECASE)` and `_POT` with the same `(?:cm)?` tail; lazy.py `_typed_answer` shows TYPED_HINT[kind] on None.
- Scratch test: tests/e2e/qa6/lang-number-input/test_qa6_lang_number_input_1.py
- Verifier (severity low): _ONE and _POT accept only Latin 'cm' after the number; Ukrainian hint tells the member to enter size in 'см', so '60 см' is refused with the hint shown again. Retry without unit works. 'мм' is not offered by the hints, so only 'см' needs support.
- Suggested fix: Change the unit tail in _POT and _ONE to (?:cm|см)? (Cyrillic с, м) with IGNORECASE; optionally accept Cyrillic 'х' there too. Add tests for '60 см', '60см', '18 × 16 см'.


## Rules
- Every finding gets a regression test in your own tests folder that fails before your fix and passes after. The scratch tests under `tests/e2e/qa6/` are evidence only: read them, do not edit or rely on them (they are deleted after this round). If a regression can only be shown through the e2e harness, say so under Requests and name the scratch test.
- If you judge a finding wrong after reading the code and contracts, do not change code for it: say why under Deviations, citing the contract.
- English output stays as it is except where the finding is about wrong English. Ukrainian texts follow `i18n.md` §7; the apostrophe is ʼ.
- Existing tests: change an assertion only when the finding shows the asserted behaviour is the defect; list each such change under Deviations.
- Run `uv run ruff check` and `uv run ruff format` on the files you changed only (never `--fix` over the whole of `src/plantnurse/bot`: three other agents edit other bot sub-packages now), `uv run mypy src/plantnurse/bot tests/bot`, and `uv run pytest -q tests/bot/plants` plus any other bot test file your change touches. The Chief runs the whole bot suite afterwards.
- Finish with the dev report format from CLAUDE.md.

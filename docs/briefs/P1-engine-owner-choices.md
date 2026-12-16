# P1 — Engine: owner choices after QA round 3 (2026-12-15)

Read /home/vaka/projects/plantnurse/CLAUDE.md first (rules for dev agents, report format). Other dev agents work at the same time in other packages: stay strictly inside the paths you own, run ruff format only on your own paths (never `ruff format src` or `tests` as a whole), and do not run `make check`. Every behaviour below gets a test that fails before your change and passes after. Never read secrets.

## Contracts
Changed today, tagged "(owner decision 2026-12-15, QA round 3 choices)": `docs/contracts/care-rules.md` §7 rules 5 and 11, §10 recurrence row, §11 rule 7 (Seasons); `docs/contracts/nudges.md` §7 rules 3 and 9; `docs/contracts/engine.md` §2 (`EvaluationState.humidity_need`, input hash) and §1 rule 13; `docs/contracts/domain.md` §8 (`cadence_chosen`). The Chief already added `humidity_need: HumidityNeed | None` to `EvaluationState` in `src/plantnurse/domain/engine.py` and to the fake engine (state and `chore_applies`).

## You own
`src/plantnurse/engine/**`, `tests/engine/**`, `tests/e2e/test_qa3_reask.py` (new), and (delegated for this task) `tests/fakes/engine.py`, `tests/contracts/engine.py`.

## Build
1. **No urgent alert for ride-along items.** `nudge_planning/planner.py` `escalate`: an occurrence of kind `photo_request` (risk and episode photos), `risk_fix`, `intake_question` or `seasonal_advice` never raises `overdue_trouble`. Chores and every other kind of a stressed or critical plant still escalate. Tests: each excluded kind, 2+ days past its original latest day on a stressed plant, raises nothing; a rotate chore and a watering on the same plant still raise. The episode-photo case the hunter found: /tmp/claude-1000/s/757701967501/scratchpad/qa3/h5 (NOTES.txt item F-F, run `ignall`).
2. **Humidity care only for medium and high humidity need.**
   - Fill `humidity_need` in `engine/evaluation/state.py` `core_state` like `misting_helps` (the profile's value when the class is known, else None).
   - Leave it out of `state_hash` so the update re-runs no AI decision; test that a state's hash is the same with and without the field.
   - `care_windows/planner.py` `_chore_applies`: humidity care applies in the heating season only when `humidity_need` is not `low` (None keeps today's behaviour).
   - A decision's extra task of kind `humidity_care` for a low-need plant creates nothing.
   - An open `humidity_care` occurrence of a low-need plant (recurrence or extra task) is superseded by the system at the next planning, so it never lapses and never raises a cadence question.
   - Report, without changing it, what happens today to an open humidity care item when the heating season ends.
   - Probe: /tmp/claude-1000/s/757701967501/scratchpad/qa3/h5/hum.py (F-J).
3. **Re-ask an unanswered cadence question.**
   - Every `set_chore_cadence` for a plant and kind (from the question or the Chores screen, Keep and an unchanged cadence included) writes `cadence_chosen:<plant_id>:<kind>` and drops a waiting `cadence_pending` for it.
   - At a lapse of a recurrence chore, a question waits when that plant and kind has no `cadence_chosen` and none is already waiting. It no longer matters whether it was delivered before (`cadence_asked` stays as it is: written on delivery or answer).
   - The cap of 2 per message, oldest first, the `sent`-delivery rule and the cut-over day are unchanged.
   - Purge removes `cadence_chosen` keys.
   - Tests: a delivered, unanswered question waits again at the chore's next lapse and is delivered again; a Keep answer, a Half answer and a Chores-screen change each stop any re-ask; an answer through an old message while a re-ask is waiting clears the waiting one; legacy state with `cadence_asked` and no `cadence_chosen` re-asks once at the next lapse.
4. **End-to-end test** `tests/e2e/test_qa3_reask.py` on the real engine, real services and the real bot sink (model it on `tests/e2e/test_qa3_lapse_flow.py`). A question is delivered to both members and not answered. The chore keeps being ignored until it lapses again, and the question appears in a later delivered care message. Answer it through the bot (Keep). The chore lapses a third time and no question appears.

## Acceptance
Tests for every item. `make check-scope PKG=engine`, then `uv run pytest -q -n 4 tests/contracts tests/e2e`.

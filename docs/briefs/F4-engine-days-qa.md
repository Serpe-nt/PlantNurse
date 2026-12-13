# F4 — Engine (care days, reminders) QA fixes (QA round 2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## Contracts
`docs/contracts/care-rules.md` §7 rule 1 (risk photos and risk fixes never make a care day alone; back-off for a healthy plant's open must-do item: care day on its latest day and the two days after, then every third day) and rule 5 (evening reminder includes a healthy plant's item only on its latest day). Marked "(owner decision 2026-12-13, QA ...)".

## You own
`src/plantnurse/engine/care_windows/care_days.py`, `src/plantnurse/engine/nudge_planning/**`, and NEW test files under `tests/engine/` (you may update existing tests under tests/engine/nudge_planning/ that assert the old behaviour, and say which). Another agent (F3) owns `engine/estimator/**`, `engine/care_windows/planner.py`, `part.py` and `constants.py` at the same time: do not edit those; if you need a constant, keep it in your own module with a one-line note. Chief-only: `domain/**`, `tests/fakes/**`, `tests/contracts/**`.

## Findings to fix
- Q17: optional items make a care day on their latest day (`care_days.py:19-21`, `reached_latest`). A risk photo is a `photo_request` of a healthy plant whose source ref starts with `risk_photo:` (care sets it); `risk_fix` items likewise never make a care day alone. They still appear in any care message that goes out.
- Q16: an ignored overdue item of a healthy plant brings a care message and an evening reminder every day (probe `/tmp/claude-1000/s/757701967501/scratchpad/qa-noise/probe_quiet.py`, long). Fix per §7 rules 1 and 5. Stressed and critical plants unchanged (escalation unchanged). Upcoming uses the same `care_days` function.

## Acceptance criteria
1. Tests: a household whose only open item is a risk photo or a risk fix gets no care message on its latest day; the item rides along on the next care day. A healthy plant's must-do watering ignored for 12 days makes care days on L, L+1, L+2, L+5, L+8, L+11 only, and evening reminders only on L. A stressed plant's item is unchanged (daily, escalates).
2. The one-care-message-per-day rule and existing nudge-planning tests still hold.

## Verification
`make check-scope PKG=engine` (about 7 minutes; F3 runs the same scope at the same time, so use `uv run pytest -q -n 2 tests/engine/nudge_planning tests/engine/care_windows <your new files>` while iterating and the full scope once at the end).

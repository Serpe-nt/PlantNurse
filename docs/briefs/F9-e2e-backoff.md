# F9 — e2e tests after the reminder back-off (QA round 2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## Contracts
`docs/contracts/care-rules.md` §7 rule 1 (a healthy plant's open must-do item makes a care day on its latest day and the two days after, then every third day) and rule 5 (the evening reminder includes a healthy plant's item only on its latest day). Owner decision 2026-12-13, QA Q16. The engine now implements this (`engine/care_windows/care_days.py`, `engine/nudge_planning/planner.py`).

## You own
`tests/e2e/care_nudges/test_u_timing.py`, `tests/e2e/care_nudges/test_w_health_rules.py`. Nothing else.

## Failures to fix (both assumed a care message or reminder every day)
1. `test_u_timing.py::test_a_late_care_message_is_not_followed_by_the_evening_reminder` (line ~94): the DAY2 "control" expects an evening reminder for the item carried over, but DAY2 is past the healthy plant's latest day, so rule 5 now sends none. Keep the test's point (the DAY1 3-hour gap suppresses the reminder; without the gap a reminder does go out): make the control show a reminder that the rules still send, for example with a stressed plant's item, or an item whose latest day is the control day. Do not weaken the DAY1 assertion.
2. `test_w_health_rules.py::test_the_monthly_report_is_a_screen_a_badge_and_one_line_never_its_own_message` (line ~391): expects a care message on JAN2, but the overdue items have backed off. The point is "the report line rides in the next care message": advance to the next care message whatever day it lands on (ask `Engine.upcoming` for `next_care_day`, or step days until one is released, bounded), then assert the one line.

## Acceptance criteria
Both tests pass and still test what they say. `uv run pytest -q -n 4 tests/e2e/care_nudges` passes.

## Verification
`uv run pytest -q -n 4 tests/e2e/care_nudges`.

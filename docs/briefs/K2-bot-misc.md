# K2 — Bot leftovers (QA round 3, 2026-12-14)

Read /home/vaka/projects/plantnurse/CLAUDE.md first (rules for dev agents, report format). Several dev agents work at the same time in other packages: stay strictly inside the paths you own, run ruff format only on your own paths (never `ruff format src` or `tests` as a whole), and do not run `make check`. Port every scenario named below into a regression test in the repository (it must fail before your change and pass after). Never read secrets.

## You own
`src/plantnurse/bot/**`, `tests/bot/**`.

## Items
1. `PHOTO_KEPT_LINE` ("The photo is saved on the plant. That request was already replaced.") is also shown when the request was completed, not replaced. Word it for both cases, e.g. "The photo is saved on the plant. That request is already closed."
2. Edit → Spot in a room with no window shows `NO_WINDOW_LINE` with only "I don't know" and "Not now", so nothing can be answered. In Edit, for a plant in a room with no window, do not offer the Spot button at all (or show it disabled with the line), and set nothing.
3. On the plant card's first-open lazy question, "Not now" on the Height question still goes on to ask the plant height. One "Not now" on the first screen puts off the whole question, as for the task-based question.
4. "Cancel" on a typed screen of the Add plant facts loop (plant height, pot size typed) was never checked: it must end only that question (as "Not now" would) or the loop as its label says, never lose answers already saved, and never leave a typing state that captures the next text. Check and fix; test.
5. Today screen and plant card: a room-pattern line whose plants are all archived (or that names no active plant) must not render as "()"; skip the line.

## Verification
`make check-scope PKG=bot`.

# P7b — Bot: fewer waits and less rendering per tap (2026-12-15)

Read /home/vaka/projects/plantnurse/CLAUDE.md first (rules for dev agents, report format). Other dev agents work at the same time in other packages: stay strictly inside the paths you own, run ruff format only on your own paths (never `ruff format src` or `tests` as a whole), and do not run `make check`. Every behaviour below gets a test that fails before your change and passes after. Never read secrets.

## Why
The owner finds the bot slow. The tap timing found these bot-side costs. Measurements: /tmp/claude-1000/s/757701967501/scratchpad/qa4/timing/ (summary.txt, profile.txt, tap_timing.py; run tap_timing.py with your tree as the code root to get before and after numbers).
- `bot/nudges/render.py:244` `item_shown` renders every care-message item twice, once to size pages and once to draw them. That doubles 2,454 `Inventory.plant` and 2,966 `Tasks.get` calls on the measured taps.
- A watering done from a care message edits the same page twice: the handler redraws it, then the `occurrence_resolved` event redraws it again. The second edit waits out the 1 s coalescing window (bot-framework §9.2 rule 2), so the final page lands about 1 s late. The setup question's final answer shows the same wait in 2 of 20 runs.
- The handler work waits for the `answerCallbackQuery` round trip before it starts.
- A 3-page care message sends page 1 only after all three pages are rendered.

## Contracts
`docs/contracts/bot-framework.md` §9.2 (render queue, coalescing) and the rule "Answer the callback first, then do the work"; `docs/contracts/nudges.md` §6 (paging, sized for the longest state, re-rendering).

## You own
`src/plantnurse/bot/**`, `tests/bot/**`.

## Build
1. **Render once.** Render each item once per page build, and batch the lookups (one `Inventory.plants()`, occurrences fetched together), so sizing and drawing share the work. Paging rules are unchanged: sized for the longest state, pinned pages.
2. **No double edit after one tap.** A tap's own redraw and the event's redraw of the same message become one edit, with no 1 s wait. Either skip a redraw whose rendered view equals the last one sent for that message, or let the event-driven redraw be the only one; pick the one that keeps every other copy (other members' pages) updated.
3. **Answer the callback without blocking the work.** The answer is still queued first in the chat's queue, so Telegram's order is unchanged, but the handler does not await its round trip before reading and rendering.
4. **Send page 1 of a multi-page message as soon as it is rendered.** Only if this fits the delivery rules: pages are pinned, and a retry numbers new pages after the highest recorded page. Skip this item if it fights them, and say why.
5. **Measure.** Report before and after medians for the Today, card, care-message item, watering (first change and all pages) and 3-page taps, including Telegram call counts and any 1 s waits left.

## Acceptance
Tests for items 1 to 4 (item 2: one edit per message per tap, no coalescing wait, on a fake clock). `make check-scope PKG=bot`, then `uv run pytest -q tests/e2e`.

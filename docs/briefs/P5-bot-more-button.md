# P5 — Bot: More button, Today rule, preview for the owner (2026-12-15)

Read /home/vaka/projects/plantnurse/CLAUDE.md first (rules for dev agents, report format). Other dev agents work at the same time in other packages: stay strictly inside the paths you own, run ruff format only on your own paths (never `ruff format src` or `tests` as a whole), and do not run `make check`. Every behaviour below gets a test that fails before your change and passes after. Never read secrets.

## Contracts
- `docs/contracts/nudges.md` §3 rules 1, 6 and 11 (new), §6 rule 4.
- `docs/contracts/bot-framework.md` §11 `today` (filtered by `Occurrence.on_today_list`).
- `docs/contracts/care-rules.md` §7 rule 2.
- Already in `domain/` (Chief): `MoreLink`, `RoomGroup.more`, `Occurrence.on_today_list`, `DEFAULTS.items_per_plant`.
- The engine fills `more` in a parallel task. Until then, build content by hand in tests.

## You own
`src/plantnurse/bot/**`, `tests/bot/**`.

## Build
1. **Render `RoomGroup.more`** in care messages and evening reminders.
   - One "More for <plant> (<n>)" button per `MoreLink`, in its room's section.
   - Items behind it are not numbered.
   - Paging sizes the button into the page (4,096 units, 100 buttons), and the link is pinned like an item (nudges §6 rule 4).
   - Callback data stays within 64 bytes.
2. **The More list.** The button opens a screen listing those items with current state (done by whom, claimed, snoozed), each with its usual button to the task sheet, and a Back.
   - Completing an item there re-renders the message page as for any other item.
   - The list shows exactly the pinned occurrences.
   - A purged plant or occurrence is handled as nudges §3 rule 10 says.
3. **Legacy content** without `more` renders exactly as before.
4. **Today screen:** leave out occurrences for which `on_today_list(today)` is false.
5. **Preview for the owner.** The owner said they do not know what a chore looks like when it comes. Write a script under `/tmp/claude-1000/s/757701967501/scratchpad/qa4/preview/` that uses the real renderers and the harness or fakes and writes `preview.txt`. Show each message's text as sent and its buttons as `[label]` rows, for:
   - (a) the owner's case: one plant (Schefflera) with a done watering, a soil check, rotate, clean leaves, pest check, repot check and humidity care, capped to 3 plus More;
   - (b) the More list it opens;
   - (c) a chore's task sheet (rotate, then clean leaves), before and after Done;
   - (d) a care message carrying two cadence questions, and the screen after tapping Keep and after tapping Stop.
   Report the path. Put the decisive scenarios into repo tests too.

## Acceptance
Tests for every item. `make check-scope PKG=bot`.

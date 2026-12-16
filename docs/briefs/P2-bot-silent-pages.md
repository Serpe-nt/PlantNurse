# P2 — Bot: silent later pages (2026-12-15)

Read /home/vaka/projects/plantnurse/CLAUDE.md first (rules for dev agents, report format). Other dev agents work at the same time in other packages: stay strictly inside the paths you own, run ruff format only on your own paths (never `ruff format src` or `tests` as a whole), and do not run `make check`. Every behaviour below gets a test that fails before your change and passes after. Never read secrets.

## Contracts
`docs/contracts/bot-framework.md` §9.2 (`TelegramOut.send(..., silent=False)`, rule 6), `docs/contracts/nudges.md` sink rule 3 (owner decision 2026-12-15, QA round 3 choices).

## You own
`src/plantnurse/bot/**`, `tests/bot/**`.

## Build
1. `TelegramOut.send` (`bot/ui/out.py`) takes `silent: bool = False`; `silent=True` sets `disable_notification` on the outgoing request (message and photo alike).
2. `send_view` (`bot/insights/rich.py`) takes `silent` and passes it on both paths: the plain send and the rich method. Check in the aiogram 3.34 source in the venv whether the rich method has `disable_notification`; if it has none, a silent page goes the plain way. Do not rely on memory for this.
3. The nudge sink (`bot/nudges/sink.py`) sends every nudge's pages with `page_no` > 1 silently (care messages and evening reminders), through either path. Page 1 notifies as before. A retry that sends only new pages after page 1 sends them silently.
4. Tests assert `disable_notification` on the actual outgoing Telegram method object: true for care-message pages 2 and up (plain and rich, and on a retry), unset or false for page 1, for an urgent alert and for a normal screen send. If the Telegram fake (`tests/fakes/telegram.py`) cannot show the field, say so under Requests and use a local stub meanwhile.

## Acceptance
`make check-scope PKG=bot`.

# I1-e2e: two languages, end to end

Track: e2e (dev-core). Part of the language work. Read `docs/briefs/I1-common.md` first: it holds the two-stage method and the rules that apply to this brief.

## You own
- `tests/e2e/**`

## Read
`CLAUDE.md`, `docs/briefs/I1-common.md`, `docs/contracts/i18n.md` (all of it), the contracts the tests touch.

All packages have their Ukrainian. This brief proves it works with the real packages together (`i18n.md` §8).

## Do
1. **Two members, two languages** (§8 rule 5): Alex English, Anna Ukrainian. Each gets the care message, the evening reminder and an urgent alert in their own language; a Done by Anna shows in English on Alex's copy, and Alex's Done in Ukrainian on Anna's.
2. **Ukrainian sweep with the real packages** (§8 rule 3): a household where every state that makes text is live at once (a hold, an alert, an open standing risk, a pest protocol, a recovery episode with a plan, an upgrade suggestion, a monthly report and its notice, a check wording with the gnat note, a room pattern, an estimate, a weather notice, a cadence question, a claim and a snooze). Walk every screen and message for the Ukrainian member, and draw the four images. No word in Latin letters except names, units, "OK" and codes.
3. **Settings change**: Anna switches to Ukrainian in Settings; her next screens, her commands and her menu button are Ukrainian; Alex's stay English.
4. **Translations**: with the scripted fake Claude client, a stored diagnosis is queued for Ukrainian when it is saved, the `ai.translate` job translates it, and Anna's next draw shows the Ukrainian; Alex sees English throughout; an English-only household makes no `translate` call.
5. **Limits in Ukrainian** for the care message, Today and the plant card at their largest.
5b. **Stale completion**: Anna taps Done on a watering the engine no longer advises; the AdviceChanged evidence she sees is Ukrainian (Tasks passes the acting member's language to `can_complete`). The art disclosure in Settings → Art is Ukrainian for Anna.
6. Fix the existing e2e tests that broke only because the language work changed something they rely on; list each with the reason. No other existing assertion changes.

## Acceptance
- The new tests pass; every existing e2e test passes.
- `uv run pytest -q tests/e2e` and `uv run ruff check tests/e2e`, `uv run mypy tests/e2e` clean.

## Notes
- The bot packages finished minutes ago and small review fixes may still land in `src/plantnurse/bot/plants`, `bot/chat` or `bot/nudges` while you start. If an e2e test fails inside those, re-run before you conclude.
- Names (plant, species, room, member) are never translated (i18n.md §5 rule 6).

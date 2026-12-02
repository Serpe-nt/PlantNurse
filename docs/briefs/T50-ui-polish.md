# T50 — Interface polish, stats, help, health surfaces

Track: bot · Agent: dev-bot · Order: 4 · Needs merged: T40, T44 · Builds against fakes of: care advisor, ledger queries, nudge store, render, art library, species knowledge, light and weather

## Goal

Take the bot from working to well-made: one look and one voice on every screen, facts and estimates told apart everywhere advice appears, the images in the right places, the plant-health surfaces (standing risks, best spot, the monthly health report), a Stats screen for the admin, art the admin has approved, and Help that a new member can follow and that says plainly where data goes.

If this brief proves too large for one session, the Lead may split it at this line: the consistency, wording and facts-versus-estimates passes, Help, loading states, the rich variant and the profile script (steps 1–3, 12–15) first; then the card, Light, History, room view, health report, Stats, art and settings (steps 4–11).

## You own

- `bot/insights/__init__.py` (you take over T13's stub and fill its `register_bot(ext)`), and new files `bot/insights/health_report.py`, `stats.py`, `help.py`, `light.py`, `history.py`, `art_settings.py`, `rich.py`
- `scripts/set_bot_profile.py`
- `tests/bot/insights/**`, and snapshot tests under `tests/bot/snapshots/**`
- You may refine any file under `bot/` for the consistency and wording passes; no registry edit is needed. Do not change behaviour that another bot task's tests assert, except wording those tests snapshot (update the snapshot and say so in your report).

## Read first

`CLAUDE.md`; `docs/contracts/bot-framework.md` (slots), `care-advisor.md` (standing risks, best spot, the monthly report), `ai-routes.md` (ledger-query protocol; species-knowledge protocol and its regenerate-with-note method), `nudges.md` (NudgeStore queries for nudge days), `render.md` (plant card, room map, sun chart, timeline images; Telegram file IDs), `art.md` (asset library, approval state, spend cap), `light-weather.md` (verdicts), `config.md` (capability flags, keys present, the soft spend threshold). T13's `bot/ui/` kit and its `care_message_lines` slot. The Bot API page for `sendRichMessage` and its input types before building the rich variant, and for `setMyName`, `setMyDescription`, `setMyShortDescription`, `setMyCommands`, and the profile-photo method.

## Build

Slots you fill: `routers`; `screens` (`health_report`, `stats`, `help`, `light`, `history`, `art_settings`); `home_menu` (Health report, Help; Stats admin-only); `home_checklist` (the "report ready" badge); `card_actions` (Light, History, This profile looks wrong); `room_actions` (map image). `care_message_lines` (the health-report line, which T40 renders).

1. **Consistency pass.** Every screen: title line, body, main action first, Back and the Home · Today · Add plant row in the same place. Keyboard intents everywhere (main, done, destructive, unavailable), never colour alone. One emoji vocabulary from the theme. No dead ends: every screen has Back or Home.
2. **Wording pass.** Short, warm, plain English. No jargon without a gloss ("daily light", never "DLI"). Every AI decision shows its one-line reason. Errors say what happened and what to do next. Button labels say what they do ("Mark 3 waterings done").
3. **Facts versus estimates, everywhere.** Wherever advice is shown (card, Today, care messages, sheets, Light, diagnosis cards), the observation behind it is shown and attributed ("Soil reported wet today at 07:55 by Anna"), and anything guessed is worded as an estimate ("probably dry by Thursday"). Thresholds from an unreviewed species profile and a height nobody entered carry "estimate".
4. **Plant card additions.** Standing risks from CareAdvisor, each with its plain explanation and its one-time fix, until resolved. The card image from Render (sent by stored Telegram file ID when one exists). **This profile looks wrong** (admin only): asks for a short note, then calls the species-knowledge protocol's regenerate-with-note method with it, showing the working state; the card then shows the new profile, still labelled as estimates until reviewed.
5. **Light screen (card action).** The sun chart image from Render; the verdict (too dark, low, good, very bright; scorch risk flag) in words; best-spot advice from CareAdvisor in words, including a stepped move when the new spot is much brighter, the spring-scorch warning, and the honest "No spot in your home is bright enough for this plant" case. In the dark months it only compares spots ("This is the brightest spot you have"). "Not available" without a city.
6. **History screen (card action).** The timeline image from Render and the care history list with readings, paged. The admin sees Void on any care entry or reading, at any age, which voids it through the Care protocol after a confirmation; voided entries stay listed and are marked "voided".
7. **Room view.** The room map image from Render on the room view.
8. **Health report.** A screen presenting CareAdvisor's monthly report: plants recovering, stable or declining; risks opened and closed; items done on time, late or skipped. When a new report exists, Home shows a "Report ready" badge for each member until they open it, and the next care message carries one line ("Your monthly plant report is ready — open it from Home."). It is never a message of its own.
9. **Stats (admin).** This month and last month, from the ledger-query protocol: spend by route and by model, token totals, cache-read share of input per route, messages resolved at each router stage, cost per plant, and each route's cache warning flag from the ledger queries, shown as a plain warning line. From NudgeStore: care days per week over the last eight weeks. From ArtLibrary: images generated against the cap (500). No figure is recomputed in a handler.
10. **Art (admin, in Settings → Art; hidden without a Meta key).** Pending assets are shown one at a time with Approve and Reject; only approved assets are ever used, on cards, onboarding and empty states, never on care messages. "Generate missing" and "Regenerate this one" each need a confirmation that says they spend Meta credit, with the count and cap shown. The plant-portrait option is shown unavailable with "Waiting for Meta's data-retention terms."
11. **Settings additions (admin).** New sections in T22's Settings: the soft spend threshold (off by default), a Household setting you only edit through the Household protocol (the ai track sends the admin notice when it is crossed); art as above.
12. **Help.** A short guided tour, reachable from Help, whose screens also replace the content of T22's welcome tour after joining (you may edit `bot/flows/join.py` for that), "What the icons mean", "How to check soil" (per growing medium, worded from CareAdvisor), and a "Your data" card that says:
    - Plant photos, plant chat and care context go to Anthropic; city coordinates go to Open-Meteo; scenery prompts go to Meta only while art is on; photos go to Pl@ntNet only while that switch is on.
    - A photo can be deleted by whoever sent it for 24 hours, or by the admin; the admin can archive or purge a plant; when a member is removed the admin can delete their chat history; their name stays on care history.
    - Backups keep deleted data for up to 14 days. Anthropic's retention follows its own policy.
    - "Weather history: generated using Copernicus Climate Change Service information."
13. **Loading, empty and error states** for every screen and flow: the working state for slow calls; an approved art illustration on empty states when one exists, text otherwise.
14. **Rich variant (behind the `rich_messages` flag).** A rich-message version of the care message and of the health report, built with `sendRichMessage`; on any API error it falls back to the HTML version for that send. Off by default.
15. **Bot profile script.** `scripts/set_bot_profile.py` sets the bot's name, description, short description, the command list (the same constant T13 uses) and, when an approved avatar asset exists, the profile photo. It reads the token from the environment, has a `--dry-run` that prints what it would set, and is run by the owner. Add one paragraph to its module docstring for the runbook.

## Acceptance criteria

All against the recording Telegram transport and protocol fakes.

- Snapshot tests of text and keyboard for every screen and flow step with `button_styles` and `rich_messages` each on and off.
- With 30 plants and maximum-length names, no message exceeds 4,096 and no caption 1,024 UTF-16 units, in the plain and rich variants.
- Every screen ends with the Home · Today · Add plant row and has Back or Home; every callback is answered.
- Snapshots show an attributed evidence line on guarded advice, "estimate" on an unreviewed threshold and on an unentered height.
- "This profile looks wrong" is visible only to the admin; it sends the typed note to the species-knowledge fake's regenerate-with-note method once; while that call is held open the screen shows the working line and the transport records repeated chat actions; a helper's crafted callback is refused.
- History: the admin's Void on a reading calls the Care fake's void once and the entry shows "voided"; a helper sees no Void and a crafted callback is refused.
- The card shows each standing risk from the CareAdvisor fake with its fix; a resolved risk disappears.
- Light: snapshots for a good spot, a stepped move, the no-adequate-spot case, a dark-month comparison and the no-city case.
- Health report: when the CareAdvisor fake has a new report, Home shows the badge for each member until that member opens the screen; the next care message contains exactly one report line; no `sendMessage` is ever made for the report alone.
- Stats figures equal a fixture ledger exactly, including cache-read share; a route whose fixture carries the cache warning flag shows the warning line; the nudge-day chart counts match a fixture NudgeStore; Stats is unreachable for a helper, including by crafted callback.
- Art: buttons are hidden without a Meta key; generation needs a confirmation that mentions Meta credit; an unapproved asset is never sent; Approve makes it usable; the portrait option is unavailable.
- Help's "Your data" card contains the provider paragraph, the deletion options, the 14-day backup line and the Copernicus acknowledgement (snapshot).
- A glossary test: no user-facing string outside Stats contains "DLI", "PPFD", "token", "prefix" or "cache".
- A second send of any rendered image uses the stored file ID.
- The rich variant falls back to HTML on a simulated API error, and no rich request is made with the flag off.
- `scripts/set_bot_profile.py --dry-run` prints the name, descriptions and commands and makes no network call.
- `make check-scope PKG=bot` passes.

## Out of scope

New features or care behaviour. Changes to services, engine, care advisor or AI behaviour: name them under Requests in your report.

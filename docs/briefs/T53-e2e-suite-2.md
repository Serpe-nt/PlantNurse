# T53 — End-to-end suite II

Track: integration · Agent: dev-core · Order: 2 (together with T52) · Needs merged: every track task · Builds against fakes of: the Claude client only

## Goal

Prove the rest of the finished system end to end: joining, the two-person run, conversations and routing, strangers, cost accounting, albums, message consistency, durability, photos, weather, light, the advice reference set and log hygiene. Also give everyone a realistic demo household, and write the checklist the owner walks through in Telegram after deploy. This task runs on `main` under the Chief Lead after every track has finished. T52 runs at the same time on disjoint files and covers care advice and nudge timing. You do not fix other packages: a scenario blocked by a defect elsewhere is marked blocked and reported.

If this proves too large for one session, the Chief Lead may split it at this line: T53a is the scenarios in `tests/e2e/system/`; T53b is `scripts/seed_demo.py` and `docs/ACCEPTANCE.md`.

## You own

`tests/e2e/system/**` (scenarios, their helpers and their fixtures), `scripts/seed_demo.py`, `docs/ACCEPTANCE.md`. T42's harness (`tests/e2e/harness.py`, `tests/e2e/conftest.py`, `tests/e2e/fixtures/**`, `tests/e2e/test_first_integration.py`) is read-only for you: if it lacks something, build a helper inside your folder on top of it, or request the change. T52 owns `tests/e2e/care_nudges/**`.

## Read first

All of `docs/contracts/`, especially `services.md`, `events.md`, `nudges.md`, `ai-routes.md`, `light-weather.md`, `web-api.md`, `bot-framework.md` and `care-rules.md`. Read only: `src/plantnurse/app.py`, `tests/e2e/harness.py`, `tests/e2e/test_first_integration.py`, `tests/fakes/**`, `tests/conftest.py`.

## Build

### 1. Harness use

Use T42's harness. Every package is merged now, so every harness switch must be `real`; the suite fails at start if any is `fake`. Only the Claude client, the Telegram transport, recorded Open-Meteo responses and the clock are fakes. Add fixtures under `tests/e2e/system/fixtures/` in Open-Meteo's format with UTC timestamps: a sunny June day, a December week, a rain week, and three years of archive hours for Berlin (52.52 N, 13.405 E).

### 2. Rules the scenarios check

Copied here so you need nothing else; if a contract states one differently, the contract wins and you note it.

- **Stale buttons.** A button re-checks current state before acting. If someone already handled the task it says who and offers "I watered it too" for a second real watering. If newer evidence changed the advice it shows the current position and offers "I already watered it", which records the watering. Real care is never refused.
- **Undo.** Ten minutes, by the same person or the admin, for care entries, readings and bulk batches: it voids the entry, reopens the occurrence with its original window (overdue if that window has passed), cancels any successor generated from the undone completion, and removes its effect on the estimator, since learning is derived from history. A second undo does nothing. The admin can void an entry or reading at any time. Bulk "Mark N waterings done" gets one Undo for the whole batch.
- **Leaving.** Removing a member takes effect at once: a member-removed event; their claims are released; their flow state and chat sessions are cleared; their existing bot messages are edited once to a "no longer a member" stub with no buttons; the admin chooses whether to purge their chat transcripts and summaries; their name stays on care history.
- **Routing a message to a plant.** Stage 1: a reply to a message mapped to exactly one plant goes to that plant, for that message only; the active plant does not change and the answer names the plant. Stage 2: the active plant. Stage 3: a name, nickname, species or room in the text. Stage 4: up to four candidates as a tap-to-pick list. Stage 5: no lexical candidate, the `router` route with the roster only. Stage 6: not about a plant, `general_chat`. Only messages about one plant for their whole life are mapped (diagnosis cards sent as their own message, chat answers, single-plant alerts); care messages and the navigation screen are never mapped, and a reply to one whose text names no plant gets a question offering the plants that message showed. Router stage counts are kept in `package_state` (owned by `ai`).
- **Chat requests.** Session idle limit 30 minutes; at its end `summarise` folds it into the rolling summary. At session start the exact text of the system block, route prompt, dossier and summary is stored and reused for every turn. A dossier or care-state change mid-session is appended as a system message after the latest user message; nothing earlier is rewritten. Earlier assistant turns are replayed as text only, without thinking blocks. Today's facts and the guarded advice are in a `role: "system"` message. When the plant has a watering or feeding hold, the finished answer goes through `guard_check`, and if it advises against the hold a correction line is appended. A refusal mid-stream discards the partial draft. A turn served by a fallback model ends the session.
- **Throttle.** Callbacks: one per second per member, extra taps answered and ignored. Texts are queued and handled in order, never dropped. Album parts are exempt.
- **Photos.** Metadata (including GPS) is stripped; the original is stored with working copies at 1568 px and 2576 px on the long edge and a thumbnail; bytes are stored once per hash; each intentional use is its own attachment; a transport retry is recognised by its operation ID. The uploader (for 24 hours) or the admin can delete a photo: the attachment goes, the stored image goes when no attachment uses it, and analyses built on it are discarded. Missing derived images are regenerated on read.
- **Late results.** A result about a plant is applied once if the plant's revision still matches; otherwise, or if the plant was archived, it is kept as dated history marked superseded.
- **Light.** Verdicts `too_dark`, `low`, `good`, `very_bright`, plus a scorch flag. Low light is judged on the mean of the six brightest months; in the dark months the bot only compares spots. A direct-sun hour needs the beam to reach the plant and DNI at least 120 W/m². Reflected room light is an additive term, so a spot with no view of the glass still gets light in a lit room.
- **Navigation screen.** One live screen per chat; if anything was sent after it, a new screen is sent and the old one is deleted if under 47 hours old, otherwise edited to a stub with no buttons.

### 3. Scenarios (`tests/e2e/system/test_<letter>_<name>.py`)

Each asserts on the database and on the recorded Telegram traffic, not only on message text.

**A. First week.** Admin onboarding; Anna joins by a one-time invite link (a second use is refused; a revoked pending invite is refused; a stranger without one gets one refusal). Three plants added by photo through lean intake (photo, candidates, room); "same as the last plant" pre-fills room, pot and medium. Days pass; a care message arrives in both chats only on care days; Anna answers an item and Alex's copy shows it done by Anna.

**E. Conversations and routing (A1, A4).** Chat about two plants exercising all six routing stages; a reply to a care message naming no plant gets the question with that message's plants; router stage counts in `package_state` match the stages exercised. Session expiry after 30 idle minutes runs `summarise`. On every recorded chat request: text-only replay with no thinking blocks; the stored system block and dossier text identical turn to turn within a session; a diagnosis landing mid-session appended as a system message after the latest user message with nothing earlier changed; today's facts and the guarded advice in a `role: "system"` message. A scripted answer advising watering during a watering hold triggers `guard_check` and gets a correction line. A refusal mid-stream discards the partial draft. A fallback-served turn ends the session. Show that the invariants check fails if a timestamp is put into the dossier: make the change temporarily, see the failure, revert, and describe it in the report.

**F. Stranger.** Messages, photos and callbacks from a non-member cause zero AI calls and zero database changes (row counts of every table compared), and one polite refusal.

**G. Cost accounting.** Ledger totals per route and model equal the fake client's scripted usage; plants with no new input caused no `daily_decision` call; crossing the spend soft threshold emits one spend-threshold-crossed event and one admin notice.

**H. The two-person run (release item 9).**
- *Tuesday morning.* The basil is Alex's active plant. Alex replies to the fern's diagnosis card; the note is saved on the fern and the active plant stays the basil. Alex records a ready reading for the critical calathea in Telegram; Anna records "Watered" through the Mini App. Alex taps the old action sheet: it shows the watering done by Anna and offers "I watered it too"; nothing is watered twice.
- *An old button after newer evidence.* For a plant whose advice changed after a newer reading elsewhere, the old "Watered" button offers "I already watered it", which records the watering.
- *Undo.* Anna completes a task by mistake and undoes it within 10 minutes: entry voided, occurrence reopened with its original window, successor cancelled, estimator back to its previous learned factor; a second undo does nothing. A mis-tapped reading is undone and the guard answer returns to what it was. A bulk "Mark 3 waterings done" is undone with one Undo. After 10 minutes Undo is refused; the admin can still void. The original completion callback replayed afterwards records nothing.
- *A Thursday follow-up.* A diagnosis stored on Tuesday creates its Thursday follow-up automatically (no accept step); the app crashes Wednesday night; on Thursday the follow-up is in the care message. A second diagnosis's follow-up cancelled from the plant card never appears.
- *A removed recipient.* A weekly photo request is queued for Anna; Anna is removed with her transcripts purged: claims released, flow state and sessions cleared, her messages stubbed once, her name kept on care history. She receives nothing further; Alex sees the photo request.
- *Late results.* A weekly review started before Alex corrects the fern's species arrives late, twice: the dossier keeps the correction and the late result is in history once, marked superseded.

**L. Albums and throttle (T7).** A six-photo album, with one update delivered twice: one plant, one `identify` call, six photo attachments. Three text messages sent within one second are all handled, in order. Three taps within one second on one button: the first acts, the others are answered and ignored.

**N. Consistency under edits (T1, T6).** A care message with long plant names and reasons, split into pages: each item stays on its page; after "done by" and claim lines are added every page still edits; when an edit is forced to fail, the item falls back to its compact form. A deleted Telegram message and a shelf-height change: Today, both chats and the history agree. A navigation screen that is no longer the latest message is replaced, and the old one deleted (under 47 h) or stubbed (older). Every message stays under 4,096 UTF-16 units and every caption under 1,024, including a page full of emoji.

**O. Durability.** A crash right after a care entry commits: on restart the other member's copy and the dossier are brought up to date from the outbox. A subscriber that fails once is retried. A crash between delivery to the first and the second member delivers the second after restart, once. A send that times out is recorded as uncertain and retried once.

**Q. Weather stays out of indoor care.** An all-indoor household through a rain week: no outdoor alert, no inferred event, no change to any watering estimate.

**R. Photos (T9, T20).** One image attached to two plants appears on both timelines from one stored image; the same upload retried with the same operation ID adds nothing; a photo sent as a file has its GPS stripped; the original and the 1568 px and 2576 px copies exist; the `diagnose` request carries the 2576 px copy byte for byte and `identify` the 1568 px copy. The uploader deletes a photo within 24 hours (and is refused after): the attachment goes, the image goes when no attachment uses it, and analyses built on it are discarded. An admin purge of a plant removes it and everything attached.

**X. Light (L1, L4, L6; release item 13).** With the canonical rooms: a spot with no view of any window in the sunlit living room is not `too_dark`; the east window's direct-sun hours all fall before solar noon, and a west-facing case's after; in December no plant that is adequate over the growing season opens a low-light risk, and the advice only compares spots.

**Y. Advice reference set (release item 14).** Run T51's recorded-replay mode (no network) and assert the report gives each score as a count out of a total and scores model output before and after guards separately. If T51 exposes no replay entry point, mark the scenario blocked.

**Z. Logs and private chats (release item 6).** Across your scenarios, captured logs contain none of the message texts, captions, chat answers or `initData` strings used, and no Telegram call went to a non-private chat other than the single "private chats only" notice.

### 4. Demo seed (`scripts/seed_demo.py`)

Extends the canonical household from `tests/fakes/household.py` (import it; do not copy it). Through the real services and protocols only, it creates the household, members and 12 plants; two weeks of care history with both times on every entry; readings of every medium's kind; an intake-reported watering on one plant; one diagnosis with a follow-up; one active pest protocol; standing risks; placeholder photos generated with Pillow; and a demo marker in `package_state`. A second run changes nothing. It refuses, with a non-zero exit and a clear message, a database that holds plants and no demo marker, and `ENV=production`, unless `--force` is given.

### 5. `docs/ACCEPTANCE.md`

A manual checklist for the owner, in the order they will meet things after deploy. Each item says what to do and what they should see. It must cover:

- **Setup:** BotFather (Mini App URL, menu button, "allow groups" off); `scripts/doctor.py` passing; `/healthz` green.
- **The five features:** (1) an inventory of every plant with species, room, exact position and height, pot and growing medium, health status, care history and dated photos; (2) an AI decision per plant, re-evaluated silently, with people messaged only when something needs doing, at most one care message a day, each member in their own private chat; (3) a sun model that estimates the light each plant receives and compares it with what the species needs; (4) per-plant AI conversations that send only that plant's context; (5) inline menus in private chat and a Mini App for the room map, sun charts and timelines.
- **Every screen:** Home (status counts, what is due, setup still missing, "report ready" badge); Today (due now, and Upcoming with the next care day and each plant's next expected action); Soil walk; Plants (paged; filters all / needs attention / by room); the plant card (photo, status, species, spot, light verdict, standing risks, next action) with Log care (water, feed, mist, rotate, clean, repot, pest check, new growth), Check soil, Ask, Diagnose, New photo, Light, History, Second opinion (admin), photo delete (uploader for 24 h, or admin), Edit / Move / Archive / Purge (admin; the member who added a plant may edit its facts for 24 h), and "This profile looks wrong" (admin); Rooms (list, room view, open in Mini App); Add plant (lean intake, single or "add several", balcony questions); Triage; Health report; Stats (admin: spend, cache reads per route, router stages, nudge days); My nudges (care messages on or off, urgent alerts on or off); Settings (admin: city, times, preferred care days, members and invites with Revoke, switches, art); Open app.
- **Mini App screens:** Dashboard; Room editor (at phone width, dragging does not close the app, unsaved edits survive reopening, helpers view only); Light heatmap with best spot; Plant detail; Sun chart; Timeline with compare slider.
- **Every plant-health rule:** fix causes before tuning watering (each standing risk on the card until resolved); light first (best spot in words, spring scorch warning, stepped moves, "nothing in the home is enough"); evidence before water (the check suits species and medium); start from what is known ("unknown" is valid, nothing invented, an intake-reported watering shown as reported); learn each plant (calibration, chronically wet, dries too fast); watering technique on the action sheet; recovery (staged plan, rescue plan for a critical plant, no feeding, repot only for the listed causes, keep in place two weeks, weekly photo); getting better (positive evidence, one level at a time, second opinion after a stall); pests (isolate, rounds, neighbour inspections, two clean inspections); seasons; the monthly report as a screen.
- **Household:** inviting a member, joining, revoking a pending invite, removing a member (their messages become stubs; optional transcript purge).
- **Daily use:** the first care message arriving only when something is due; answering as a helper and seeing the other copy update; Undo; claiming; snoozing; pausing your own nudges; a frost alert at night for a balcony plant; a soil check on a stressed plant; a dated follow-up; plant chat including a reply about a different plant; generated art if enabled (admin approval first).
- **Data and operations:** deleting a photo, purging a plant, purging a removed member's chats; Help's statements of which provider receives what, the deletion options, backup retention of 14 days, and the weather attributions "Weather data by Open-Meteo.com" and "Generated using Copernicus Climate Change Service information"; backup and restore from the runbook.

## Acceptance criteria

- `make check-scope PKG=e2e` passes. Your scenarios pass three runs in a row with identical recorded traffic and finish in under 2 minutes together.
- Every scenario A, E, F, G, H, L, N, O, Q, R, X, Y, Z exists and either passes or is marked `xfail(strict=True)` with a reason naming the defect and its owning package. The report lists every blocked scenario with the defect, the failing assertion and the owning track.
- The specific numbers hold: one `identify` call and six attachments for the album (L); three queued texts all handled (L); one stored image for the shared photo (R); zero AI calls and zero row changes for the stranger (F); ledger totals equal scripted usage (G).
- Scenario E's volatile-value demonstration is described in the report.
- The demo seed: two runs leave identical row counts; it refuses a non-demo database with plants, and `ENV=production`, without `--force`; it uses only service and protocol calls, no SQL.
- `docs/ACCEPTANCE.md` has an entry for each of the five features, every screen and Mini App screen, and every plant-health rule listed above, each with an action and an expected result.
- No file outside your owned paths is changed.

## Out of scope

Scenarios B, C, D, I, J, K, M, P, S, T, U, V, W (T52). Fixing defects in other packages: report them through a blocked scenario. Changes to T42's harness, `tests/fakes/`, `tests/contracts/`, `tests/conftest.py` or any `src/` package: request them. Live API tests. Anything on the VPS.

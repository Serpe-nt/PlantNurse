# PlantNurse — Implementation Plan

Version 2.0 · 2026-12-02 · Status: ready to build

**Changes in 2.0.** Applies all 105 findings of the Opus QA review (`docs/QA-opus-review.md`; finding IDs are cited as B, X, C, L, A, T). Also restructured, at the owner's request, so several Leads can build different parts in parallel (section 13). Main changes: one track per Lead in its own git worktree, a Chief Lead who owns everything shared, fakes plus conformance suites, and file-based requests (13.1–13.4); more contracts and a table-ownership rule (13.2, 4.4); large tasks split (13.5); scoped checks (13.4); soil readings by species class and growing medium (8.2, 8.7); corrected watering windows and at most one care message per person per day (8.3); undo for readings, bounded snooze, safer claims (8.4); additive room-reflection term, light classes mapped in code, UTC weather, defined room frame (section 6); per-route cache policy, text-only chat replay, guard context in system messages, revised cost (section 9); a process supervisor, single-instance lock, header authentication, data deletion, lean intake (4.1, 5.5, 5.7, 5.8, 11, 12); a defaults table (section 18).

**Who reads what.** Every Lead (Opus 5.5, extra-high effort) reads this whole file once, then works from section 13: the Chief Lead from all of it, a Track Lead from its own track. Dev agents (Sonnet 5.5, high effort) do not read this file: each gets one brief from `docs/briefs/`, plus `CLAUDE.md` and the contracts the Chief Lead writes in the foundation phase. Briefs are self-contained and never send a dev here. Start instructions are in `KICKOFF.md`.

---

## 1. What we are building

A Telegram bot for one household that keeps 10–30 indoor and balcony plants alive. Several plants are dying now and most species are unidentified, so the bot must identify plants from photos, diagnose them, and then run their care.

1. An inventory of every plant with species, room, exact position and height, pot and growing medium, health status, care history and dated photos.
2. An AI decision per plant (water, check first, skip, or alert), re-evaluated silently whenever the plant is due or new evidence arrives. People are messaged only when something needs doing, at most once a day: one care message on the right day for healthy plants, with plants in trouble included as often as they need. Messages go to each member's own private chat with the bot. There is no group chat.
3. A sun model that places the home on the globe, models each window, and estimates the light every plant actually receives, compared with what its species needs.
4. Per-plant AI conversations that send only that plant's context, built so stored knowledge is reused and the API prompt cache is used where it pays.
5. App-like inline menus in private chat, and a Mini App for the room map, sun charts and timelines.

## 2. Decisions from the planning interview

| Topic | Decision |
|---|---|
| Hosting | Owner's existing VPS, Docker already running there |
| Public address | `plantnurse.built2spark.com`; host Nginx routes by subdomain and terminates origin TLS (strict); Cloudflare proxy in front. The build ships an Nginx `sites-available` file. |
| Stack | Python + aiogram 3 |
| Users | Owner plus household. Owner is admin; others are helpers (view, log care, answer nudges, send photos, chat). |
| Chats | Private chats only. Every person has their own chat with the bot; no group chat is used anywhere. |
| Joining | One-time invite link the admin creates in Settings: single use, expires after 48 hours; pending invites can be revoked; the admin can remove members. |
| Language | English only |
| Scale | 10–30 plants |
| Species knowledge | Mostly unknown: photo identification is the main way plants enter the system |
| Photos | Identification, diagnosis, and a stored timeline per plant |
| Tracked state | Pot and medium, health log, care history, growth and photos |
| Watering logic | AI decides, re-evaluating each plant when it is due or when evidence changes. Evaluation is silent unless action is needed. |
| Nudges | Need-based, never a fixed daily message, and at most one care message per person per day. Healthy plants: on the day care is due, with neighbouring due dates combined. Plants in bad shape, or one that drinks more: included as often as they need. Urgent alerts are separate. Whoever acts first clears the item for everyone. |
| Nudge reply | The buttons match the task. Stressed, critical, new and calibrating plants are checked before watering. |
| Other care | Feeding, humidity care, rotating and leaf cleaning, repot and pest checks |
| Sun model | Window geometry: direction, size, depth, floor, obstructions; plant position and height |
| Location | City name only (geocoded to the city centre) |
| Weather | Live, from Open-Meteo |
| Special conditions | Some balcony or outdoor plants. No grow lights, no curtain modelling, no lux calibration. |
| Routing | Menu pick plus smart router |
| Bot models | Sonnet 5.5 for routine work, Opus 5.5 escalation for critical plants |
| AI budget | No hard cap; spend is reported |
| Chat memory | Per-plant dossier plus rolling summary |
| Menus | Inline app-like menus plus a Mini App |
| Visuals | Plant card, room map, sun charts, health timeline |
| Generated art | Meta's image model for decorative art only, on the owner's API credit. Anything carrying data is code-rendered. |
| Delivery | One release |
| Plan packaging | This plan, agent definitions, a brief per dev task, a kickoff prompt |
| Build | Several Opus 5.5 Leads at extra-high effort working in parallel, one per track, each in its own git worktree with its own Sonnet 5.5 devs at high effort; a Chief Lead owns the shared contracts and merges; a reviewer agent per task |

## 3. Planner assumptions (the owner can veto any before kickoff)

| # | Assumption | Why |
|---|---|---|
| A1 | One container, one Python process running the bot (long polling), the scheduler and the Mini App API; SQLite in WAL mode. A lock file refuses a second instance, and the process exits if any of its three loops dies so Docker restarts it | Right-sized for one household; Docker restarts on exit, not on "unhealthy" (T2, T3) |
| A2 | Long polling, not webhooks | The only public route is the Mini App |
| A3 | Each member gets their own copy of every nudge and can pause their own. An action by one member updates every copy. The bot is set in BotFather not to join groups; if it ends up in one it says once that it works in private chats only | Owner's requirement |
| A4 | Members join by one-time invite link (confirmed by the owner) | — |
| A5 | A silent morning evaluation asks the AI only about plants due for review or whose inputs changed. It never sends a message by itself | Cuts calls and noise |
| A6 | A coded estimator is the AI's prior and the fallback when the API is unavailable. What it has learned about a plant is derived from history, so undoing an entry also undoes its effect | Nudges must still fire during an outage (C10) |
| A7 | Guards in code override the AI everywhere advice appears | Overwatering is the likeliest killer |
| A8 | The router calls a model only when code and a tap-to-pick list cannot resolve the plant | — |
| A9 | Photos are stored on the VPS with metadata stripped and are sent to the Anthropic API. Pl@ntNet needs both a key and a switch, off by default | Privacy (T20) |
| A10 | Care message at 08:00 on care days only; evening reminder at 19:00 only if must-do items are open; quiet hours 22:00–07:00; nothing routine is sent after 20:00 | Defaults in section 18 |
| A11 | Mini App: Vite + TypeScript + Preact | — |
| A12 | Devs never commit and run scoped checks. Each Track Lead commits to its own branch; only the Chief Lead merges to `main` and runs the full check there | Parallel Leads must not collide (B3) |
| A26 | Five tracks plus the Chief: core, light, ai, bot, web-ops. A Lead may take more than one track, and a single Lead can run everything in track order | The owner asked for parallel Leads; the structure still works with fewer |
| A13 | Python 3.13 | — |
| A14 | A day is a care day only when some item reaches the end of its window; everything inside its window rides along | Fewest messages without lateness |
| A15 | At most one care message per member per day. Check-ins for plants in trouble are a section of that message, not separate pings. Only urgent alerts and the evening reminder are extra | Owner dislikes frequent messages (C8) |
| A16 | After seven silent days with nothing overdue, one short "all good" note. Can be switched off | Silence should not look like a dead bot |
| A17 | A new plant is calibrated over its first three watering cycles with one extra check per cycle; at most five calibration checks are asked on any day | Learn the drying rate without flooding (C8) |
| A18 | Misting reminders only where the species profile says misting helps | — |
| A19 | No grow-light modelling and no hardware soil sensors | Out of scope |
| A20 | Outdoor features are inert until a plant is marked outdoor; rain exposure is set per pot | — |
| A21 | A shared watering can be claimed with "I'll water this" | Avoids double watering |
| A22 | Chat replays earlier answers as text only, without the model's thinking blocks | Removes a class of API errors for little quality cost (A1, A13) |
| A23 | The AI classifies a species' light need into one of five classes; code maps classes to thresholds | Model-generated light numbers are unreliable (L3) |
| A24 | Add plant asks every fact right after the room, one screen each, each skippable; a skipped fact is asked later, one at a time (owner decision 2026-12-12), replacing "photo and room first, other facts later" | The owner wants the facts at setup; Skip keeps thirty plants quick (T5) |
| A25 | Care messages carry no banner image; generated art is used on cards, onboarding and empty states, and each asset is approved by the admin before use | Simpler nudges (T19) |

## 4. Architecture

### 4.1 Runtime shape

```
Telegram  <-- long polling -->  +---------------------------------------------+
                                | plantnurse container (one asyncio process)   |
Browser/Telegram Mini App       |  app.py   supervisor: lock, start, stop      |
  -> Cloudflare -> host Nginx ->|  web/     FastAPI: /api, /app, /healthz      |
     (plantnurse.built2spark.com)|  bot/     aiogram dispatcher                 |
                                |  engine/  scheduler, evaluation, planning    |
Anthropic API  <----------------|  ai/      gateway, routes, cache policy      |
Open-Meteo     <----------------|  weather/ light/ render/ care/ services/     |
Meta image API <----------------|  art/                                        |
                                +----------------------+------------------------+
                                    /data volume: plantnurse.sqlite3, photos/,
                                    render/, art/, backups/, plantnurse.lock
```

- **Supervisor.** `app.py` takes an exclusive lock on `/data/plantnurse.lock`, runs migrations (after a pre-migration backup when the schema will change), then starts polling, the scheduler and the web server. If any of the three ends, the process stops the others and exits non-zero. One signal handler performs shutdown in order: polling, scheduler, web, database. aiogram and uvicorn run with their own signal handlers off.
- **Health.** `/healthz` is green only if the last successful `getUpdates` and the last scheduler tick are each under two minutes old and the database answers. In offline mode the polling part reports "offline" and does not turn the check red. The heartbeat accessor, the backup function and a development-only fault hook (ends one loop on request, `ENV=dev` only, so the supervisor can be tested from outside) are defined in `app.md`.
- **Single instance.** A second process cannot take the lock. A polling conflict (HTTP 409) is fatal with a clear log line. `make run` refuses to start outside `ENV=dev`.
- **Composition.** Every package exports `register(container)`, which adds its event subscribers, scheduler jobs, bot handlers and web routers. The container carries the job registry, so a package registers a job without depending on the engine, which only runs them. Where several tasks build one package, the first task's `register` discovers sub-modules (a wiring folder, or named sub-packages), and each later task owns its own module there and never edits the first task's files. `build_app(settings, clock, telegram_transport, ai_client)` builds the whole application, so tests start the real thing with fakes at the edges.
- **Offline mode.** `TELEGRAM_OFFLINE=1` starts web and scheduler without polling, for local health checks.

### 4.2 Stack

| Concern | Choice |
|---|---|
| Language | Python 3.13, managed with `uv` |
| Telegram | aiogram 3.34.x (Bot API 10.5) |
| AI | Official `anthropic` Python SDK, `AsyncAnthropic`, latest stable at build time |
| Database | SQLite (WAL) via SQLAlchemy 2 async + aiosqlite, Alembic |
| Web API | FastAPI + uvicorn |
| Solar geometry | pvlib 0.16.x (solar position, extraterrestrial radiation, incidence modifier) + NumPy |
| Weather | Open-Meteo forecast, archive and geocoding APIs over httpx |
| Images (data visuals) | matplotlib + Pillow |
| Generated art (optional) | Meta Muse Image over httpx behind a provider interface |
| Text matching | rapidfuzz |
| Mini App | Vite + TypeScript + Preact, `telegram-web-app.js` |
| Quality | ruff, mypy, pytest, pytest-asyncio, time-machine, hypothesis, pytest-socket, vitest |
| Packaging | Multi-stage Dockerfile, `compose.yaml`, host Nginx site file |

### 4.3 Repository layout and ownership

```
PLAN.md  CLAUDE.md  KICKOFF.md
.claude/agents/            dev-core, dev-bot, dev-ai, dev-sun, dev-web, dev-ops, reviewer
docs/contracts/            written by the Chief Lead in the foundation phase
docs/briefs/               one brief per dev task
docs/status/<track>.md     one status file per Lead, written only by that Lead
docs/requests/             requests from tracks to the Chief
src/plantnurse/
  app.py config.py clock.py events.py logging.py   Chief-only after the foundation (built by T01)
  db/  domain/             Chief-only after the foundation (built by T02)
  services/                dev-core   people, inventory, care, health, tasks, photos, notes, message map
  engine/                  dev-core   scheduler, estimator, evaluation, guards, windows, nudge planning
  care/                    dev-core   plant-health rules
  light/  weather/  render/  art/   dev-sun
  ai/                      dev-ai
  bot/                     dev-bot
  web/                     dev-web
webapp/                    dev-web
deploy/  Dockerfile  compose.yaml   dev-ops
scripts/                   one owner per file, named in the briefs
tests/fakes/  tests/contracts/  tests/conftest.py     Chief-only after the foundation (built by T03 and T04)
tests/<package>/           the dev who owns the package
```

- A dev edits only the paths its brief lists. Each brief owns its package's `__init__.py` files and `tests/<package>/conftest.py`.
- **Chief-only after the foundation:** every file the foundation tasks (T01–T04) create, and `docs/contracts/**`. That includes `pyproject.toml`, `uv.lock`, `Makefile`, `alembic.ini`, `.env.example`, the top-level modules of `src/plantnurse/` (`app.py`, `config.py`, `clock.py`, `events.py`, `logging.py`, and the container, supervisor, health and state modules), `db/**`, `domain/**`, `tests/fakes/**`, `tests/contracts/**` and `tests/conftest.py`. A dev that needs a change there says so in its report, and its Track Lead files a request (13.4).

### 4.4 Data model and table ownership

Every table has exactly one owning package. Only the owner reads or writes it with SQL; every other package goes through the owner's protocol. Exact columns are fixed by the Chief Lead in `docs/contracts/domain.md`.

| Owner | Tables | Protocols others use |
|---|---|---|
| foundation (T01) | `outbox`, `package_state` (per-package key-value store for small private state, such as counters with no table of their own) | events API, state API |
| services | `users` (role, nudge switches), `invites`, `household`, `locations` | Users, Household |
| services | `rooms`, `windows` (wall, offset, size, sill, reveal depth, glazing preset, glazed fraction, opens-for-airing, obstruction profile, overhang), `plants` (species link and confidence, growing medium, pot facts, flags, status, canopy height and width, revision, care-state revision, new-to-home date), `plant_placements` (dated) | Inventory |
| services | `care_events` (happened-at, recorded-at, approximate flag, origin, member, task occurrence, batch, voided), `soil_readings` (same times and attribution, check kind, level, ready-to-water flag, voided), `environment_events`, `growth_entries`, `health_log`, `symptoms`, `diagnoses` (issue key, follow-up), `notes` | Care, Health, Notes |
| services | `task_occurrences` (kind, plant, window, state, snoozed-until, completed-by, claim, batch, origin, predecessor) | Tasks |
| services | `photo_blobs` (bytes once per hash, metadata stripped), `photo_attachments` (plant, date, source, album, view type, operation ID) | Photos |
| services | `message_plants` (chat + message → plant) | MessageMap |
| weather | `weather_hourly`, `weather_archive_hourly`, `sun_positions`, `light_tables`, `room_light_tables`, `light_daily`, `light_monthly`, `heatmaps` | Weather (with geocoding), Light |
| engine | `decisions`, `evaluation_progress`, `job_runs`, `nudges` (one per logical message), `nudge_pages` (per recipient per page: chat, message ID, items), `deliveries` (per recipient: pending, sent, uncertain, failed, skipped) | Engine, NudgeStore |
| care | `standing_risks`, `care_protocols` (pest and recovery state) | CareAdvisor |
| ai | `species_profiles`, `species_synonyms`, `analyses`, `dossiers`, `conversations` (one per member per plant; exactly one general conversation per member, by a partial unique index), `messages`, `ai_calls` | PlantIntelligence, DecisionAdvisor, Chat, Router, Ledger |
| render | `render_cache` | Render |
| art | `art_assets` (with approval state) | ArtLibrary |
| bot | `fsm_state` | — |

Task occurrence origins: decision, ready reading, recurrence, calibration, first check, diagnosis follow-up, rescue checkpoint, risk fix, pest protocol, seasonal advice, photo request, intake question. Care entry origins: task, logged directly, bulk, intake (reported, approximate, starts no cycle). All timestamps are stored in UTC and shown in the household time zone.

**Schema changes after the foundation.** A dev that needs a column or table that does not exist keeps the data in `package_state` and says so in its report; its Track Lead files a request. The Chief Lead decides at the next integration pass whether to promote it to a real table, writes the migration, and updates the fakes and conformance suites in the same commit.

## 5. Telegram experience

### 5.1 One surface: each person's private chat

Every household member talks to the bot in their own private chat, and the bot keeps those chats in step.

| In each private chat | Notes |
|---|---|
| Menus, adding plants, photos, plant chat, Mini App | One "screen" message that redraws in place |
| Care messages, evening reminders, urgent alerts | Pushed only when something needs doing; each member gets their own copy |
| Shared state | When one member acts on an item, every copy shows it done and by whom |

**Joining.** The admin creates a one-time invite link and forwards it; the new member opens it and presses Start. Settings lists pending invites with Revoke. Codes are at least 128 random bits, base64url without padding, under 60 characters (Telegram allows 64 of `A–Z a–z 0–9 _ -`). Anyone without a valid invite gets one polite refusal, at most once a day, and nothing is stored about them.

**Leaving.** Removing a member takes effect at once: their claims are released, their flow state and chat sessions are cleared, and their existing bot messages are edited once to a "no longer a member" stub with no buttons.

### 5.2 Screen map (private chat)

```
Home                 status counts, what is due, setup still missing, "report ready" badge
 |- Today            what is due now, plus Upcoming: next care day and each plant's next expected action
 |- Soil walk        one row per plant in a room, with reading buttons (5.7)
 |- Plants           paged list, filters: all / needs attention / by room
 |    '- Plant card  photo, status, species, spot, light verdict, standing risks, next action
 |         |- Log care (water, feed, mist, rotate, clean, repot, pest check, new growth)
 |         |- Check soil      |- Ask (plant chat)      |- Diagnose      |- New photo
 |         |- Light (sun chart image, best-spot advice)      |- History / timeline
 |         |- Second opinion (admin)      |- Photos: delete (uploader for 24 h, or admin)
 |         '- Edit / Move / Archive / Purge (admin; the member who added a plant may edit its facts for 24 h)
 |- Rooms            room list -> room view (map image) -> open in Mini App
 |- Add plant        lean intake, single or "add several"
 |- Triage           plants ordered by severity
 |- Health report    monthly: recovering, stable, declining, open risks
 |- Stats            (admin) spend, cache reads per route, router stages, nudge days
 |- My nudges        (every member) care messages on or off, urgent alerts on or off
 |- Settings         (admin) city, times, preferred care days, members and invites, switches, art
 '- Open app         Mini App
```

### 5.3 Interface rules

- **Navigation screen.** One live screen message per private chat. If it is still the latest message in the chat, edit it in place. If anything was sent after it, send a new screen and retire the old one: delete it if it is comfortably inside Telegram's 48-hour limit for deletion (under 47 hours), otherwise edit it to a one-line stub with no buttons (T6). A text screen can become a photo screen by a media edit; a photo screen cannot become a text screen by an edit, so that change always sends a new screen.
- The bottom shortcut row (Home, Today, Add plant) is an inline row on every screen. No reply keyboard is used.
- Every callback is answered first, then the work is done (T12). Callback payloads stay within 64 bytes and carry identifiers, never positions.
- **Lengths.** One function measures rendered text in UTF-16 code units after HTML parsing; limits are 4,096 for messages and 1,024 for captions (T18).
- **Render queue.** Edits to a chat go through a per-chat queue that coalesces to the latest state within about a second and honours Telegram's retry-after (T12).
- Button colour marks the main action, completion and destructive actions; unavailable actions are disabled. Colour is never the only signal.
- Plain HTML is the baseline. Button styles, streamed drafts and rich messages each sit behind a capability flag with a fallback.
- Facts and estimates are told apart wherever advice is shown: "Soil reported wet today at 07:55 by Anna" is a fact; "probably dry by Thursday" is an estimate. Thresholds from an unreviewed species profile and a height nobody entered are labelled as estimates.

### 5.4 Nudges: only when something needs doing, at most once a day

| Message | When | Switch |
|---|---|---|
| Care message | Only on a care day (8.3), at the care-round time. Holds everything eligible that day, including check-ins for plants in trouble and any photo request. One per member per day. | Care messages |
| Evening reminder | Only if must-do items are still open, and not within three hours of a late care message | Care messages |
| Urgent alert | Frost within 12 hours, an overdue critical plant, pests found next to other plants | Urgent alerts |
| Quiet-week note | After seven days with no message, and only if nothing is overdue: "All good. Next care day is likely Thursday (6 plants)." Overdue items are never reported this way; they go through reminders, escalation and the admin notice. | Care messages, and a household on/off setting |
| Claim question | To the claimant only, when their "I'll water this" claim expires: "Did you water it?" | Care messages |
| Admin notice | Spend above the soft threshold; a must-do item with no eligible recipient for 48 hours; a system problem | Admin only, always on |

The Today screen always shows Upcoming, so anyone can see the next care day without being messaged. The monthly health report is a screen with a Home badge and one line in the next care message; it is never a message of its own (C17).

**A care message looks like this:**

```
Plant round - Tue 1 Dec
Overcast, 4 C, low-light day

Living room
 1. Monstera - water. About 400 ml, soak and drain. Top soil dry for 3 days (estimate).
 2. Ficus - quarter turn.
Bedroom
 3. Calathea (critical) - check the top 2 cm first.
Kitchen
 4. Basil - water.

[1] [2] [3] [4]   [Mark 2 waterings done]   [Open app]
```

- Items are ordered by room so the round is one walk through the home.
- Tapping an item turns the message into the action sheet for that task, with Back. The sheet depends on the kind of task and, for watering and checks, on the growing medium (8.7):

  | Task | Responses | What is recorded |
  |---|---|---|
  | Watering | Watered · Not yet: still moist · Not yet: wet · I'll water this · Snooze (where allowed) | Watered: a watering. Not yet: a reading, and the task is re-dated from the estimator. |
  | Check (stressed, critical, new or calibrating plants) | Three readings worded for the species and medium (8.2) | A reading only. A ready reading opens a must-do watering for today and offers Watered. |
  | Rotate, clean leaves, feed | Done · Snooze | That kind of care |
  | Pest check, repot check | Nothing found · Found something | The check; "found something" opens a diagnosis |
  | Follow-up, rescue checkpoint | The observation it asks for, including "new growth" and "symptom gone" | That observation |
  | Photo request | Send photo · Not now | The photo |
  | Alert | Acknowledge, or the relevant action | The acknowledgement or action |

- After any completion or reading, Undo is offered for ten minutes.
- **Stale buttons.** A button re-checks current state before acting. If someone already handled the task it says who, and offers "I watered it too" for a second real watering. If newer evidence changed the advice it shows the current position and offers "I already watered it", which records the watering. Real care is never refused (C15).
- **Bulk.** "Mark N waterings done" covers watering tasks only, previews the plants, re-checks each at confirmation, and gets one Undo for the whole batch.
- **Claim.** "I'll water this" shows "Anna is on it" everywhere. When the claim expires, only Anna is asked "Did you water it?"; until she answers, others see "claimed, not confirmed". A not-ready reading or her removal cancels the claim. Claimed must-do items still appear in the evening reminder.
- **Paging.** Long messages are split by rendered length. Each item is pinned to its page when sent, and pages are sized for the longest state an item can reach (done-by line, claim line), so later edits always fit. If an edit still fails, the item falls back to a compact form (T1).
- Rendering any nudge makes no AI call.

### 5.5 Mini App

Served at `https://plantnurse.built2spark.com/app/`, API under `/api/`.

- **Authentication.** Telegram `initData` travels only in an `Authorization: tma <initData>` header, never in a URL or cookie. It is validated on every request (HMAC-SHA-256 keyed from the bot token with the constant `WebAppData`, constant-time comparison, freshness of 24 hours), then membership and role are checked. Images are fetched with the header and shown as blob URLs, so no credential reaches a log (T4).
- **Same rules as Telegram.** Every completion carries the care-state revision the screen showed and goes through the engine's guard check. Each kind of task offers only its own responses.

| Screen | Content |
|---|---|
| Dashboard | What is due, Upcoming strip for two weeks, weather, plants needing attention |
| Room editor | Top-down room: size, compass rotation, windows (width, height, sill, depth of the reveal, glazing, obstruction), plants with height. Drag or type numbers. Vertical swipes are disabled so dragging does not close the app; unsaved edits are kept locally and restored if the session has to be reopened. Works at 360 px width. Admin edits; helpers view. |
| Light heatmap | Daily light across candidate spots for a month, with spots that suit a chosen plant highlighted |
| Plant detail | Facts, light verdict, standing risks, care history, quick care logging |
| Sun chart | Light through the year against the species' thresholds, plus direct-sun hours |
| Timeline | Dated photo strip with a compare slider and status ribbon |

### 5.6 Generated art (optional, Meta Muse Image)

Generated images never carry text, numbers or data; code composites those. The library is a small fixed set generated once: one illustration per species in the inventory, interface illustrations for onboarding and empty states, card backdrops, avatar and splash candidates. Each asset is shown to the admin for approval before it is used. A spend guard caps generation (default 500 images). Prompts contain species names and generic scenery only. The "plant portrait" option (a stylised edit of a household photo) stays unavailable until Meta's retention terms are confirmed and quoted in its description. With no Meta key, everything falls back to the built-in flat style.

### 5.7 Getting thirty plants in without four hundred taps

- **Lean intake.** Photo → species candidates → room. That creates the plant. Nickname defaults to the species or "Plant 7" and can be changed later. "Same as the last plant" pre-fills room, pot and medium.
- **Lazy facts.** Spot, height, pot, medium, last watering and "new to the home" are asked in Add plant right after the room, one screen each, with Skip on each (owner decision 2026-12-12). A fact skipped there, or not reached, is asked later, one question at a time, either as an "intake question" item riding in a care message or when the card is first opened. A plant is usable for care from the moment it exists.
- **Soil walk.** A screen per room with one row per plant and that plant's three reading buttons. Each tap is its own reading for its own plant, so the no-bulk rule for readings stands. The first care message after onboarding links to it instead of listing thirty separate checks.
- **Add without a photo.** A typed name creates a plant when identification or the city lookup is unavailable.
- Nothing is invented: "I don't know" is valid for species, medium and last watering. A last watering the member does report is stored as an approximate entry with origin "intake": it seeds the estimator and is shown as reported, but it starts no care cycle and is not counted as care done in the app.
- **Balcony and outdoor spots.** The chat asks three things: which way it faces, whether there is a slab or balcony above, and what the railing is (solid, glass, open). That is enough for the outdoor light model; the Mini App room editor refines it.
- "This profile looks wrong" on a plant card (admin) regenerates the species profile with the admin's note.

### 5.8 Deleting data

- **Photo.** The member who uploaded it (for 24 hours) or the admin can delete a photo. The attachment goes; the stored image goes when no attachment still uses it; analyses built on it are discarded.
- **Plant.** Archive hides it. Purge (admin) removes the plant and everything attached to it.
- **Member.** On removal the admin chooses whether to purge that member's chat transcripts and summaries. Their name stays on care history.
- Help states that backups keep deleted data for up to 14 days and that Anthropic's retention follows its own policy.

## 6. Sun and light model

**Goal:** for each plant, estimate daily light, hours of direct sun and peak intensity, and say whether the spot is too dark, low, good, or very bright, with a separate scorch warning.

**Room frame (fixed convention).** A room is a rectangle. Its rotation is the compass azimuth of its +y axis. The +x axis is +y turned 90° clockwise seen from above, and z is up, so a room with rotation 0 has +y north and +x east. Walls are named by outward normal: A (+y, azimuth = rotation), B (+x, rotation + 90°), C (−y, rotation + 180°), D (−x, rotation + 270°). The origin is the floor corner where walls C and D meet, so the floor spans x from 0 to the width and y from 0 to the depth. A window's offset is measured along its wall from that wall's start: along +x from x = 0 on walls A and C, along +y from y = 0 on walls B and D; the window runs from the offset to the offset plus its width. In a 4 m × 5 m room, a 1.2 m window on wall A with offset 1.0 spans x 1.0–2.2 at y = 5. Azimuth is compass degrees clockwise from north everywhere. The Mini App draws with screen y pointing down and must map through this convention. A shared fixture, tested in Python and in the web app, proves an east window gets beam only before solar noon and a west window only after (L6).

**Inputs.** City → latitude, longitude, elevation, time zone. Room size, height and wall reflectance. Windows: wall, offset, width, height, sill height, reveal depth (wall thickness, default in section 18), glazing preset, glazed fraction (the share of the opening that is glass, not frame), obstruction profile, optional overhang. Plant: floor position, canopy height (floor, sill or shelf preset, or exact) and canopy width. An outdoor plant is a point with a horizon mask (the building behind it), an optional slab above and a railing with a height and transmittance (L13).

**Method.**

1. *Direct sun.* A ray from a canopy sample point toward the sun counts if it passes both the inner and the outer edge of a window opening (so the reveal shades oblique sun), clears the obstruction profile and any overhang. Large plants use three to five sample points across the canopy.
2. *Glazing.* The glazing factor is visible-light transmittance at normal incidence, from a preset. Direct light is reduced by an incidence-angle modifier; diffuse transmittance is 0.9 of the normal value. The glazed fraction and a maintenance factor apply to both.
3. *Sky model.* The share of diffuse light that comes from near the sun is moved into the beam: with anisotropy index A = DNI / extraterrestrial normal irradiance, the effective beam is DNI + A·DHI / sin(elevation) and the remaining sky is uniform with (1 − A)·DHI. Below 5° elevation A is taken as zero, because the division blows up near the horizon (L8).
4. *Sky and ground seen through the window.* Each window is sampled on a grid; each sample direction contributes uniform-sky radiance if it sees sky and ground-reflected radiance (albedo × GHI / π) otherwise, weighted by solid angle and the cosine to the receiving plane, through the reveal.
5. *Light reflected around the room.* A separate, additive term, the same everywhere in the room: the flux entering through all windows (the sunbeam landing on the floor, plus sky and ground light), reflected and inter-reflected, by the split-flux formula: entering flux × first-bounce reflectance ÷ (total room surface × (1 − mean reflectance)). A spot with no view of the glass therefore still receives light in a lit room (L1).
6. *Planes.* Light is computed on a level plane at canopy height and on a plane tilted toward the dominant window. Species thresholds refer to the level plane; the tilted value is extra information.
7. *Tables.* Per plant: a direct-factor table over sun azimuth and elevation, plus sky and ground factors. Per room: entering beam flux over sun azimuth and elevation, plus entering sky and ground flux. Tables are keyed by a geometry hash and the model and constants version. A room or window change rebuilds everything in that room.
8. *Hourly data.* Open-Meteo gives means over the preceding hour. Use horizontal beam radiation and renormalise across sub-steps so the hour's beam energy is conserved, including sunrise and sunset hours; cap the resulting DNI at the extraterrestrial value and move any excess into diffuse; use apparent (refracted) elevation (L12).
9. *Conversion.* Separate constants for beam and for diffuse light from W/m² to photon flux, kept in one module; daily light = Σ flux · Δt / 10⁶ (L17).
10. *Through the year.* Three past years of dated hourly data per location. For each plant, apply the tables to every dated interval, total each day, then average by month. Never average the weather first.
11. *Dated placement.* Each stored daily value keeps the geometry it was computed with. A past day is never recomputed after a move; the day of a move is computed interval by interval.
12. *Heatmap and best spot.* Evaluated directly as vectors against the archive's sun positions, without per-cell tables, for all twelve months in one pass, as a background job per room. Candidate spots are window sills (canopy 0.2 m above the sill), plus a band along the walls and existing plant positions at three fixed heights. Target: under five seconds per room (L9).

**Species light needs (L3, L4).** The AI assigns each species one of five light classes and a direct-sun tolerance. Code maps the class to two thresholds on the level plane: a survival minimum and a good-growth minimum (section 18). Verdicts:

| Verdict | Meaning |
|---|---|
| Too dark | Growing-season light below the survival minimum |
| Low | Above survival, below good growth: it lives, slowly |
| Good | At or above good growth |
| Very bright | Well above good growth; fine unless scorch is flagged |
| Scorch risk (flag) | The beam's intensity on the level plane at canopy height above the species' tolerance for long enough, together with a recent step change (a move, or the spring rise) |

- The low-light verdict and risk are judged on the mean of the six brightest months, not the current month, so winter does not flag every plant. In the dark months the bot only compares spots with each other ("this is the brightest spot you have").
- A direct-sun hour is a period in which the beam reaches the plant and DNI is at least 120 W/m² (L10). Peak is the highest sub-step beam intensity on the level plane, at the brightest canopy sample, and is used only for scorch.

**Validation the tests must include:** solar noon elevation against the closed form; south versus north sill at 50° N, computed without a reveal, plus a check that a reveal reduces the sun hours; southern-hemisphere flip; the east/west timing fixture; the sampled sky factor against the analytic view factor within 1%; diffuse light on the level plane never increasing when moving straight back along a window's centre line for a receiver at or above sill height, a counterexample below the sill where it does increase, and one beside the window where it does too; the direct-beam counterexample (window 1–2 m above the floor, receiver at 0.5 m, sun at 45°: blocked 0.2 m in, lit 1 m in); a 30 cm reveal at 60° off normal leaving 0.48 m of a one-metre window lit; a spot with zero sky view receiving non-zero light in a sunlit room; an unobstructed outdoor point recovering GHI within 1%; first and last minute of sun on a sill matching brute force within one sub-step; two plants at one floor position on different shelves differing; the two-date averaging case (150 versus 0 W/m²); polar night.

## 7. Weather

- Geocode the city, show candidates, store the confirmed one. Only city-level coordinates are stored. The city step can be skipped; light and weather then report "not available".
- All weather requests use UTC and Unix timestamps. Open-Meteo ignores daylight-saving changes inside a request, so local-time requests would be an hour off for half the year (L5).
- Sync the forecast and recent past every three hours: horizontal beam, direct normal, diffuse and global radiation, cloud cover, temperature, humidity, precipitation, wind, snow depth. Snow on the ground raises the ground albedo.
- Three kinds of information are kept apart: forecasts, inferences from measured weather, and readings a person took. Measured rain on a pot marked as exposed is an inferred event: it postpones watering advice and asks for a check. It is never a reading, never starts a care cycle and never trains the estimator. A forecast creates no record.
- Alerts for outdoor plants, in code: frost (forecast minimum within a margin of the species minimum inside 36 hours; urgent only within 12), heat with strong direct sun, strong gusts. All inert until a plant is marked outdoor.
- A heating-season flag from outdoor temperature feeds drying assumptions and humidity advice.
- Weather sources are acknowledged in Help: "Weather data by Open-Meteo.com" and "Generated using Copernicus Climate Change Service information" (L18).

## 8. Care decisions and nudge timing

### 8.1 Morning evaluation (silent)

**Order each morning, household time zone:** weather sync → light for yesterday → evaluation at 06:00 → planning (8.3). Evaluation sends nothing.

**Catch-up.** Evaluation runs once per local date. If the process was down at 06:00 it runs as soon as it is up. A configured time that does not exist on a clock-change day runs at the next valid minute; one that occurs twice runs at its first occurrence.

**Prerequisite.** Planning for a date waits until every plant has either a current decision or a failure default for that date. A plant that fails for any reason (AI error, a bug, missing data) gets a guarded default of "check first", flagged as failed, and is logged; one failing plant never blocks the others. Urgent alerts do not wait for evaluation at all. A plant added after planning gets an on-demand evaluation (C11).

**Evaluation steps.**

1. Select plants whose review date has arrived or whose inputs changed (care entry, reading, photo, health change, weather alert). A due review always runs. Snoozes and claims do not count as input changes. Re-evaluations for the same plant within 30 minutes are collapsed into one.
2. Build the compact state: growing medium and species class, the care cycle and current reading, days since watering or "unknown", estimator output, light against the species thresholds, weather for outdoor plants, heating season, status and trend, open symptoms, standing risks, technique, notes.
3. Ask the AI (route `daily_decision`): one request first, then the rest with concurrency four.
4. When the answer returns, re-load the plant. Apply the guards of 8.2 to the facts as they are now, build the displayed reason and amount from the guarded outcome, store the decision with its due date and revisions, and update task occurrences. Out-of-range values from the model are clamped in code and counted.
5. On any failure use the estimator and mark the decision as fallback. Guards apply identically.

**Decision shape:** action (water, check first, skip, alert), due in days, urgency, amount and technique hint, a one-line reason, confidence, days to next review, extra care tasks, optional status suggestion, optional question.

**Estimator.** Species base interval for the season × factors for light, pot, medium, heating season and location flags × a per-plant learned factor. The learned factor is computed from non-voided history (when readings came back ready or not ready relative to the estimate) and clamped.

### 8.2 Care cycle and guards (settled rules)

These go into `care-rules.md` verbatim.

**Readings.** A check asks about the depth that matters for the plant, in words that fit it, and stores both the answer and whether it means "ready to water":

| Growing medium and class | The check | Ready to water when |
|---|---|---|
| Soil, moisture-loving (ferns, calathea) | Top 2 cm: dry · still moist · wet | Top 2 cm dry |
| Soil, average | A finger deep (top third): dry · moist · wet | Dry at that depth |
| Soil, drought-tolerant (succulents, cacti, sansevieria) | Whole pot, by skewer to the bottom or by lifting: dry through · moist below · wet | Dry through |
| Bark (orchids) | Pot weight and root colour: light and silvery · still heavy or green · wet | Light and silvery |
| Clay pebbles with a reservoir | Reservoir: empty · low · fine | Empty or low |
| Water culture | Not checked; the task is a water change or top-up | — |

A meter number can be entered instead and is mapped to the same three levels.

**Cycle.**

- Every care entry and reading records when it happened and when it was entered.
- A watering that a person logged in the app starts a new **care cycle**. A last watering reported at intake only seeds the estimator; it starts no cycle. Inferred rain starts none.
- A reading belongs to the current cycle only if it both happened after, and was recorded after, the watering that started the cycle. So a watering entered late with an earlier time cannot make an older reading current (C4).
- The **current reading** is the latest non-voided reading in the cycle. For a plant with no cycle yet, it is the plant's latest non-voided reading.
- Each plant has a **care-state revision** that increases with every care entry, reading, void and task resolution.

**When "water" may be advised.**

- Stressed, critical, new (no cycle yet) and calibrating plants: only with a current ready reading at most 24 hours old. Otherwise the advice is "check first". Every new plant's first watering-related action is a check (C23).
- Healthy plants past calibration: allowed without a reading, but any not-ready reading in the last 24 hours blocks it (C5).
- A wet reading (or a "fine" reservoir) in the last 24 hours blocks it for every plant, even if a later reading says ready.
- Never within 12 hours of a logged watering.
- A ready reading that makes watering allowed opens a must-do watering task for today, so a check answered "dry" is never left hanging (C9).

| Events in order (critical soil plant, all within an hour unless stated) | "Water" allowed? |
|---|---|
| Ready reading | Yes |
| Ready reading, then Watered | No: new cycle, no reading yet |
| Ready, then not-ready | No: the latest reading wins |
| Ready, then wet | No |
| Wet, then ready | No: wet veto |
| No reading | No |
| Ready reading at 12:30, then a watering entered at 21:00 dated 08:00 | No: the reading does not belong to that cycle |

**One function, everywhere.** `guarded_advice(plant)` returns what may be advised now, the evidence behind it, which parts are estimates, and any alert that must stay visible beside a check request. Care messages, action sheets, the Mini App, plant chat, diagnoses and rescue plans all use it, and it is re-checked when an AI result is saved, when advice is shown, and when a suggested task is completed. `can_complete(occurrence, seen revision)` answers: fine, already resolved (by whom), or advice changed (with the evidence).

**Guards limit advice, never records.** Logging care that really happened is always accepted. Care logged outside a task resolves the matching open task; a logged watering also resolves any open check for that plant (C21).

**Other guards.** Review at most 3 days out for stressed plants and 1 day for critical ones (a silent review, not a message; see 8.3). No feeding for stressed, critical or dormant plants, except half-strength feeding when a diagnosis names a nutrient deficiency and the roots are sound, and the dilute nutrients a reservoir plant gets with every refill.

### 8.3 When a message is sent

Every open item has a window: the earliest and latest acceptable day.

| Item | Window around its due day |
|---|---|
| Watering, healthy drought-tolerant plant | Never early; late by up to the larger of 3 days or 20% of the interval |
| Watering, healthy average plant | 1 day early to 1 day late |
| Watering, healthy moisture-loving plant | 1 day early, never late |
| Watering or check for a stressed or critical plant (this row wins over the three above) | The due day only |
| Follow-up, rescue checkpoint, pest treatment round | The due day, or one day late |
| Reservoir check, water change | 1 day early to 1 day late |
| Rotate, clean, feed, pest check, repot check, intake question | Wide (section 18) |

**Rule.** A day is a care day when at least one item has reached its latest day or is overdue, or when it is a preferred care day and something is inside its window. On a care day each member gets one care message containing every item whose window includes today. On any other day nobody is messaged. A preferred care day never pulls a drought-tolerant watering before its due day.

**Plants in trouble.**

- Their waterings and checks have zero-width windows, so they make a day a care day by themselves and appear as a section of that day's message. Their chores keep the ordinary wide windows.
- After a not-ready or wet reading, the next check is scheduled from the estimator's drying forecast (at least one day, usually two to four), not daily. Soil does not dry overnight, and asking every day teaches people to ignore the bot (C8).
- A calibrating plant's extra checks are spread so that no more than five are asked on one day.

**Reminders and escalation.**

- Must-do items (at or past their latest day) still open at the reminder time get one evening reminder, unless the care message went out less than three hours earlier.
- Open must-do items carry into the next morning. Two days past the original latest day, a critical or stressed plant's item becomes an urgent alert.
- **Snooze** is offered only where the plant can afford it: never for stressed or critical plants, follow-ups or treatments; elsewhere it may not move an item past its latest day plus a class allowance (section 18). Escalation always counts from the original latest day (C7).

**Urgent alerts and quiet hours.** A frost alert goes out at once, whatever the hour. Other urgent alerts wait until quiet hours end.

**Nobody to tell.** If every eligible member has paused care messages and a must-do item has had no recipient for 48 hours, the admin receives an admin notice regardless of their pause. The quiet-week note is sent only when nothing is overdue.

**Release time.** Planned care messages are released at the care-round time, or at once when catching up after downtime, and never later than the delivery cut-off. A message that misses the cut-off is not sent late: its items are planned into the next morning's message, so the one-message-a-day limit holds. The care-round time must lie outside quiet hours; Settings refuses a value inside them.

### 8.4 Tasks: completion, undo, snooze, claims, follow-ups

- Each thing to do is a **task occurrence** with identity, kind, plant, window and state: open, snoozed, done, cancelled or superseded.
- **Where occurrences come from.** Watering and check occurrences come from decisions, with one exception: a ready reading opens a must-do watering for today (8.2). Chores come only from recurrence rules. Everything else comes from the origin named on it.
- **Complete.** Writes exactly one care entry linked to the occurrence, committed together with it.
- **Undo** (ten minutes, by the same person or the admin) applies to care entries, readings and bulk batches. It voids the entry, reopens the occurrence with its original window (overdue if that window has passed), cancels any successor generated from the undone completion, and, because learning is derived from history, removes its effect on the estimator. A second undo does nothing. The admin can void an entry or reading at any time.
- **Snooze** moves the same occurrence within the limits of 8.3. It never creates a second one.
- **Claim.** See 5.4. A claim never records care.
- **Recurrence.** The next occurrence of a chore is created when the previous one is resolved, counted from when the care happened or from the previous one's due day when that is later; a chore left in 3 care messages lapses to a full interval later, and a plant's chore can be set to half as often or stopped (`care-rules.md` §7 rules 10–11).
- **Diagnosis follow-up.** Created automatically when a diagnosis with a follow-up is stored (the member does not have to accept it, and can cancel it from the card). It is a dated occurrence with the plant, the diagnosis, its issue key and the observation to collect. A newer diagnosis supersedes only follow-ups for the same issue. Archiving a plant retires all its occurrences.
- **Who wrote it.** People act as admin or helper. Schedulers and AI features act as a narrow system actor that can never log care or a reading. Every record keeps its origin, the member who observed or acted, and both times.
- **Events are durable.** A change and its event are written in one transaction (an outbox), replayed at startup; every consumer tolerates a repeat.
- **Delivery per recipient.** Each nudge has a delivery record per member; eligibility is re-checked immediately before sending; an unacknowledged send is recorded as uncertain and retried once.

### 8.5 Other care

Feeding, humidity care, rotating, leaf cleaning, repot checks and pest checks are scheduled in code from the species profile, season and health. They have wide windows and normally travel with a watering round; one never causes a message before its own last day.

### 8.6 Plant-health rules

| Principle | What the bot does |
|---|---|
| Fix causes before tuning watering | Each plant carries **standing risks**: no drainage hole, pot far too large, growing-season light below survival, scorch risk, next to a radiator in the heating season, cold draught from a window that is opened in frost, species unknown, chronically wet, dries too fast, new to the home, outgrown pot (owner decision 2026-12-13). Each is a one-time fix shown on the plant card until resolved. |
| Light first | For a plant outside its range the bot proposes the best available spot from the heatmap, in words. It looks ahead by season and warns of spring scorch. Moves to brighter spots are stepped. If nothing in the home is enough it says so. The canopy height comes from the stand, the pot and the plant's measured height when known (owner decision 2026-12-13). |
| Evidence before water | 8.2. The check suits the species and medium. |
| Start from what is known | Unknown is a valid answer. The bot never invents prior care. An unidentified plant gets a conservative generic profile. |
| Learn each plant | Calibration, then a learned drying rate. Chronically wet: wet at the due date in two consecutive cycles (true wet only, soil media only). Dries too fast: reported drooping before the due date, or a ready reading at an early check, twice. The amount learns too: each dries-too-fast episode adds 15%, each chronically-wet one takes 15% off, within half to one and a half times, shown on the card (owner decision 2026-12-13). |
| Watering technique | The action sheet says how: an amount for the pot, soak and drain or bottom watering, empty the saucer, a water-quality note, measured small amounts where there is no drainage. |
| Recovery | A stressed plant gets a staged plan from its diagnosis; a critical plant gets an Opus rescue plan automatically when it becomes critical, once per episode. Stages are dated tasks. No feeding (8.2 exceptions apply). Repotting is held back unless the cause is rot, pests, no drainage, a pot far too large, waterlogged soil or a severely root-bound plant. Keep it in one place for the first two weeks unless light is the cause. A photo from the same angle, weekly while critical and every two weeks while stressed (owner decision 2026-12-13). |
| Getting better | A status upgrade needs positive evidence (new growth logged, or a photo comparison saying better) and two weeks without new symptoms. It moves one level at a time, and check-first stays for one more full cycle. Four weeks with no positive sign (eight in the dark months) triggers one second opinion from Opus. |
| Pests | A pest diagnosis starts a protocol by pest type (section 18): isolate; treatment rounds with tight windows, or drying and traps for fungus gnats; inspect every plant within a metre, on the same shelf, or that shared the spot in the last two weeks. It ends after two clean inspections, about one and three weeks after the last round. A plant new to the home gets a two-week pest watch. |
| Seasons | Less water and no feeding in the dark months and dormancy. Humidity measures in the heating season. Cold-glass and airing-draught warnings in frost. Intervals stretch two weeks before the dark months; when they end, one spring wake-up round brings the first feed and the repot checks (owner decision 2026-12-13). |
| Shared causes | When two or more plants in one room show problems within two weeks, their cards and Today name the likely shared cause (heating, draught, light) (owner decision 2026-12-13). |
| Watching risks | A healthy plant with a risk that shows on its leaves gets a monthly same-angle photo request, compared with the last one (owner decision 2026-12-13). |
| Measure outcomes | A monthly household report: plants recovering, stable or declining, risks opened and closed, items done on time, late or skipped. |

### 8.7 Growing media

| Medium | Tasks | What does not apply |
|---|---|---|
| Soil (and unknown, until asked) | Watering and checks as in 8.2 | — |
| Bark | Soak for ten to fifteen minutes and drain, when light and silvery | Chronically-wet risk |
| Clay pebbles with a reservoir | Reservoir check; refill to a third with dilute nutrients; flush monthly | Wet veto as "too wet", chronically-wet risk, soil drying rate (the bot learns the refill interval instead) |
| Water culture | Change or top up the water on an interval | Checks, guards on readings, drying rate |

## 9. AI layer

### 9.1 Routes

| Route | Model | Effort | Output | Cache policy | Image cap |
|---|---|---|---|---|---|
| `identify` | `claude-sonnet-5-5` | high | structured | system only, 5 min | 1568 px |
| `species_profile` | `claude-sonnet-5-5` | high | structured, streamed | system only, 5 min | — |
| `diagnose` | `claude-sonnet-5-5` | high | structured | system only, 5 min | 2576 px |
| `rescue_plan` | `claude-opus-5-5` | high | structured, streamed | none | 2576 px |
| `daily_decision` | `claude-sonnet-5-5` | set by measurement, start low | structured | system only, 5 min | — |
| `chat`, `general_chat` | `claude-sonnet-5-5` | low | streamed text | system 1 h + automatic tail 1 h | 1568 px |
| `guard_check` | `claude-sonnet-5-5` | low | structured | system only, 5 min | — |
| `router` | `claude-sonnet-5-5` | low | structured | none | — |
| `summarise` | `claude-sonnet-5-5` | low | structured | none | — |
| `photo_compare` | `claude-sonnet-5-5` | medium | structured | system only, 5 min | 1568 px |
| `weekly_review` | `claude-sonnet-5-5` | medium | structured | system only, 5 min; optional Batch mode | — |

- Each route is its own cache family: the cache is scoped by model, and changing output format or effort changes it. Nothing is designed around hits across routes.
- Each route has a `max_tokens` sized for thinking plus the reply (default 16,000 without streaming; `species_profile` and `rescue_plan` stream with a larger limit), an SDK timeout, and a non-model path when the model refuses or fails: the estimator for decisions, "unknown" for identification, a kind message for chat (A6, A9).
- Photo routes show a "working" state in Telegram while they run.
- Batch mode sends no fallback parameter (the Batch API rejects it); a refused batch item is retried as a direct call.
- The second opinion uses the `rescue_plan` route with a second kind of input (the plant's full history and the plan that stalled).
- Server-side fallbacks help with few of the refusals plant topics are likely to cause, so the non-model path on every route is what the design relies on.

### 9.2 Where reuse actually comes from

| Layer | What is reused | Lifetime |
|---|---|---|
| 1. Knowledge store | Species profiles; analyses; light tables; the weather archive; rendered images and their Telegram file IDs; art; decisions (by input hash) | Permanent, until the specific inputs or a version change |
| 2. Context store | Per-plant dossier; per-conversation rolling summary | Until a relevant fact changes / a session ends |
| 3. API prompt cache | The system block on routes called many times in a row (the morning evaluation), and the growing conversation in chat | 5 minutes or 1 hour |

Layer 1 is where most savings are: a question answered once is not asked again. Layer 3 matters for chat and for the shared system block during evaluation; on one-shot routes extra cache markers would cost more than they save, so there are none (A2). Most of the bill is output and thinking, which caching does not reduce (9.7).

### 9.3 Request layout

```
system:    [A] shared instructions + [R] this route's prompt        <- one breakpoint
messages:  user:    [B] plant dossier (fenced data) + [S] rolling summary + the input
           system:  [G] today's facts and the guarded advice         (operator channel)
           ...      chat only: earlier turns as text, then the new message,
                    with a system message after it when something changed
```

- A and R are versioned files. Nothing volatile is in A, R or B.
- B fences every user-written and model-written field as labelled data with a length cap, so an injected line cannot pose as an instruction (A17).
- Today's facts and the guarded advice go in a `role: "system"` message, the channel a user cannot imitate. It must follow a user message.
- **Chat session snapshot.** When a session starts, the exact text of A, R, B and S is stored on the conversation and reused for every turn. If the dossier or the care state changes mid-session, the change is appended as a system message after the latest user message. Nothing earlier is ever rewritten (A1).
- **Text-only replay.** Earlier assistant turns are replayed as their text. Thinking blocks are not stored for replay (A22).
- Images are resent as the exact stored bytes, never re-encoded. A photo in a chat turn rewrites the cached conversation once; that is accepted (A10).
- Schemas carry no length or range limits (structured outputs do not support them); code clamps and counts (A5).
- The assembler rejects a date or clock time in A, R or B unless it is an allow-listed fact.

### 9.4 Routing a message to a plant

| Stage | Mechanism | Tokens |
|---|---|---|
| 1 | Reply to a message mapped to exactly one plant: that plant, for this message only; the active chat does not change and the answer names the plant | 0 |
| 2 | Active plant | 0 |
| 3 | Name, nickname, species or room matched in the text | 0 |
| 4 | Up to four candidates: a tap-to-pick list | 0 |
| 5 | No lexical candidate: `router` route with the roster only | small |
| 6 | Not about a specific plant: `general_chat` | — |

Stage counts are kept as counters in the package-state store, since most stages make no API call. Messages are mapped by chat and message ID together. Only messages about one plant for their whole life are mapped: diagnosis cards (sent as their own message), chat answers, single-plant alerts. The navigation screen and care messages are never mapped; a reply to one is ambiguous, and if the text names no plant the bot asks which, offering the plants that message showed. The bot passes the mapped plant to the router; the map lives in services.

### 9.5 Chat sessions and memory

Each member has their own active plant, sessions and summaries; dossier and plant facts are shared. A session is live while idle under 30 minutes. When it ends, `summarise` folds it into the rolling summary and may propose fact updates for the user to confirm. If a turn was served by a fallback model, the session ends after that turn and the next message starts a fresh one.

**Chat cannot contradict the guards.** The guarded advice is in the system message. In addition, when the plant currently has a hold on watering or feeding, the finished answer is checked by the `guard_check` route before it is finalised; if it advises against the hold, a correction line is appended. A final refusal discards the partial draft; a fallback that takes over mid-stream keeps the partial text and continues (A4, A7).

### 9.6 API rules for devs

- Load Claude Code's bundled `claude-api` skill before writing SDK code.
- Model IDs exactly `claude-sonnet-5-5` and `claude-opus-5-5`.
- Adaptive thinking; `output_config.effort` explicit per route. No `temperature`, `top_p`, `budget_tokens`, prefill or forced `tool_choice`. Structured results through structured outputs.
- Check `stop_reason` first; handle `refusal` and `max_tokens`; record the refusal category and the model that actually served the request.
- Server-side refusal fallbacks on direct calls, not on batch.
- Streaming for chat and for large outputs; SDK retries and typed exceptions.
- Token counts from the count-tokens endpoint.
- The model gets no tools.

### 9.7 Cost expectation (estimate; to be measured before release)

Prices: Sonnet 5.5 $2 / $10 per million input / output tokens; Opus 5.5 $4 / $20. Thinking is billed as output and dominates.

| Item | Rough cost at 30 plants |
|---|---|
| Morning evaluation and re-evaluations, about 12–20 calls a day at $0.01–0.03 each depending on effort | $5–15 a month |
| Chat, about 100 messages, plus guard checks | $2–4 a month |
| Weekly reviews, photo check-ins, summaries, router | $2–3 a month |
| One-off onboarding: identify, profile and diagnose 30 plants (image tokens included); Opus rescue plans for about 8 | $6–8 once |
| Art library on Meta credit | about $1 once |

Expect roughly $10–25 a month of Claude spend. The levers that matter are effort on `daily_decision` and the number of decision calls, not caching. Before release the Chief Lead runs the live pack at low and medium effort on `daily_decision` and picks from measurements; the guards make low effort safer there. There is no cap; an optional soft threshold sends the admin one notice.

### 9.8 Results that arrive late

Every request about a plant is stamped with the plant's revision. A result is applied once if the revision still matches; otherwise, or if the plant was archived, it is kept as dated history marked superseded. The analyses cache key includes the ordered image set, route, model, effort, both prompt versions, the schema hash and any caption; results served by a fallback model or refused are not cached (A16).

### 9.9 Checking the advice itself

- **Identification.** A labelled image set for common houseplant genera with a licence that allows this use (the dev confirms the source and licence and stops if none qualifies). Household plants are added only after the owner confirms an identity independently of the bot's own suggestion.
- **Care and diagnosis.** At least forty written cases checked against a named horticultural source, including: the same symptom with opposite readings, a new plant with no history, a reservoir plant, a succulent, two plants of one species in different pots, an ambiguous close-up, and a photo pair that cannot be compared.
- **Also covered:** species profile values against the seed table (9.10); toxicity statements; chat answers against a guard hold; router cases; injection attempts; "unknown" on unidentifiable photos; whether stated confidence matches accuracy.
- **Scoring.** Typed fields are graded deterministically. Model output is scored before guards and after guards, separately. Results are reported as counts out of totals, never as "zero" from a handful of cases.
- **Use.** Recorded answers replay in local tests to protect the scorer; the live evaluation runs with the owner's approval whenever a prompt or model changes.

### 9.10 Species knowledge

- The AI writes a profile once per species, as classes more than numbers: light class and direct-sun tolerance, watering sensitivity class, humidity need and whether misting helps, temperature limits, feeding months, pests, toxicity, dormancy, recovery signs.
- Code holds the numbers behind the classes and sanity bounds for every numeric field; a value outside its bounds is rejected and the profile flagged.
- A seed table for about forty common houseplant genera (class, sensitivity, toxicity), drafted from a named reference and marked for the owner's review, is checked against each generated profile; a disagreement flags the profile.
- A synonym map resolves renamed genera (Sansevieria and Dracaena, Calathea and Goeppertia) to one profile.
- Profiles default to genus level where care does not differ. "This profile looks wrong" (admin) regenerates it with the admin's note.

## 10. Photos

1. Intake: strip metadata (photos sent as files can carry GPS), hash, store the original, and store two working copies at 1568 px and 2576 px on the long edge plus a thumbnail. A route sends the stored copy for its cap, byte for byte. Image bytes are stored once; each intentional use is its own attachment. A transport retry is recognised by its operation ID. Missing derived images are regenerated on read.
2. Albums of up to ten photos are collected by chat and album ID as one plant; album parts are exempt from throttling and pass through the collector one at a time. The member picks up to three for identification.
3. `identify` returns up to three candidates with confidence, or "unknown". Pl@ntNet is consulted only with both a key and the switch on, checked at dispatch.
4. `diagnose` returns ranked causes, typed actions, a structured follow-up with an issue key, any pest type, and standing risks it noticed.
5. A weekly photo request for stressed plants rides in a care message. `photo_compare` returns better, same, worse or inconclusive; inconclusive asks for a retake and changes nothing.

## 11. Security and privacy

- Secrets only in `.env` on the VPS. `.env.example` defaults to `ENV=production`.
- Unknown Telegram users get one refusal and trigger no AI call.
- Roles are enforced in services. The admin is the user ID in the environment, read on every start; the doctor checks it is numeric and has started the bot.
- Invites: random, single-use, 48 hours, stored hashed, listable and revocable.
- Mini App: header authentication on every request; `no-store` responses; a development bypass that works only with `ENV=dev` and a loopback peer with no forwarding headers.
- Web headers: a Content-Security-Policy that allows framing by Telegram's web clients and scripts from the app and Telegram only; `nosniff`; `index.html` is never cached; hashed assets are immutable, and the previous release's assets are kept for one release (assets are copied to the data volume with a manifest, so a phone still holding the old page can load them after an upgrade).
- Logging: one configuration for the root logger and for uvicorn, aiogram and SQLAlchemy. Logs carry update types and identifiers, never message text, captions, chat answers or `initData`. Tokens, API keys, Meta keys and `initData` hashes are redacted.
- Help states which provider receives what: photos, chat and care context to Anthropic; city coordinates to Open-Meteo; scenery prompts to Meta if art is on; photos to Pl@ntNet only while that switch is on. It also states the deletion options of 5.8.
- The container binds to localhost. Nginx limits upload size.

## 12. Deployment

- `compose.yaml`: one service, `restart: unless-stopped`, `env_file`, `127.0.0.1:${APP_PORT:-8087}:8080`, `./data:/data`, a healthcheck on `/healthz`, log rotation. Because Docker does not restart an unhealthy container, the supervisor exits the process when a loop dies (4.1).
- `deploy/nginx/plantnurse.built2spark.com.conf`: TLS lines as placeholders to copy from an existing site; the file sets its own headers, and the runbook warns not to copy another site's header includes (an inherited `X-Frame-Options` breaks the Mini App in Telegram Web).
- Cloudflare: proxied record; cache bypass for `/api/*`.
- BotFather: Mini App URL, menu button, and "allow groups" off.
- **Backups.** Written from Python with SQLite's online backup, nightly and before any migration. The backup function and the nightly job are part of the application and are built in the foundation (T01); `scripts/backup.py` and `scripts/restore.py` (T41) are thin command-line wrappers around it; photos are immutable by hash, so unchanged ones are hard-linked; 14-day retention; file mode 600; an off-site copy step in the runbook. Restore is tested with a backup taken while a photo is being added.
- **Upgrades.** Migrations are additive for one release. Rollback is the previous image plus a restore of the pre-migration backup.
- `scripts/doctor.py`: configuration, database, Telegram `getMe`, that no webhook is set, the polling heartbeat read from `/healthz` (the doctor never calls `getUpdates` itself while the app is running, because that would knock the live bot's polling over), the admin ID, an Anthropic model lookup that spends nothing, Open-Meteo, the Meta key if set, the public Mini App URL, and that `ENV` is not `dev` while that URL answers.
- The owner deploys, following `docs/RUNBOOK.md`. No Lead ever touches the VPS.

## 13. Build organisation: several Leads in parallel

The build is organised so that several Lead sessions work at the same time on different parts, without waiting for each other and without editing the same files. Three things make that safe: every part is built against written contracts and shared fakes; every Lead works in its own git worktree on its own branch; and one Chief Lead owns everything shared and does all merging.

### 13.1 Roles

| Role | Model and effort | Does |
|---|---|---|
| Chief Lead | Opus 5.5, extra-high | Phase 0 alone: contracts and foundations. Afterwards: owns `main`, the contracts, schema, fakes and `app.py`; merges track branches; answers requests from tracks; runs the full check; runs the end-to-end tasks; releases; talks to the owner. |
| Track Lead (one per track) | Opus 5.5, extra-high | Works in its own worktree and branch. Dispatches its track's briefs to devs in order, has each reviewed, commits to its branch, marks tasks ready, writes requests, keeps its status file. Never touches shared files and never merges to `main`. |
| Devs: `dev-core`, `dev-bot`, `dev-ai`, `dev-sun`, `dev-web`, `dev-ops` | Sonnet 5.5, high | Implement one brief each inside its owned paths, with tests, and report |
| `reviewer` | Sonnet 5.5, high | Checks one finished task against its brief, judging only that task's manifest |

No Lead writes feature code. All Leads start with `claude --model opus --effort xhigh`. With fewer people or a smaller budget, one Lead can take two tracks one after the other, or one Lead can do everything in track order; nothing else in this section changes.

### 13.2 Phases

| Phase | Who | What | Done when |
|---|---|---|---|
| 0. Foundation | Chief, alone, on `main` | Contracts (table below), then T01, then T02, then T03 and T04 together | The full check passes, the commit is tagged `foundation`, and `docs/status/chief.md` says tracks may start |
| 1. Tracks | All Track Leads in parallel; Chief integrating | Each track builds its tasks in order against contracts and fakes. The Chief merges tasks as they become ready. | Every track task is merged |
| 2. Integration | Chief | T42 as soon as its inputs are merged, then T52 and T53 together. Defects go back to the owning track as requests. | The end-to-end suite passes |
| 3. Release | Chief + reviewer | Section 16 | Handover to the owner |

Nothing in phase 1 starts before the `foundation` tag exists: every track depends on the contracts, the schema and the fakes, and on nothing else.

**Contracts written in phase 0** (`docs/contracts/`):

| File | Holds |
|---|---|
| `domain.md` | Entities, enums (light verdicts, task kinds and origins, nudge kinds, growing media, classes), DTOs, every table with its owning package |
| `services.md` | Service protocols (Users, Household, Inventory, Care, Health, Notes, Tasks, Photos including the stored copy for a given size, MessageMap), the Actor rule, the role matrix |
| `events.md` | Outbox events, including member removed, purge requested, claim expired and spend threshold crossed; the subscriber rule |
| `care-rules.md` | Sections 8.2–8.4, 8.6 and 8.7 as testable rules, including the seven-case table. The only home of the window table. |
| `engine.md` | `guarded_advice`, `can_complete` and the guard protocol injected into services, `window_for`, `snooze_limit`, `next_check_in_days`, Upcoming, the job runner (run keys, catch-up, clock-change rules) that the foundation's tick loop calls, the evaluation state, the decision store |
| `care-advisor.md` | Standing risks, technique, check wording, best spot, protocols, the monthly report |
| `light-weather.md` | The room frame, origin and window-offset convention with a worked example per wall; the shared east/west fixture, which the Chief writes in T00 at `docs/contracts/fixtures/room_frame_east_west.json` so the light engine and the Mini App test against the same file and nobody builds a private copy; two protocols, Weather (with geocoding) and Light, each with its own conformance suite; their DTOs (verdict and risk queries take the light class and sun tolerance as arguments); attribution texts |
| `ai-routes.md` | Routes with cache policy, limits and schemas; intelligence, species-knowledge, photo-comparison, advisor, chat (including ending a member's sessions and resolving a proposed fact update), router and ledger-query protocols |
| `nudges.md` | Nudge kinds and switches, recipients, the nudge store and sink protocols, the urgent-alert and admin-notice entry points |
| `render.md`, `art.md` | Render and art protocols and DTOs |
| `bot-framework.md` | Sub-package registration, the named slots (routers, screens, Home menu and checklist, card and room actions, Today annotations and actions, task sheets, start payloads, text and photo fallbacks, care-message lines), callback prefixes |
| `web-api.md` | Endpoints and the authentication header |
| `app.md` | `register(container)` and sub-module discovery, the job registry on the container (storage only), the scheduler tick loop and its heartbeat, `build_app`, the supervisor, the backup function and nightly job, the development fault hook |
| `config.md` | Every environment variable and setting, the capability flags (button styles, message drafts, rich messages), and the defaults of section 18 |

The Chief walks every brief while writing these, so each protocol, table and setting a brief relies on exists before any track starts.

### 13.3 Tracks

| Track | Worktree and branch | Devs | Tasks, in order | Owns |
|---|---|---|---|---|
| core | `../plantnurse-core` · `track/core` | dev-core | T10 → T14 → T30 → T35 → T37 and T34 together | `services/`, `engine/`, `care/` and their tests |
| light | `../plantnurse-light` · `track/light` | dev-sun | T11 → T15 and T20 together → T27 → T32 and T43 together | `light/`, `weather/`, `render/`, `art/` and their tests |
| ai | `../plantnurse-ai` · `track/ai` | dev-ai | T12 → T21 → T25 → T31 and T36 together → T51 | `ai/` and its tests, `scripts/ai_report.py`, the evaluation scripts |
| bot | `../plantnurse-bot` · `track/bot` | dev-bot | T13 → T22 and T26 together → T40 and T44 together → T50 | `bot/` and its tests, `scripts/set_bot_profile.py` |
| web-ops | `../plantnurse-web` · `track/web` | dev-web, dev-ops | T23 → T24 → T33, with T41 alongside | `web/`, `webapp/`, `deploy/`, `tests/deploy/`, `Dockerfile`, `.dockerignore`, `compose.yaml`, `scripts/backup.py`, `scripts/restore.py`, `scripts/doctor.py`, `docs/RUNBOOK.md` |
| integration | `main` (the Chief) | dev-core | T42 → T52 and T53 together | `tests/e2e/`, `scripts/seed_demo.py`, `docs/ACCEPTANCE.md` |

Tracks own disjoint folders, so merging two tracks never conflicts. A track never needs another track's real code to make progress: it builds against that part's fake and its contract, and the two meet on `main`.

### 13.4 How parallel Leads stay in step

**Git.**

- One repository, one worktree per track, created by the owner after the `foundation` tag (commands in `KICKOFF.md`). Worktrees share one object store, so every branch is visible to every session at once; nobody pushes or pulls.
- A Track Lead commits only on its own branch, after a task has passed review. Devs never commit.
- Only the Chief commits to `main` and only the Chief merges. A Track Lead merges `main` into its branch before starting each task, to pick up contract changes and other tracks' real code.

**Shared files are Chief-only:** every file the foundation tasks create, and `docs/contracts/**` (the list is in 4.3). No track edits them, ever. All dependencies are pinned in phase 0 so tracks rarely need one added.

**Fakes and conformance suites.** T03 and T04 build a fake for every protocol in every contract, and one conformance suite per protocol in `tests/contracts/`: a set of tests any implementation of that protocol must pass. The fake passes it from day one. The task that builds the real implementation runs the same suite against it from its own tests folder. This is what keeps a fake and its real counterpart from drifting apart while two Leads work in parallel; a task is not ready until its implementations pass their suites.

**Requests.** When a track needs something outside its folders (a contract change, a column, a setting, a dependency, a fix in another track), its Lead commits a file `docs/requests/<track>-NNN.md` on its branch: what is needed, why, and the workaround in use meanwhile. For data that needs a new column or table the workaround is the `package_state` store. The Chief answers every open request at each integration pass, in the same file: the decision and the commit that carries it. A contract change always updates the fakes and conformance suites in the same commit and is announced under "Contract changes" in `docs/status/chief.md`, naming the tracks affected. No track waits for an answer: it continues on its workaround.

**Status files.** Each Lead writes only its own file, `docs/status/<track>.md`: per task the dev agent ID, dispatch time, report received, manifest, review verdict, whether it is ready to merge, what it was integrated against (real code or a fake), and any starting values its devs chose. The Chief writes `docs/status/chief.md`: merges done, contract changes, open defects, what may start.

**Integration pass (Chief).** Run whenever the owner says "integrate", or on a timer. For each track branch: read its status file; merge every task marked ready; run the full `make check` on `main`; add newly merged packages to the registration list in `app.py`; answer open requests; write migrations for approved schema changes; attribute any failure by file to a track and file it as a request against that track; update `docs/status/chief.md`.

**Checks.**

| Who | Runs |
|---|---|
| Dev, reviewer | `make check-scope PKG=<package>` for the task's package, and `make check-web` for web tasks |
| Track Lead | The scoped check for every package the track owns, plus their conformance suites, before marking a task ready |
| Chief | The full `make check` on `main` after every merge |

**Inside one track.** A Track Lead runs its tasks in order. Where the table says "together", two devs run at once on separate folders or files in the same worktree. Each task: dispatch the brief; when the dev reports, run the scoped check and dispatch a `reviewer` with the brief, the report and the task's manifest; send failures back to the same dev, two rounds at most; commit; mark ready. A Lead may split a task that proves too large for one dev session, along the line its brief suggests, and records the split.

**Resuming.** Any Lead can be restarted in a fresh session from its status file. If a session dies mid-task, compare `git status` with the task's owned paths and re-dispatch with "continue from the existing files".

### 13.5 Tasks

"Needs merged" is real code that must be on `main` first. "Builds against fakes of" is everything else the task uses. A task that also finds the real code already merged uses it.

| Task | Track | Agent | Needs merged | Builds against fakes of |
|---|---|---|---|---|
| T00 Contracts | foundation | Chief | — | — |
| T01 Foundations: project, config, clock, logging, outbox, state store, app skeleton and supervisor, backup, Makefile | foundation | dev-core | T00 | — |
| T02 Schema, migrations, domain types | foundation | dev-core | T01 | — |
| T03 Fakes and conformance suites I: services, engine, nudges, care advisor; factories; the canonical sample household; test configuration | foundation | dev-core | T02 | — |
| T04 Fakes and conformance suites II: light and weather, AI routes, render, art, bot framework; the recording Telegram transport; the fake Claude client | foundation | dev-core | T02 | — |
| T10 Services I: people and invites, household, inventory and placements, photos, message map, purge | core | dev-core | foundation | — |
| T14 Services II: care entries, readings and the care cycle, health, notes, tasks, undo, claims, snooze | core | dev-core | T10 | engine guard |
| T30 Evaluation engine: scheduler, estimator, evaluation, guards | core | dev-core | T14 | light and weather, species knowledge, decision advisor, care advisor |
| T35 Care windows and occurrences: windows, occurrences from decisions and readings, calibration, recurrence, snooze limits, Upcoming | core | dev-core | T30 | care advisor |
| T37 Nudge planning: care days, release, reminders, escalation, the other nudges, the nudge store | core | dev-core | T35 | nudge sink, care advisor |
| T34 Plant-health rules | core | dev-core | T35 | light and weather, species knowledge, intelligence, nudge store |
| T11 Light geometry: frame, reveal and visibility, glazing, sky and ground factors, room reflection, tables, outdoor point | light | dev-sun | foundation | — |
| T15 Light integration: hourly data, conversion, daily and monthly light, sun hours, verdicts and scorch, vectorised many-point evaluation | light | dev-sun | T11 | — |
| T20 Weather: client, UTC rule, geocoding, sync, archive, sun positions, rain events, alerts, heating season, attribution | light | dev-sun | T11 | household, inventory, care |
| T27 Light pipeline: table caches, daily light, monthly profiles, verdict and risk basis, outlook, heatmaps | light | dev-sun | T15, T20 | inventory |
| T32 Image renderers | light | dev-sun | T27 | inventory, photos, care, tasks, care advisor, art library |
| T43 Generated art | light | dev-sun | T27 | inventory |
| T12 AI gateway, cache policy, ledger and its queries | ai | dev-ai | foundation | — |
| T21 Intelligence I: identification, Pl@ntNet, species knowledge, the analyses cache | ai | dev-ai | T12 | services, photos |
| T25 Intelligence II: diagnosis, rescue plan and second opinion, dossier, late results, deletion | ai | dev-ai | T21 | services, light and weather, engine |
| T31 Chat: sessions, the conversation store and purge, guard check, router, summaries | ai | dev-ai | T25 | services, engine |
| T36 Decisions and reviews: the decision advisor, photo comparison, weekly review with Batch mode | ai | dev-ai | T25 | services, engine |
| T51 AI hardening and the advice reference set | ai | dev-ai | T31, T36 | services, engine, nudge store |
| T13 Bot framework, registration and slots, core screens | bot | dev-bot | foundation | services, engine, light and weather, species knowledge |
| T22 Bot flows I: onboarding, quick room setup, invites and joining, member removal, My nudges, Settings | bot | dev-bot | T13 | services, geocoding, chat |
| T26 Bot flows II: lean intake and albums, lazy facts, readings and Soil walk, triage, care logging, photos, edit and purge, Second opinion | bot | dev-bot | T13 | services, engine, intelligence, care advisor |
| T40 Nudge delivery and care-message interface | bot | dev-bot | T22, T26 | services, nudge store, engine, care advisor, intelligence, render |
| T44 Plant chat in Telegram | bot | dev-bot | T22, T26 | services, nudge store, chat, router, intelligence, engine |
| T50 Interface polish, stats, help, health surfaces | bot | dev-bot | T40, T44 | care advisor, ledger queries, nudge store, render, art library, species knowledge, light and weather |
| T23 Mini App backend and shell: authentication, headers, health, rate limits, asset retention, API client | web-ops | dev-web | foundation | services |
| T24 Mini App room editor: the frame module and fixture, windows, plants, outdoor spots, drafts, gestures | web-ops | dev-web | T23 | services, light and weather |
| T33 Mini App screens II | web-ops | dev-web | T24 | services, engine, care advisor, light and weather |
| T41 Deployment package | web-ops | dev-ops | foundation; its container checks need T23 | — |
| T42 End-to-end harness and the first integration test | integration | dev-core | T10, T14, T30, T35, T37, T13, T22, T26, T40, T23, T33 | the Claude client; any track not yet merged, each behind a switch |
| T52 End-to-end suite I: care and nudges | integration | dev-core | every track task | the Claude client only |
| T53 End-to-end suite II: everything else, demo data, the acceptance document | integration | dev-core | every track task | the Claude client only |

T52 and T53 run after every track has finished, so the suite is never written against code that is still changing. A scenario blocked by a defect is marked blocked with the defect described, the Chief files a request against the owning track, and that track's Lead fixes it.

### 13.6 Definition of done

**A task is ready to merge when:**

- Every acceptance criterion is met and shown by a test or a stated manual check.
- The scoped check passes for every package the task touched, and its implementations pass their conformance suites.
- Every file in the manifest lies inside the task's owned paths. No secrets, no network in unit tests.
- The dev report follows `CLAUDE.md` and the reviewer returned PASS.

**A task is done when** it is merged and the full check passes on `main`.

### 13.7 When a Lead stops and asks the owner

- An assumption in section 3 conflicts with reality, or an ambiguity would change what users see and section 18 does not settle it. A Track Lead raises this as a request first; the Chief asks the owner.
- Anything that needs real credentials or spends money.
- Any action on the VPS.
- A licence or third-party decision (a labelled image set, Pl@ntNet, Meta's terms).

Any Lead may choose a numeric default that section 18 does not give, and records it in its status file. Everything else a Lead decides and records.

## 14. What the owner must supply

| Item | Needed | Notes |
|---|---|---|
| Telegram bot token and username | Deploy | BotFather; in `.env` on the VPS only |
| Owner's Telegram user ID | Deploy | `ADMIN_USER_ID` |
| Anthropic API key | Deploy; earlier for approved live tests | Whether the account was created after 31 Aug 2026 does not matter with text-only replay |
| Household members | First run | One invite link per person |
| City name | First run | Can be skipped |
| Nginx TLS lines and a free local port | Deploy | From an existing site config |
| Mini App registration; "allow groups" off | Deploy | BotFather |
| Review of the genus seed table | Before release | About forty rows |
| Meta AI API key | Optional | Enables art |
| Pl@ntNet API key | Optional | — |

Before kickoff: move or delete `claude.zip` from the project folder, and unset `CLAUDE_CODE_EFFORT_LEVEL` in the shell. The owner also starts the Lead sessions: the Chief first, then one terminal per track once the `foundation` tag exists (`KICKOFF.md`), and says "integrate" to the Chief from time to time or leaves it on a timer.

## 15. Risks

| Risk | Mitigation |
|---|---|
| Wrong identification leads to wrong care | Candidates with confidence, "unknown" path, genus-level profiles, seed table check, reference set |
| Harmful watering advice | Guards everywhere advice appears, checks that suit the species and medium, guard check on chat, fallback estimator |
| Light verdicts wrong for a real room | Additive reflection term, classes instead of model numbers, bands not numbers, season-based low-light judgement, manual override, validation tests |
| Too many or too few messages | One care message a day at most, drying-forecast scheduling for plants in trouble, bounded snooze, escalation, admin notice when nobody is reachable |
| Members' copies drift | State in the database, re-render from it, page sizing for the longest state, render queue |
| A dead bot looks healthy | Supervisor exits on a dead loop; heartbeat health check |
| Two instances | Lock file; polling conflict is fatal |
| API behaviour differs from the plan | Mandatory skill load, fake client, wire-level snapshot test, live pack before release |
| Parallel Leads drift apart or collide | One worktree and branch per track, disjoint folders, Chief-only shared files, a conformance suite per protocol that both the fake and the real code must pass, small frequent merges, file-based requests |
| A track stalls waiting for another | Every cross-track dependency is a protocol with a fake; "needs merged" is used only inside a track and for the end-to-end tasks |
| The Chief becomes a bottleneck | Tracks never wait for an answer; requests have a workaround; integration passes are frequent and small |
| A brief outgrows one session | Tasks were split; a Lead may split further and records it |
| Cost above the estimate | Measure effort before release; ledger per route; soft threshold notice |
| Onboarding fatigue | Lean intake, lazy facts, soil walk, calibration limit |
| Species thresholds and protocol numbers are starting values | Kept in one constants module, labelled as estimates in the interface, owner review of the seed table |

## 16. Release acceptance

1. Every track task is merged; every real implementation passes its conformance suite; the full `make check` passes on `main`; the end-to-end suite passes three times in a row.
2. The image builds; the container starts in offline mode and `/healthz` is green; killing the scheduler loop makes the process exit; a second instance refuses to start.
3. The Nginx site file passes a syntax check with placeholder certificates.
4. A backup taken while a photo is being added restores: every referenced asset opens and matches its hash, a timeline renders, missing derived images are regenerated.
5. Wire-level snapshot tests pass for every route; if live tests were approved, chat turn two reads the cache and structured routes return valid objects.
6. No secrets in the repository or image; logs from the end-to-end run contain no message text or `initData`.
7. `docs/RUNBOOK.md` and `docs/ACCEPTANCE.md` exist.
8. The first integration test passes: two members, three indoor plants. An unidentified plant with unknown history gets one requested observation and no invented care. A care message holds a watering and a rotation; one member opens the watering while the other records a not-ready reading in the Mini App; the watering advice changes and the rotation stays. The rotation is completed with the request replayed: one rotation, no watering. Next day the app restarts at 11:30 with the AI unavailable and every item has a guarded decision.
9. The two-person run passes: a reply about the fern while basil is active; an old button after a watering logged elsewhere offers "I already watered it"; undo of an entry, a reading and a bulk batch; a Thursday follow-up surviving a restart; a photo request whose recipient is removed; a late batch result that cannot overwrite a species correction.
10. Message volume: a healthy 20-plant household gets three to ten care days in a simulated month; onboarding 30 plants with five critical ones produces at most one care message per member per day; seven silent days with nothing overdue produce exactly one note.
11. Growing media: a reservoir plant is never blocked by a "wet" reading and gets refill tasks; a succulent is never pulled early by a preferred care day; a fern is watered when the top 2 cm is dry.
12. One plant that raises an error during evaluation does not stop the others' care message or a frost alert.
13. Light: a spot with no view of the window is not dark in a sunlit room; an east window's sun hours fall before solar noon; winter does not open a low-light risk on a plant that is adequate over the growing season.
14. The advice reference set reports its scores as counts, with model output scored before and after guards.

## 17. Facts checked

| Fact | Source |
|---|---|
| Bot API 10.5 (22 Nov 2026); aiogram 3.34.0 supports it; Python ≥ 3.11, < 3.16 | Bot API changelog; PyPI |
| Inline button `style` (primary, success, danger) and `disabled`; `callback_data` 1–64 bytes; `web_app` buttons only in private chats | docs.aiogram.dev |
| `sendMessageDraft` open to all bots since 9.5; it takes optional `can_stop` and `keep_on_stop`; the draft disappears when the bot sends the final message. Rich messages are `sendRichMessage` and `sendRichMessageDraft` | Bot API changelog |
| A bot can edit its own messages in private chats without a time limit; `deleteMessage` works only within 48 hours; a text message can be turned into a photo by a media edit | core.telegram.org/bots/api |
| Start parameters: up to 64 characters of `A–Z a–z 0–9 _ -` | core.telegram.org/bots/features (QA review) |
| Mini Apps: `initData` validation by HMAC-SHA-256 with `WebAppData`; vertical swipes can be disabled | core.telegram.org/bots/webapps |
| Open-Meteo: forecast endpoint and variables; `past_days` up to 92; hourly radiation is a preceding-hour mean; daylight-saving changes inside a request are ignored; the archive requires a Copernicus acknowledgement | open-meteo.com docs |
| pvlib 0.16.1, Python ≥ 3.11 | PyPI |
| Claude model IDs and prices; 512-token cache minimum on Sonnet 5.5 and Opus 5.5; TTLs and write multipliers; forced `tool_choice` and disabled thinking rejected; changing the output format invalidates the prompt cache; structured outputs do not support length or range limits; fallbacks are rejected by the Batch API | Claude Code's `claude-api` skill; platform.claude.com docs |
| Claude Code: `--model`, `--effort`, subagent frontmatter, the subagent-depth variable; `CLAUDE_CODE_EFFORT_LEVEL` overrides agent effort | code.claude.com/docs |
| Meta Muse Image: $0.01 per image, generation and editing | dev.meta.ai/models/muse-image |

**Not checked; confirm at build time:** whether `--effort xhigh` is accepted on the command line; Meta's API endpoint details and retention terms; Open-Meteo geocoding and archive endpoint details; UTF-16 length counting; Docker's behaviour on unhealthy containers and the polling-conflict error; which plant topics trip safety classifiers; real thinking-token volumes; how the SDK treats values outside removed schema limits; the light-model arithmetic in the QA review; a usable licence for a labelled plant image set.

## 18. Defaults

All of these live in configuration or one constants module. The owner may change any. Where a brief needs a value that is not here (estimator factors, chore intervals, sanity bounds, timeouts), the dev picks a starting value, marks it as one in the constants module, and reports it; the Lead records it in its status file. Values marked * are starting values for the horticultural and physical model, to be reviewed against use; the interface labels what depends on them as estimates.

| Area | Default |
|---|---|
| Times | Care message 08:00; evening reminder 19:00; quiet hours 22:00–07:00; nothing routine after 20:00; evaluation 06:00 |
| Reminder and escalation | No reminder within 3 h of a late care message; urgent alert 2 days past the original latest day for stressed or critical plants; admin notice after 48 h with no eligible recipient |
| Undo | 10 minutes for care entries, readings and bulk batches |
| Claim | Expires after 2 hours |
| Snooze | To tomorrow; allowance past the latest day: drought-tolerant 3 days, average 1 day, moisture-loving none; not offered for stressed or critical plants, follow-ups or treatments |
| Guards | Ready reading fresh for 24 h; wet veto 24 h; no watering advice within 12 h of a watering |
| Calibration | 3 cycles, one extra check per cycle, at most 5 calibration checks a day |
| Chore windows* | Rotate ±7 days; clean leaves ±7; feed −3/+7; pest check ±5; repot check ±14; intake question +14 |
| Recovery | Upgrade after 2 clean weeks with positive evidence; stall after 4 weeks, 8 in the dark months (months when typical outdoor daily light is under 40% of the yearly maximum) |
| Pest protocols* | Spider mites: 3 rounds, 5–7 days apart. Mealybug and scale: 4 rounds, 7–10 days. Thrips: 4 rounds, 5–7 days. Aphids: 3 rounds, 5–7 days. Fungus gnats: let the top soil dry, traps, no spray series. Neighbour radius 1 m. Clean inspections at about +7 and +21 days. |
| Weather alerts* | Frost: forecast minimum within 2 °C of the species minimum inside 36 h, urgent within 12 h. Heat: maximum ≥ 30 °C with strong direct sun. Gusts ≥ 60 km/h. Heating season: 5-day mean outdoor temperature under 12 °C. |
| Light classes* (survival / good growth, mol/m²/day, level plane) | Low light 0.5 / 1.5 · Medium 1 / 3 · Bright indirect 2 / 5 · Some direct sun 4 / 8 · Full sun 8 / 15 |
| Light model* | Reveal depth 0.2 m; glazing: single 0.88, double 0.78, low-e double 0.70, triple 0.62, with a standard incidence modifier per pane; glazed fraction 0.75 (the share of the opening that is glass); maintenance 0.9; ground albedo 0.2, 0.6 when snow depth is at least 2 cm; wall reflectance light 0.6, medium 0.4, dark 0.2; ceiling 0.7; floor 0.3; photon conversion 2.0 µmol/J for beam and 2.35 for diffuse; sun hour at DNI ≥ 120 W/m²; canopy samples: 1 point under 0.3 m wide, 3 under 0.6 m, 5 above; heatmap heights 0.3, 0.8, 1.2 m, grid 0.25 m, wall band 0.75 m |
| Verdicts and scorch* | "Very bright" from 3 × the good-growth minimum. Scorch: beam on the level plane above 300, 500 or 800 µmol/m²/s for no, low or medium sun tolerance, for at least 1 h a day, together with a move in the last 21 days or a spring rise (at least 1 h a day above that threshold this month after under 0.5 h last month) |
| Outdoor spots* | From the three chat answers: the building blocks the half of the sky behind the wall; the plant is taken as 0.8 m from the wall with its canopy 0.5 m up; a slab above is 2.5 m up and 1.5 m deep; a railing is 1.5 m from the wall and 1.0 m high, letting through 0 (solid), 0.8 (glass) or 0.75 (open bars) of the light |
| Weather thresholds* | Rain event: at least 2 mm in 24 h on an exposed pot. Heat alert's "strong direct sun": DNI ≥ 600 W/m² with the beam reaching the plant |
| Mini App | `initData` freshness 24 h |
| Throttle | Callbacks: one per second per member; extra taps are answered and ignored. Texts are queued and handled in order, never dropped. Album parts are exempt. |
| Mini App limits | 30 requests per 10 s per member, 5 writes per 10 s; 30 failed authentications per minute overall |
| Delivery | Uncertain after a 10 s timeout, one retry; render queue coalesces within 1 s |
| Urgent alerts in quiet hours | Frost at once; other urgent alerts at the end of quiet hours |
| Foundation | Outbox: 5 delivery attempts per subscriber. Scheduler tick: 30 s. Old navigation screens deleted only under 47 hours old. |
| Pests: "same shelf"* | Both plants on a shelf preset, in the same room, within 2 m |
| AI limits | `max_tokens` 32,000 on `species_profile` and `rescue_plan`; 16,000 on every other route, including chat |
| AI | Session idle 30 min; rolling summary about 250 tokens; dossier at most about 900 tokens; re-evaluations within 30 min collapsed |
| Limits | Art cap 500 images; backups kept 14 days; invites expire after 48 h |

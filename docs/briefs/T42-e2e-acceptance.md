# T42 — End-to-end harness and the first integration test

Track: integration · Agent: dev-core · Order: 1 · Needs merged: T10, T14, T30, T35, T37, T13, T22, T26, T40, T23, T33 · Builds against fakes of: the Claude client; any track not yet merged, each behind a switch

## Goal

A harness that starts the real application, as production does, with fakes only at its edges, and drives it through simulated days and two people's private chats. Then one integration test that proves the main path works across services, engine, bot handlers, nudge delivery and the Mini App API. This task runs on `main` under the Chief Lead. The full scenario suite is T52 and T53; do not write it here.

## You own

`tests/e2e/__init__.py`, `tests/e2e/conftest.py`, `tests/e2e/harness.py`, `tests/e2e/fixtures/**`, `tests/e2e/test_first_integration.py`, `tests/e2e/test_harness.py`. T52 (`tests/e2e/care_nudges/**`) and T53 (`tests/e2e/system/**`) later use your harness read-only, so give it the helpers listed below as a stable, documented API.

## Read first

`docs/contracts/app.md`, `care-rules.md`, `engine.md`, `nudges.md`, `web-api.md`, `bot-framework.md`, `services.md`, `light-weather.md`, `ai-routes.md`. Read only: `src/plantnurse/app.py`, `tests/conftest.py`, `tests/fakes/plugin_core.py`, `tests/fakes/plugin_edges.py`, `tests/fakes/telegram.py`, `tests/fakes/claude_client.py`, `tests/fakes/household.py`, `tests/contracts/README.md`.

## Build

### 1. Harness (`tests/e2e/harness.py` and helpers)

- **Start.** `build_app(settings, clock, telegram_transport, ai_client)` with test settings (`ENV=test`, dummy secrets, a temporary `DATA_DIR`), a `ManualClock`, the recording Telegram transport from `tests/fakes/telegram.py`, and the fake Claude client from `tests/fakes/claude_client.py`. Services (T10, T14), the engine and nudge planning (T30, T35, T37), the bot (T13, T22, T26, T40) and the Mini App API (T23, T33) are always real.
- **Tracks not yet merged, behind switches.** The light, weather and render packages (T11, T15, T20, T27, T32), the AI package (T12, T21, T25, T31, T36), the care package (T34), plant chat (T44) and art (T43) may or may not be on `main` when you start. The harness has one switch per package: `real` when the package is on `main`'s registration list, otherwise `fake`, which registers that package's protocol fakes from `tests/fakes/` through the `packages` override of `build_app`. Each switch defaults to `real` when the package is importable and `fake` otherwise, and a test can force either. The report states which packages ran real and which ran as fakes. When a package's fake is used, its protocol behaviour comes from the fake (for example the fake PlantIntelligence answers "unknown" for the unidentified plant, and the fake DecisionAdvisor fails on request).
- **Weather.** When `weather/` is real, Open-Meteo responses are served from recorded JSON fixtures in `tests/e2e/fixtures/weather/` through respx: geocoding for Berlin, a forecast with clear and overcast days, and three years of archive hours. Write these fixtures in Open-Meteo's response format with UTC timestamps. No request leaves the process.
- **Time.** `advance_to(local datetime)` moves the clock forward and drives the foundation's scheduler tick (heartbeat, outbox dispatcher, the engine's job runner) at every due time of a job in the container's job registry that falls in between, then drains the outbox and the per-chat render queues. It never sleeps in real time. A simulated month must run in seconds.
- **Members.** A helper per member that acts in that member's own private chat through real updates on the recording transport: `send_text`, `send_photo`, `send_album(n)`, `reply_to(message, text)`, `tap(message, button_label)` and `tap_data(message, callback_data)` (for replaying an old or repeated callback). Query helpers: the member's received messages, the current text and buttons of a message after every edit, and the member's live screen.
- **Mini App.** `miniapp(member)` returns an HTTP client for the real FastAPI app that sends `Authorization: tma <initData>`, with `initData` built and signed by the harness from the dummy bot token exactly as Telegram does (HMAC-SHA-256 keyed from the token with the constant `WebAppData`). No development bypass is used.
- **AI.** `ai.script(...)` scripts responses on the fake client; `ai.unavailable()` and `ai.available()` switch outages.
- **Restart.** `restart(crash=False)`: stop the app through its shutdown path (or, with `crash=True`, drop it without running shutdown, as a killed process would), keep the data directory, the clock and the transport's history, and build and start a new app on the same files.
- **Logs.** Capture every log line the app writes during a test. `assert_logs_clean(texts)` fails if any captured line contains any of the given message texts, captions, chat answers or `initData` strings.
- **Household.** Load members and plants from `tests/fakes/household.py` through the real services (`load_household`), selecting a subset by key when a test asks for one.

### 2. The first integration test (`tests/e2e/test_first_integration.py`)

Two members (admin Alex, helper Anna) and three indoor plants from the canonical household: `monstera` (healthy, soil, average; give it three completed watering cycles with `seed_cycles` so it is past calibration), `fern` (stressed, soil, moisture-loving), and `unknown_plant` (species, medium and last watering unknown, new to the home). No outdoor setup and no city-dependent light. Each step asserts both private chats, the Today screen and the care history.

1. **No invented care.** `unknown_plant` exists with unknown history. Its first watering-related item is a check (a request for one observation), never a watering. It has no care entry of any kind and no care cycle. Its card shows "unknown" for species, medium and last watering. A variant: the same plant with a last watering reported at intake as "about a week ago" has exactly one care entry, approximate, with origin `intake`, still no care cycle, and its first item is still a check.
2. **A care message.** Set the monstera's watering due and a rotation due on the same day. At 08:00 each member receives exactly one care message; the monstera has a watering item and a rotation item; nothing is sent to any group chat.
3. **Conflicting evidence.** Alex taps the monstera's watering item and sees its action sheet. Anna records "still moist" for the monstera through the Mini App API. The watering advice changes: Alex's sheet, when redrawn or tapped, shows the current position (no watering advised, with Anna's reading named as a fact) and offers "I already watered it"; no watering is recorded unless Alex chooses it. The rotation item is still open in both copies.
4. **Replay.** Alex completes the rotation, and the same callback is delivered again (`repeat`). Result: exactly one rotation care entry and zero waterings in the history; both members' copies show the rotation done by Alex.
5. **Restart at 11:30 with the AI unavailable.** Stop the app on the evening of day 1 (crash). Set the clock to 11:30 on day 2 and make the fake Claude client unavailable. Start a new app. Then: the morning evaluation runs once on startup for day 2; every plant has a decision for day 2 that is marked fallback and passes the guards (`unknown_plant` and the stressed fern get "check first"; no plant gets "water" without the evidence the guards require); if day 2 is a care day, each member receives exactly one care message, released at once because 08:00 has passed and 20:00 has not; the history still holds exactly one rotation and Anna's reading, and no waterings.
6. **Logs.** `assert_logs_clean` passes for every text the members sent and every `initData` the harness generated.

## Acceptance criteria

- `make check-scope PKG=e2e` passes.
- The first integration test passes three runs in a row with identical recorded Telegram traffic, and finishes in under 30 seconds.
- It uses the real services, engine, nudge planning, bot handlers, nudge delivery and Mini App API, started through `build_app`; the only fakes are the Claude client, the Telegram transport, recorded weather, the clock, and the switched protocol fakes for unmerged packages, each named in the report. A harness test shows that forcing a switch to `fake` registers the fake and forcing it to `real` on an unmerged package fails with the package name.
- No test opens a socket; every outgoing Telegram call is recorded; no call goes to a non-private chat.
- Step 3 is shown from both sides: the Mini App request returns success, and the callback Alex sends afterwards produces the "advice changed" answer with "I already watered it" and records nothing by itself.
- Step 4 asserts one rotation and zero waterings in the database, not only in the chat text.
- Step 5 asserts on the database (one decision per plant for day 2, each marked fallback; one evaluation run for day 2) and on the transport (at most one care message per member on day 2).
- A harness self-test shows `advance_to` across 30 simulated days completes in under 5 seconds with an empty household, and `restart(crash=True)` loses no committed data.
- A defect found in another package is not fixed here: the step is marked `xfail(strict=True)` with the defect described in its reason, and the report lists it with the owning package so the Chief can file it.

## Out of scope

Every other scenario (T52, T53). The demo seed and `docs/ACCEPTANCE.md` (T53). Changes to any package outside `tests/e2e/`, to `tests/fakes/` or to `tests/conftest.py`: request them instead.

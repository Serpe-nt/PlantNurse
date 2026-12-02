# T04 — Fakes and conformance suites II

Track: foundation · Agent: dev-core · Order: 3 (together with T03) · Needs merged: T02 · Builds against fakes of: —

## Goal

What the tracks need to build against the system's edges before they exist: an in-memory fake for every protocol in `light-weather.md`, `ai-routes.md`, `render.md`, `art.md` and `bot-framework.md`; a conformance suite per protocol that the fake passes today and the real implementation must pass later; a recording Telegram transport; and a fake Claude client. T03 runs at the same time and covers services, engine, nudges and the care advisor, the sample household and the shared test configuration. After the foundation these files are Chief-only.

## You own

- `tests/fakes/light_weather.py`, `tests/fakes/ai_routes.py`, `tests/fakes/render.py`, `tests/fakes/art.py`, `tests/fakes/bot_framework.py`, `tests/fakes/telegram.py`, `tests/fakes/claude_client.py`, `tests/fakes/factories_edges.py`, `tests/fakes/plugin_edges.py`.
- `tests/contracts/light_weather.py`, `tests/contracts/ai_routes.py`, `tests/contracts/render.py`, `tests/contracts/art.py`, `tests/contracts/bot_framework.py`, `tests/contracts/test_fakes_edges.py`.
- `tests/meta_edges/**` (tests of the transport, the Claude client and your other helpers).

T03 owns the files listed in T03's "You own": `tests/conftest.py`, `tests/fakes/__init__.py`, `services.py`, `engine.py`, `nudges.py`, `care_advisor.py`, `factories.py`, `household.py` and `plugin_core.py` in `tests/fakes/`, and `__init__.py`, `subject.py`, `README.md`, `services.py`, `engine.py`, `nudges.py`, `care_advisor.py` and `test_fakes_core.py` in `tests/contracts/`. Do not create or edit them. Every other file in `tests/fakes/` and `tests/contracts/` is yours, as listed above. If T03's files are not there yet when you start, write your code against the `Subject` definition below and run your tests once they appear.

## Read first

`docs/contracts/domain.md`, `light-weather.md` and its fixture `docs/contracts/fixtures/room_frame_east_west.json`, `ai-routes.md`, `render.md`, `art.md`, `bot-framework.md`, `events.md`, `app.md`, `config.md`. Load the bundled `claude-api` skill before writing the fake Claude client. Read only: `src/plantnurse/container.py`, `app.py`, `clock.py`, `src/plantnurse/domain/**`.

## Build

### 1. Fakes

- One in-memory class per protocol in your five contract files, in the module named after the contract: Weather (including geocoding) and Light, two separate protocols, in `light_weather.py`; PlantIntelligence, species knowledge, DecisionAdvisor, PhotoComparison, Chat, Router and the ledger queries in `ai_routes.py`; Render in `render.py`; ArtLibrary in `art.py`; the bot framework's registration and named slots (routers, screens, Home menu and checklist, card and room actions, Today annotations and actions, task sheets, start payloads, text and photo fallbacks, care-message lines) in `bot_framework.py`. If one of these contracts names a protocol not in this list, fake it too.
- Each fake implements its protocol fully: mypy accepts it where the protocol is expected, and it behaves as the contract says. Every fake takes a clock and never calls `datetime.now()`. Each exposes test controls in its docstring: scripted answers, injected failures ("raise on the next call", "unavailable"), and a call log.
- Behaviour the tracks rely on:
  - Light: light verdicts `too_dark`, `low`, `good`, `very_bright` with scorch as a separate flag; verdict and risk queries take the light class and sun tolerance as arguments; low light is judged on the mean of the six brightest months; with no location, light answers "not available". The class thresholds (survival / good growth, mol/m²/day): low light 0.5 / 1.5, medium 1 / 3, bright indirect 2 / 5, some direct sun 4 / 8, full sun 8 / 15; "very bright" from 3 × the good-growth minimum. Scripted daily light per plant. The fake follows the room frame: rotation is the compass azimuth of the room's +y axis, walls by outward normal A = rotation, B = rotation + 90°, C = rotation + 180°, D = rotation + 270°, so it passes the Chief's shared east/west fixture at `docs/contracts/fixtures/room_frame_east_west.json` (an east window gets beam only before solar noon, a west window only after). Read that file; never create or copy it.
  - Weather: scripted forecasts, measured hours, weather alerts (frost, heat, gusts) and rain events for exposed pots; with no location it answers "not available". Attribution texts "Weather data by Open-Meteo.com" and "Generated using Copernicus Climate Change Service information".
  - Geocoding (part of Weather): scripted candidates for a city name, including none and an unavailable mode.
  - AI fakes: identification returns up to three candidates with confidence, or "unknown"; diagnosis returns ranked causes, typed actions, a follow-up with an issue key and any pest type; the decision advisor returns the decision shape (action water / check first / skip / alert, due in days, urgency, amount and technique hint, reason, confidence, days to next review, extra tasks, optional status suggestion, optional question) or fails on request; PhotoComparison returns better, same, worse or inconclusive; Chat streams scripted text and also provides `end_member_sessions(member, purge)` (ends that member's sessions and, with `purge`, deletes their transcripts and summaries) and `resolve_suggestion(id, accepted)` (applies or drops a proposed fact update once); the Router answers from a scripted roster, accepts the list of plants an unmapped message showed, and can return "ask" (with those plants as the choices) instead of a plant; ledger queries return totals per route and model. Results carry the plant revision they were based on.
  - Render returns deterministic image bytes and a cache key; ArtLibrary returns approved assets only, and nothing when no Meta key is configured.
  - Bot framework: slot registries that record what a package registered, in registration order, and reject a duplicate callback prefix.

### 2. Conformance suites

- One suite per protocol: a base class whose name does not start with `Test` (`LightConformance`, `WeatherConformance`), requesting one fixture, `subject`, which returns T03's `Subject`:

  ```python
  @dataclass(frozen=True)
  class Subject(Generic[T]):
      impl: T            # the implementation under test
      clock: ManualClock # the clock it uses
      arrange: Any       # creates prerequisites through the implementation's own protocols
  ```

  imported from `tests.contracts.subject`.
- Each suite tests what the contract states, through the protocol only: every method's normal path, every documented error, every rule above. Never internals. Suites must not assume a fake's scripted values: they arrange inputs and check relations (for example, a plant scripted or modelled above the good-growth minimum gets `good` or `very_bright`).
- `tests/contracts/test_fakes_edges.py` subclasses every suite with a `subject` built on your fakes. A later task runs a suite against its real code with the recipe in T03's `tests/contracts/README.md`.

### 3. Recording Telegram transport (`tests/fakes/telegram.py`)

An aiogram `BaseSession` subclass, passed to `build_app` as `telegram_transport`.

- Records every Bot API call: method, chat ID, parameters, attached files, rendered text and markup.
- Returns realistic results: message IDs increasing per chat, edited messages, file IDs for uploads.
- Serves `getUpdates` from a queue, so real polling can run. Helpers build and enqueue updates for a member: `text`, `reply_to(message_id, text)`, `photo`, `album(n)` (n photo updates sharing one media group ID), `document_photo` (a photo sent as a file carrying EXIF GPS), `callback(message_id, data)`, and `repeat(update)` (the same update delivered twice).
- Scripted errors per method and chat: 409 conflict on `getUpdates`; 429 with retry-after; 400 "message is not modified"; 400 "message can't be deleted"; 400 "message to edit not found"; 403 "bot was blocked by the user"; a timeout with no response (for uncertain delivery).
- Query helpers: everything sent to a chat; the current text and buttons of a message after all edits; a callback's answer. An assertion helper fails on any call to a chat that is not private (negative chat IDs), except the single "private chats only" notice the caller names.

### 4. Fake Claude client (`tests/fakes/claude_client.py`)

Shaped like the `AsyncAnthropic` client that `build_app` receives, for the parts the AI package uses (confirm them in the `claude-api` skill): message creation, streaming, token counting, model lookup, and batches.

- Records every request verbatim, so later tasks can snapshot the wire format and check request-prefix invariants.
- Responses are scripted by matcher functions over the request (helpers match on the model and on a marker string in the system block). A scripted response sets content (text, or the JSON a structured output returns), `stop_reason` (`end_turn`, `refusal`, `max_tokens`), usage including cache-creation and cache-read input tokens, the served model, and stream events for streamed routes.
- Failure modes: the SDK's typed exceptions (connection error, rate limit, server error, timeout); `unavailable()` makes every call raise until `available()`.
- An unmatched request raises an error that shows the request; no test ever gets a silent default.
- Usage totals per model, so the ledger can be checked against them.

### 5. Factories and fixtures

- `tests/fakes/factories_edges.py`: `species_profile` (light class, sun tolerance, watering sensitivity class, humidity need, misting helps, temperature limits, feeding months, toxicity), `weather_hours` (UTC timestamps, radiation, temperature, precipitation, wind, snow depth), `analysis`, `decision_result`. Fixed values only.
- `tests/fakes/plugin_edges.py`: the fixtures `recording_transport`, `fake_claude`, `fake_light`, `fake_weather`, `fake_intelligence` (T03's conftest loads this plugin when it exists).

## Acceptance criteria

- Your checks cover only your own files, because T03 writes in the same folders at the same time: ruff and mypy pass on every file in your "You own" list (run on those paths explicitly, not on whole folders), `make check-scope PKG=meta_edges` passes, and `pytest tests/contracts/test_fakes_edges.py tests/meta_edges` passes.
- A test in `tests/meta_edges/` reads the protocol headings in `light-weather.md`, `ai-routes.md`, `render.md`, `art.md` and `bot-framework.md` and fails if any protocol lacks a fake or a suite.
- mypy accepts each fake where its protocol is expected (one typed assignment per fake).
- Light suite against the fake: each class threshold pair as listed; 3.1 × good growth gives `very_bright`; a plant adequate over the six brightest months but dark in December is not `too_dark`; no location gives "not available". The Light fake passes the shared east/west fixture `docs/contracts/fixtures/room_frame_east_west.json`, read from that path (a test fails if a copy of it exists under `tests/`).
- Weather and PhotoComparison each have their own suite, passing against their fakes. Chat suite: `end_member_sessions(member, purge=True)` leaves that member no session and no transcript while another member's stay; `resolve_suggestion` applied twice has the effect of once. Router suite: given an unmapped reply whose text names no plant and the two plants the message showed, it returns "ask" with those two plants.
- Recording transport: `album(6)` produces six updates with one media group ID; `repeat` delivers the same update ID twice; each scripted error raises the aiogram exception type the real API would cause; a send to chat ID -100123 fails the private-chat assertion; the current text of a message reflects its last edit.
- Fake Claude client: a scripted structured response is returned for a matching request; an unmatched request raises showing the request; `unavailable()` makes the next three calls raise the SDK's connection error and `available()` restores answers; a streamed response yields its events in order; a scripted refusal sets `stop_reason` to `refusal`; usage totals equal the sum of scripted usage.
- No file outside your owned list is created or changed; your fakes and factories give identical data on two runs.

## Out of scope

Everything T03 owns (services, engine, nudges and care-advisor fakes and suites, the household, `tests/conftest.py`, `subject.py`, the README). Real implementations. Recorded Open-Meteo fixtures (T42). If a contract is ambiguous, implement the reading you think right and list it under "Requests".

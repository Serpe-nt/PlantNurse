# T01 — Foundations

Track: foundation · Agent: dev-core · Order: 1 · Needs merged: T00 (contracts) · Builds against fakes of: —

## Goal

A repository that five parallel tracks can build in without touching each other: an installable project with every dependency pinned up front, a Makefile with scoped checks, configuration, an injectable clock, one logging setup with redaction, the transactional outbox, the `package_state` store, and the application skeleton (composition, supervisor, health, single-instance lock, offline mode, pre-migration backup). After this task every file you create becomes Chief-only: no track may edit it later, so anything a track would need must exist now.

If this proves too large for one session, the Chief Lead may split it at this line: T01a is Build 1–5 (project, Makefile, configuration, clock, logging); T01b is Build 6–9 (outbox and events, package state, database plumbing and backup, application skeleton).

## You own

- Top level: `pyproject.toml`, `uv.lock`, `Makefile`, `.gitignore` (extend the Chief's), `.gitattributes`, `.env.example`, `alembic.ini`.
- `src/plantnurse/`: `__init__.py`, `__main__.py`, `app.py`, `container.py`, `supervisor.py`, `health.py`, `config.py`, `clock.py`, `events.py`, `state.py`, `logging.py`.
- `src/plantnurse/db/`: `__init__.py`, `engine.py`, `backup.py`, `migrate.py`, `migrations/env.py`, `migrations/script.py.mako`, `migrations/versions/0001_core.py`, `models/__init__.py`, `models/base.py`, `models/core.py`.
- `tests/__init__.py`, `tests/foundation/**`.

T02 takes over `db/engine.py`, `db/models/**` and `db/migrations/versions/**` after you. T03 and T04 own `tests/conftest.py`, `tests/fakes/**` and `tests/contracts/**`; do not create them.

## Read first

`docs/contracts/app.md`, `config.md`, `events.md`, and the parts of `domain.md` that define the `outbox` and `package_state` tables. Skim every other contract file once so the dependency list covers what the tracks will need.

## Build

### 1. Project

- Python 3.13, `uv`, `src/` layout, package `plantnurse`. `.gitattributes` forces LF line endings.
- Pin every runtime dependency now, at the latest stable release that satisfies the constraint, and record each version in your report:
  - aiogram 3.34.x (Bot API 10.5); `anthropic` (latest stable; load the bundled `claude-api` skill to confirm the package name and minimum version); SQLAlchemy 2.x with aiosqlite; Alembic; pydantic 2 and pydantic-settings; FastAPI; uvicorn; httpx; pvlib 0.16.x; NumPy; matplotlib; Pillow; rapidfuzz; tzdata (the slim runtime image has no system zone data).
- Pin every dev dependency now: pytest, pytest-asyncio, time-machine, hypothesis, pytest-socket, respx (recorded HTTP responses for Open-Meteo and Meta), syrupy (wire-level snapshot tests), ruff, mypy, and the type stubs mypy asks for.
- If a contract file names a library not in these lists, add it and say so in the report.
- pytest configuration in `pyproject.toml`: `asyncio_mode = "auto"`; `pythonpath = [".", "src"]` so test modules can import `tests.contracts.*` and `tests.fakes.*`; a registered `live` marker; `addopts` deselects `live` by default. `tests/__init__.py` exists so `tests` is an importable package.
- `.gitignore` covers at least `.env`, `data/`, `claude.zip`, `.venv/`, `__pycache__/`, `.mypy_cache/`, `.ruff_cache/`, `.pytest_cache/`, `webapp/node_modules/`, `webapp/dist/`.

### 2. Makefile

| Target | Does |
|---|---|
| `check` | Full gate, Chief only: ruff and mypy over `src/` and `tests/`, all of pytest, then `check-web` |
| `check-scope PKG=<package>` | ruff and mypy over whichever of `src/plantnurse/<package>` and `tests/<package>` exist, then `pytest tests/<package>`. Fails with a usage message when `PKG` is missing or neither path exists. `PKG=foundation` (tests only) and `PKG=e2e` are valid. `PKG=deploy` covers `scripts/backup.py`, `scripts/restore.py`, `scripts/doctor.py` and `tests/deploy/` (there is no `src/plantnurse/deploy`) |
| `check-web` | If `webapp/` does not exist, prints "no webapp yet" and succeeds. Otherwise runs `npm ci` in `webapp/` when `webapp/node_modules` is missing, then `npm run check` there |
| `test PKG=<package>` | pytest for `tests/<package>`; without `PKG`, all tests |
| `lint` | ruff and mypy over everything |
| `run` | Starts the app from `.env`; refuses, with exit code 2 and the message "make run is for ENV=dev only", unless the loaded `ENV` is `dev` |
| `migrate` | Runs `db/migrate.py`'s upgrade, including the pre-migration backup |

**Scoped mypy.** Configure mypy (strict mode for `src/`) with `follow_imports = "silent"`, so a scoped run analyses imported modules for types but reports errors only in the paths it was given. Another package's half-finished code must not fail `check-scope` for this one. Prove it in a test or a stated manual check: put a deliberate type error in a throwaway package, run `check-scope` for a different package, and see it pass.

### 3. Configuration (`config.py`, `.env.example`)

- One pydantic-settings class reading every variable `config.md` lists. Secrets are `SecretStr` and never appear in `repr`, `str` or logs. A missing or malformed required value fails at startup with a message naming the variable and nothing else of its value.
- `ENV` is one of `dev`, `test`, `production`, and defaults to `production` when unset. `.env.example` sets `ENV=production`.
- Expect at least these (config.md is authoritative; if it differs, follow it): `ENV`; `TELEGRAM_BOT_TOKEN` (secret, required); `TELEGRAM_BOT_USERNAME`; `ADMIN_USER_ID` (required, a positive integer); `ANTHROPIC_API_KEY` (secret, required); `META_API_KEY` (secret, optional); `PLANTNET_API_KEY` (secret, optional; the Pl@ntNet switch itself is a household setting, off by default); `DATA_DIR` (default `/data`); `WEB_HOST` (default `0.0.0.0`) and `WEB_PORT` (default `8080`) inside the container; `APP_PORT` (default `8087`, used by compose only); `PUBLIC_BASE_URL` (default `https://plantnurse.built2spark.com`); `TELEGRAM_OFFLINE` (default `0`); `LOG_LEVEL` (default `INFO`); an optional spend soft threshold (unset means no notice); and the three Telegram capability flags (button styles, message drafts, rich messages), each with the default `config.md` gives.
- Derived paths, from `DATA_DIR`: `plantnurse.sqlite3`, `photos/`, `render/`, `art/`, `backups/`, `plantnurse.lock`.
- The defaults below go into `config.py` wherever `config.md` places them there (horticultural and light constants may belong to other packages' constants modules; follow `config.md`). Tests assert every value you implement.

| Area | Default |
|---|---|
| Times | Care message 08:00; evening reminder 19:00; quiet hours 22:00–07:00; nothing routine after 20:00 (delivery cut-off); evaluation 06:00 |
| Reminder and escalation | No reminder within 3 h of a late care message; urgent alert 2 days past the original latest day for stressed or critical plants; admin notice after 48 h with no eligible recipient |
| Undo | 10 minutes for care entries, readings and bulk batches |
| Claim | Expires after 2 hours |
| Snooze | To tomorrow; allowance past the latest day: drought-tolerant 3 days, average 1 day, moisture-loving none; not offered for stressed or critical plants, follow-ups or treatments |
| Guards | Ready reading fresh for 24 h; wet veto 24 h; no watering advice within 12 h of a watering |
| Calibration | 3 cycles, one extra check per cycle, at most 5 calibration checks a day |
| Chore windows | Rotate ±7 days; clean leaves ±7; feed −3/+7; pest check ±5; repot check ±14; intake question +14 |
| Recovery | Upgrade after 2 clean weeks with positive evidence; stall after 4 weeks, 8 in the dark months |
| Weather alerts | Frost within 2 °C of the species minimum inside 36 h, urgent within 12 h; heat ≥ 30 °C with strong direct sun; gusts ≥ 60 km/h; heating season when the 5-day mean outdoor temperature is under 12 °C |
| Mini App | `initData` freshness 24 h |
| Throttle | Callbacks: one per second per member; extra taps are answered and ignored. Texts are queued and handled in order, never dropped. Album parts are exempt |
| Mini App limits | 30 requests per 10 s per member, 5 writes per 10 s; 30 failed authentications per minute overall |
| Delivery | Uncertain after a 10 s timeout, one retry; render queue coalesces within 1 s |
| Urgent alerts in quiet hours | Frost at once; other urgent alerts at the end of quiet hours |
| Foundation | Outbox: 5 delivery attempts per subscriber. Scheduler tick: 30 s. Old navigation screens deleted only under 47 hours old |
| AI limits | `max_tokens` 16,000 without streaming, 32,000 on streamed routes |
| AI | Session idle 30 min; rolling summary about 250 tokens; dossier at most about 900 tokens; re-evaluations within 30 min collapsed |
| Limits | Art cap 500 images; backups kept 14 days; invites expire after 48 h |

- `.env.example` lists every variable with a dummy value (never a real-looking token) and a one-line comment.

### 4. Clock (`clock.py`)

A `Clock` protocol with `now()` returning an aware UTC datetime, plus helpers that convert to and from the household time zone (`zoneinfo`). A `SystemClock`, and a `ManualClock` whose time is set and advanced by tests. No other module in the project may call `datetime.now()`, `datetime.utcnow()` or `time.time()` for logic; add a ruff rule or a test that scans `src/` for those calls (allowing `clock.py` itself).

### 5. Logging (`logging.py`)

- One `configure_logging(settings)` that sets up the root logger and makes the `uvicorn`, `uvicorn.error`, `uvicorn.access`, `aiogram` (and its children) and `sqlalchemy` loggers propagate to it with no handlers of their own. Output is one JSON object per line on stdout: UTC timestamp, level, logger, message, and any structured fields.
- **Redaction** runs on the formatted output of every record, from any logger: Telegram bot tokens (`<digits>:<35 or more of A–Z a–z 0–9 _ ->`), Anthropic keys (`sk-ant-…`), the literal values of every secret in the settings (this is how Meta and Pl@ntNet keys are caught, whatever their format), `initData` hashes (`hash=` followed by 64 hex characters) and any `Authorization: tma …` value. Each becomes `[REDACTED]`.
- **Content rule.** Logs carry update types and identifiers (update ID, user ID, chat ID, message ID, plant ID, task ID), never message text, captions, chat answers or `initData`. Provide `update_fields(update)`, which extracts only those identifiers from an aiogram update, for the bot package to use. Configure the uvicorn access log without query strings. Fix the `sqlalchemy.engine` logger at `WARNING` regardless of `LOG_LEVEL`, and create engines with `hide_parameters=True`, so SQL parameters never reach a log.

### 6. Outbox and events (`events.py`, `db/models/core.py`)

- Every event type `events.md` lists, as a frozen pydantic model in `events.py`, including member removed, purge requested, claim expired and spend threshold crossed.
- The `outbox` table as `domain.md` defines it. `emit(session, event)` writes an event in the caller's open transaction, so the change and its event commit or roll back together.
- `subscribe(event_type, subscriber_name, handler)` registers an async handler. The subscriber interface documents that a handler may receive the same event more than once and must reach the same end state.
- A dispatcher delivers committed events in outbox order to every subscriber of their type, tracking delivery per subscriber (in the columns `domain.md` gives). It is woken after each commit that emitted events and on every scheduler tick. A failing handler is retried with backoff up to 5 delivery attempts per subscriber, then marked failed and logged at error level; it never blocks delivery to other subscribers or later events for other subscribers.
- At startup, everything still pending is replayed before the loops start.

### 7. Package state (`state.py`)

The `package_state` table (package, key, JSON value, updated-at) and an API: `get(session, package, key)`, `set(session, package, key, value)` in the caller's transaction, `delete`, and `list(package, prefix)`. Values are stored as canonical JSON (sorted keys). A package reads and writes only its own namespace: the API takes the package name from a handle created once per package (`container.state_for("engine")`), not from a free argument on every call. Values over 64 KB are refused. This is the documented workaround when a track needs a column that does not exist yet.

### 8. Database plumbing (`db/`)

- `engine.py`: an async engine and a short-transaction session helper for one SQLite file. T02 adds the connection pragmas.
- `models/base.py`: the declarative base and naming convention. `models/core.py`: `outbox` and `package_state`.
- Alembic configured for the async engine, with migration `0001_core` creating your two tables. T02 replaces it with the full initial migration.
- `backup.py`: `backup_database(db_path, dest_path)` using Python's `sqlite3` online backup API (no `sqlite3` command-line tool), safe while other connections write in WAL mode. The copy is created with file mode 600 and passes `PRAGMA integrity_check`. T41's `scripts/backup.py` and `scripts/restore.py` are thin command-line wrappers around it.
- The nightly backup job, registered by the foundation in the container's job registry (Build 9): it runs once per local date, writes `backups/nightly-<UTC yyyymmdd>.sqlite3` with `backup_database`, and deletes nightly database copies older than 14 days. Photo and art archiving stays with T41's `scripts/backup.py`.
- `migrate.py`: `upgrade_to_head(settings, clock)`. If the database file exists, holds data, and its revision differs from head, it first writes `backups/pre-migrate-<from>-to-<to>-<UTC yyyymmddTHHMMSSZ>.sqlite3` with `backup_database`, then upgrades. A fresh or empty database, or one already at head, is not backed up. If the backup fails, no migration runs and the error is raised.

### 9. Application skeleton (`container.py`, `app.py`, `supervisor.py`, `health.py`, `__main__.py`)

Follow `app.md`; where it is silent, use these rules.

- **Container.** Holds settings, clock, session factory, the event bus, the package-state handles, the aiogram `Bot` and `Dispatcher`, the FastAPI app, the job registry, startup and shutdown hooks, and a registry of protocol implementations (`provide(protocol, impl)`, `get(protocol)`; `get` of an unregistered protocol raises an error naming it).
- **Job registry (storage only).** `container.jobs.add(name, schedule, after, coro)` exactly as `app.md` defines it: a package registers a named job with its schedule, the jobs it must run after, and the coroutine to call, without depending on the engine. The registry stores and lists jobs; it never runs them. A duplicate name is refused with the name.
- **Registration.** Every package exposes `register(container)`. `app.py` holds one explicit ordered list of package module names; the Chief adds a package to it when the package is merged. `build_app` imports each listed module and calls its `register`. A listed module that cannot be imported, or has no `register`, fails startup with its name. In this task the list holds no feature packages yet.
- **`build_app(settings, clock, telegram_transport, ai_client, *, packages=None)`** returns an app object with `start()` and `stop()`, without starting anything itself. `telegram_transport` is an aiogram `BaseSession` (production: the default aiohttp session; tests: T04's recording transport). `ai_client` is the `AsyncAnthropic` instance (production) or T04's fake Claude client; only `ai/` code ever uses it, through the container. `packages` overrides the list for tests.
- **Loops.** Three: Telegram polling, the scheduler, and the web server.
  - The scheduler tick loop is yours. It ticks every 30 seconds: it records its heartbeat, runs the outbox dispatcher, and calls the job runner. The engine (T30) registers that job runner through `register(container)` as `app.md` describes; it reads the job registry and decides which jobs are due. Until a runner is registered, the loop calls a minimal built-in runner that runs only the foundation's own nightly backup job once per local date. A runner or job that raises is logged and does not end the loop.
  - The web server is uvicorn serving the container's FastAPI app on `WEB_HOST:WEB_PORT`, with uvicorn's own signal handlers off (check how the pinned uvicorn version disables them).
  - Polling uses aiogram's dispatcher with `handle_signals=False`. Each successful `getUpdates` records the polling heartbeat.
- **Supervisor.** In order: take an exclusive non-blocking lock (`fcntl.flock`) on `DATA_DIR/plantnurse.lock`; if it is held, log "another PlantNurse instance holds <path>" and exit with code 2. Configure logging. Run `upgrade_to_head` (with its pre-migration backup). Replay the outbox. Start the three loops. If any loop ends, for any reason, stop the others and exit with code 1. One handler for SIGTERM and SIGINT performs the only shutdown path, in this order: polling, scheduler, web, database; a clean signal shutdown exits 0.
- **Polling conflict.** HTTP 409 from `getUpdates` (another process polls with the same token) is fatal: the polling loop ends with the log line "polling conflict: another process is using this bot token", and the supervisor exits 1. Check in the aiogram 3.34 docs or source how the conflict error surfaces and whether the dispatcher retries it by default; if it does, make it stop.
- **Offline mode.** With `TELEGRAM_OFFLINE=1` polling does not start, the web server and scheduler do, and health reports the polling part as "offline" without turning red.
- **Development fault hook.** As `app.md` defines it: a request that ends one named loop (`polling`, `scheduler` or `web`), available only when `ENV=dev` and absent otherwise, so the supervisor's exit can be tested from outside the process (release check: killing the scheduler loop makes the process exit).
- **Heartbeat accessor.** One accessor, defined in `app.md`, that returns the last polling and scheduler heartbeats; health reads it.
- **Health (`health.py`).** `GET /healthz` on the container's FastAPI app returns 200 with `{"status":"ok", ...}` only if the last successful `getUpdates` is under 2 minutes old (reported as "offline" in offline mode, which does not fail the check), the last scheduler tick is under 2 minutes old, and `SELECT 1` succeeds. Otherwise 503 with the failing checks named. Heartbeats are read from the clock, so tests can age them. No secret or configuration value appears in the response.
- **`__main__.py`.** `python -m plantnurse` runs the supervisor with the production session and `AsyncAnthropic`. `python -m plantnurse --dev-only` (what `make run` calls) refuses unless `ENV=dev`.

## Acceptance criteria

- `uv sync` then `make check` passes on a clean clone. `make check-scope PKG=foundation` passes. `make check-web` succeeds with "no webapp yet" when `webapp/` is absent.
- The scoped-mypy proof is shown: a type error planted in another package does not fail `check-scope` for this one, and `make check` does fail on it (state the manual check and its output).
- `make check-scope` without `PKG`, or with a name that has neither a source nor a tests folder, exits non-zero with a usage message.
- Every runtime and dev dependency listed in Build 1 is pinned in `pyproject.toml` and `uv.lock`; the report lists the versions.
- `git check-ignore` reports `.env`, `data/` and `claude.zip` as ignored.
- Settings: a missing `TELEGRAM_BOT_TOKEN` fails with a message naming it; `ADMIN_USER_ID=abc` fails; with `ENV` unset the loaded value is `production`; `.env.example` loads successfully and contains `ENV=production`; `repr(settings)` contains no secret value; every default you implement from the table above is asserted.
- `python -m plantnurse --dev-only` exits 2 with "make run is for ENV=dev only" when `ENV=production`.
- A scan test fails if any module in `src/` other than `clock.py` calls `datetime.now`, `datetime.utcnow` or `time.time`.
- Logging: records emitted on the `uvicorn.error`, `aiogram.event` and `sqlalchemy.engine` loggers come out as one JSON line each through the root handler. Each of these is redacted in the output: `123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw` (bot token shape), `sk-ant-api03-abcDEF123_xyz`, the configured dummy Meta key value, `hash=` followed by 64 hex characters, and `Authorization: tma query_id=AAH&user=%7B%7D&hash=…`. `update_fields` on an update carrying the text "my fern looks sad" returns the update ID, type, user and chat IDs and not the text. With `LOG_LEVEL=DEBUG`, executing a query with parameter value "secret-note-text" writes nothing containing that value.
- Outbox: an event emitted in a transaction that rolls back is never delivered. An event committed just before a simulated process exit (dispatcher never ran) is delivered after a new dispatcher starts on the same file. With two subscribers where one raises on the first two attempts, the healthy subscriber receives the event exactly once and the failing one succeeds on the third attempt. A handler that always fails is marked failed after 5 attempts and later events still reach other subscribers. A sample idempotent subscriber given the same event twice ends in the same state.
- Package state: set then get round-trips; a value written in a rolled-back transaction is absent; the `engine` handle cannot read a key written by the `bot` handle; a 65 KB value is refused; stored JSON has sorted keys.
- Backup: `backup_database` produces a file with mode 600 that passes `integrity_check`, taken while another connection is inserting rows in a loop; the copy holds a consistent prefix of those rows.
- Pre-migration backup: a database at `0001_core` upgraded to a newer test revision gets exactly one `pre-migrate-…` file first; a fresh database and one already at head get none; a backup failure (destination not writable) leaves the database at its old revision and raises.
- Registration: `build_app(..., packages=["tests.foundation.pkg_a", "tests.foundation.pkg_b"])` calls both `register` functions in list order; a listed module without `register` fails startup naming it; `container.get` of an unregistered protocol raises naming it.
- Supervisor: a second process trying to take the lock while the first holds it exits 2 with the log line (test with a subprocess). With fake loops, ending the scheduler loop makes the supervisor stop polling and web and return 1; ending the web loop does the same. A SIGTERM (or the handler called directly) shuts down in the order polling, scheduler, web, database, recorded by the fake loops, and returns 0. A 409 from the recording or a stub transport on `getUpdates` makes the supervisor return 1 with the conflict log line.
- Offline: with `TELEGRAM_OFFLINE=1` polling is never started, scheduler and web are, and `/healthz` is 200 with the polling part reported as "offline".
- Fault hook: with `ENV=dev`, a subprocess running the supervisor in offline mode exits 1 after the hook ends its scheduler loop; with `ENV=production` the hook does not exist (the request is refused or the route is absent).
- Job registry: `container.jobs.add` stores a job that `container.jobs` then lists with its schedule and `after` list; a duplicate name is refused; nothing is executed by adding. A registered test runner is called on every tick, and a runner that raises does not end the loop.
- Nightly backup: two ticks on the same local date write one file; a file dated 15 days ago is deleted and one dated 13 days ago is kept.
- Health: fresh heartbeats and a working database give 200; a scheduler heartbeat aged 121 seconds by the manual clock gives 503 naming the scheduler; a polling heartbeat aged 121 seconds gives 503 naming polling; a closed database gives 503 naming the database.
- Every `.py` file you created, and every test, passes ruff and mypy strict.

## Out of scope

The domain schema beyond `outbox` and `package_state`, connection pragmas, enums and DTOs (T02). Fakes, conformance suites, factories, `tests/conftest.py` and socket blocking (T03, T04). Any service, scheduler job, Telegram handler, web route other than `/healthz`, or Claude API call. Photo and art archiving, the off-site step and restore (T41's `scripts/backup.py` and `scripts/restore.py`). Docker files.

# Application: composition, scheduler, supervisor, health, backup

Code (T01, Chief-only afterwards): `plantnurse.container`, `plantnurse.app`, `plantnurse.supervisor`, `plantnurse.health`, `plantnurse.state`, `plantnurse.events`, `plantnurse.logging`, `plantnurse.clock`, `plantnurse.db.backup`, `plantnurse.db.migrate`, `plantnurse.__main__`. T01 runs before the domain modules exist, so these modules import nothing from `plantnurse.domain` at import time; `JobOutcome` (§3) is defined here and re-exported by `plantnurse.domain.enums`.

## 1. The container

```python
class Container:
    settings: Settings                 # config.md
    clock: Clock                       # §12
    db: Database                       # db.transaction() / db.session()
    events: EventBus                   # emit(session, event), subscribe(type, name, handler), drain()
    jobs: JobRegistry
    heartbeats: Heartbeats
    bot: aiogram.Bot                   # built on the telegram_transport session, or the offline session (§4 rule 5)
    dispatcher: aiogram.Dispatcher
    web: fastapi.FastAPI
    ai_client: Any | None              # AsyncAnthropic, the fake, or None (AI unavailable); only plantnurse.ai may touch it

    def provide(self, protocol: type[T], impl: T, *, replace: bool = False) -> None: ...
    def get(self, protocol: type[T]) -> T: ...          # LookupError naming the protocol when absent
    def has(self, protocol: type[object]) -> bool: ...
    def state_for(self, package: str) -> StateHandle: ...
    def on_startup(self, hook: Callable[[], Awaitable[None]]) -> None: ...
    def on_shutdown(self, hook: Callable[[], Awaitable[None]]) -> None: ...
    def set_fsm_storage(self, storage: BaseStorage) -> None: ...      # aiogram storage; during register only

class Database:
    def transaction(self) -> AbstractAsyncContextManager[AsyncSession]: ...   # begins; commits on exit, rolls back on exception; then wakes the dispatcher if events were emitted
    def session(self) -> AbstractAsyncContextManager[AsyncSession]: ...       # read-only use
```

1. `provide` twice for one key without `replace=True` raises `ValueError` naming it. Keys are classes: the protocols in `plantnurse.domain.*`, or a package's own classes that only its sub-packages look up (the bot's `TelegramOut` and `AlbumCollector`).
2. **Late lookup.** Packages call `container.get(...)` when they need a protocol at run time, never at registration (packages register in list order and the provider may come later).
3. **FSM storage.** `set_fsm_storage(storage)` installs the aiogram FSM storage (the bot's `SqliteStorage`, `bot-framework.md`). It may be called only while packages register; at any other time it raises `RuntimeError`. The foundation applies it to `container.dispatcher` before polling starts. Without a call the dispatcher keeps aiogram's `MemoryStorage`.
4. **Startup hooks** registered with `on_startup` run once in `App.prepare`, after every `register` and before any loop starts, in registration order.
5. **Package state** (`plantnurse.state`): a handle per package, created once by `state_for("<package>")`:

```python
type JsonValue = None | bool | int | float | str | list[JsonValue] | dict[str, JsonValue]   # in plantnurse.state

class StateHandle:
    package: str
    async def get(self, session: AsyncSession, key: str) -> JsonValue | None: ...
    async def set(self, session: AsyncSession, key: str, value: JsonValue) -> None: ...
    async def delete(self, session: AsyncSession, key: str) -> None: ...
    async def increment(self, session: AsyncSession, key: str, by: int = 1) -> int: ...      # atomic; missing counts as 0
    async def set_if_absent(self, session: AsyncSession, key: str, value: JsonValue) -> bool: ...
    async def list(self, prefix: str = "") -> Mapping[str, JsonValue]: ...                  # own read session
```

Values are stored in the canonical JSON form of `domain.md` §9, which `plantnurse.state` writes itself for plain JSON values; at most 64 KB (`ValueError` beyond). A handle reads and writes only its own package's namespace. Key names used across packages are listed in `domain.md` §8.

## 2. Registration

1. Every package `plantnurse.<pkg>` exposes `register(container: Container) -> None`, which adds its protocol implementations (`provide`), event subscribers, jobs, aiogram routers (bot only, onto `container.dispatcher`), FastAPI routers (web only, onto `container.web`) and startup/shutdown hooks. Nobody edits `app.py` to add a feature.
2. `app.py` holds one explicit ordered list, `PACKAGES`. The Chief adds a package when it is merged. The full order is: `plantnurse.services`, `plantnurse.engine`, `plantnurse.care`, `plantnurse.weather`, `plantnurse.render`, `plantnurse.art`, `plantnurse.ai`, `plantnurse.bot`, `plantnurse.web`. (`plantnurse.light` is a library used by `weather.pipeline` and registers nothing.) In the foundation the list is empty. The package list (`PACKAGES`, or `build_app(packages=...)`) is the only package switch: plant chat (a bot sub-package) and `plantnurse.light` (a library of `weather`) have no switch of their own.
3. `build_app` imports each listed module and calls its `register`. A listed module that cannot be imported, or has no `register`, fails startup with an error naming it.
4. **Sub-module discovery.** Where several tasks build one package, the first task's `register` imports named optional sub-packages if they exist (`importlib.util.find_spec`) and calls their `register(container)`; later tasks own those sub-packages and never edit the first task's files. Named sub-packages:
   - `services.care_tasks` (T14), discovered by `services.register` (T10);
   - `engine.care_windows` (T35) and `engine.nudge_planning` (T37), discovered by `engine.register` (T30);
   - `weather.pipeline` (T27), discovered by `weather.register` (T20); it provides `Light`;
   - `light.integration` (T15), discovered by `light.register` (T11); both register nothing, and `plantnurse.light` is not in `PACKAGES`;
   - `ai.wiring.*` (every module, in sorted name order), discovered by `ai.register` (T12);
   - `web.api.*` (every module with a module-level `router`, in sorted name order), imported by `plantnurse.web.api` (T23; `web-api.md` §1.1).

   The bot uses its own mechanism: `bot.register` imports the sub-packages named in `SUBPACKAGES` and calls their `register_bot` (`bot-framework.md`).
5. Package → protocols it provides:

| Package | Provides |
|---|---|
| services | Users, Household, Inventory, Care, Health, Notes, Tasks, Photos, MessageMap |
| engine | Engine, CareGuard, DecisionStore, JobRunner, NudgeStore, UrgentAlerts, AdminNotices |
| care | CareAdvisor |
| weather | Weather (T20); Light (from `weather.pipeline`, T27) |
| render | Render |
| art | ArtLibrary |
| ai | PlantIntelligence, SpeciesKnowledge, DecisionAdvisor, PhotoComparison, Chat, Router, LedgerQueries |
| bot | NudgeSink, BotDrain, BotRegistry |
| light, web | nothing |

## 3. Jobs

```python
@dataclass(frozen=True)
class SettingRef:
    name: Literal["evaluation_time", "care_round_time", "evening_reminder_time"]

@dataclass(frozen=True)
class Daily:    at: time | SettingRef
@dataclass(frozen=True)
class Weekly:   weekday: int; at: time | SettingRef      # ISO weekday 1-7
@dataclass(frozen=True)
class Monthly:  day: int; at: time | SettingRef          # 1-31; the last day in shorter months
@dataclass(frozen=True)
class Interval: seconds: int
@dataclass(frozen=True)
class EveryTick: pass

Schedule = Daily | Weekly | Monthly | Interval | EveryTick

class JobOutcome(StrEnum):                                 # domain.md §2; re-exported by plantnurse.domain.enums
    running = "running"
    ok = "ok"
    failed = "failed"
    interrupted = "interrupted"
JobFn = Callable[[datetime], Awaitable[None]]             # called with the tick's now (UTC)
WakeFn = Callable[[datetime], Awaitable[datetime | None]]

@dataclass(frozen=True)
class Job:
    name: str
    schedule: Schedule
    after: tuple[str, ...]
    fn: JobFn
    wake: WakeFn | None

class JobRegistry:
    def add(self, name: str, schedule: Schedule, after: Sequence[str], fn: JobFn, *, wake: WakeFn | None = None) -> None: ...
    def list(self) -> tuple[Job, ...]: ...                 # registration order
    def get(self, name: str) -> Job: ...
```

`plantnurse.container` also defines the `JobRunner` protocol (`engine.md`), which the tick loop looks up, and `JobOutcome`, which it returns.

The registry stores and lists; it never runs anything. A duplicate name raises `ValueError` naming it. Job names are `<package>.<purpose>`. The runner's semantics are in `engine.md` (`JobRunner`). Times in schedules are household-local.

**Every job.** The packages register these jobs (names, schedules and "after" lists are normative; times marked as starting values in their owning contracts stay starting values):

| Job | Schedule | After | Registered by |
|---|---|---|---|
| `foundation.backup` | `Daily(time(3, 30))` | — | foundation (T01), §9 |
| `render.prune` | `Daily(time(3, 45))` | — | render (T32), `render.md` |
| `ai.cache_watch` | `Daily(time(4, 0))` | — | ai (T51), `ai-routes.md` |
| `services.photo_cleanup` | `Daily(time(4, 30))` | — | services (T10), `services.md`: deletes intake attachments still unlinked after `DEFAULTS.unlinked_photo_ttl` |
| `weather.sync` | `Interval(10800)` | — | weather (T20), `light-weather.md` |
| `weather.archive` | `EveryTick` | — | weather (T20) |
| `light.yesterday` | `Daily(time(5, 30))` | `weather.sync` | weather.pipeline (T27) |
| `light.heatmaps` | `EveryTick` | — | weather.pipeline (T27) |
| `engine.first_chores` | `Daily(time(5, 45))` | — | engine.care_windows (T35), `engine.md` |
| `care.risks` | `Daily(SettingRef("evaluation_time"))` | `light.yesterday` | care (T34), `care-advisor.md` |
| `care.daily` | `Daily(SettingRef("evaluation_time"))` | `care.risks` | care (T34) |
| `care.ai_requests` | `EveryTick` | — | care (T34) |
| `care.monthly_report` | `Monthly(1, time(6, 30))` | — | care (T34) |
| `engine.evaluate` | `Daily(SettingRef("evaluation_time"))` | `light.yesterday`, `care.risks` | engine (T30) |
| `engine.reevaluate` | `EveryTick` (wake: the next queued re-evaluation) | — | engine (T30) |
| `engine.plan` | `Daily(SettingRef("evaluation_time"))` | `engine.evaluate` | engine.nudge_planning (T37); also runs on `evaluation_completed` |
| `engine.release` | `EveryTick` (wake: the next planned release) | — | engine.nudge_planning (T37) |
| `engine.expire_claims` | `EveryTick` (wake: the next claim expiry) | — | engine.nudge_planning (T37) |
| `engine.escalate` | `Daily(SettingRef("care_round_time"))` | `engine.plan` | engine.nudge_planning (T37) |
| `engine.quiet_week` | `Daily(SettingRef("care_round_time"))` | `engine.plan` | engine.nudge_planning (T37) |
| `engine.evening_reminder` | `Daily(SettingRef("evening_reminder_time"))` | — | engine.nudge_planning (T37) |
| `ai.weekly_review` | `Weekly(1, time(5, 0))` | — | ai (T36) |
| `ai.weekly_review_collect` | `Interval(600)` | — | ai (T36) |
| `ai.close_idle_sessions` | `Interval(600)` | — | ai (T31) |
| `ai.spend_check` | `Interval(3600)` | — | ai (T51) |
| `ai.retry_profiles` | `Interval(3600)` | — | ai (QA round 8), `ai-routes.md` |

Morning order: `weather.sync` → `light.yesterday` → `care.risks` → `engine.evaluate` → `engine.plan`. The bot, web and art packages register no jobs.

## 4. The application object

```python
def build_app(settings: Settings, clock: Clock, telegram_transport: BaseSession | None, ai_client: Any | None, *,
              packages: Sequence[str] | None = None,
              overrides: Mapping[type[object], object] | None = None) -> App: ...

class App:
    container: Container
    asgi: fastapi.FastAPI                          # container.web
    async def prepare(self) -> None: ...           # migrate (with pre-migration backup), run startup hooks in registration order, replay the outbox
    async def start(self, *, polling: bool = True, scheduler: bool = True, web: bool = True) -> None: ...
    async def wait(self) -> int: ...               # returns when any started loop ends: the supervisor's exit code (1)
    async def stop(self) -> None: ...              # the one shutdown path: polling, scheduler, web, then database
    async def tick(self, now: datetime | None = None) -> None: ...   # one scheduler tick, for tests
    async def drain_events(self) -> None: ...      # dispatch until nothing is pending (respecting backoff only when now passes it)
```

1. `build_app` builds the container (settings, clock, database, event bus, job registry, heartbeats, `Bot` with `telegram_transport` as its session, `Dispatcher`, FastAPI app with `/healthz` and, in `ENV=dev`, the fault hook), registers the foundation's own job (nightly backup), then calls each package's `register` in order (`packages` replaces the list when given), then applies `overrides` with `provide(..., replace=True)`. It starts nothing.
2. `overrides` lets a test swap any protocol for a fake after real packages registered, and supply protocols for packages not in the list.
3. `start` with `polling=False` (or `TELEGRAM_OFFLINE=1`) never starts polling; `web=False` binds no socket (tests drive `asgi` through an httpx ASGI transport); `scheduler=False` runs no loop (tests call `tick`).
4. The lock file is the supervisor's, not `build_app`'s, so a test may build, stop and rebuild an app on the same `DATA_DIR` in one process.
5. **No transport, no AI client.** `telegram_transport=None` gives the bot an offline session: every Telegram request raises `RuntimeError`. `ai_client=None` means AI is unavailable: the ai package reports `AIUnavailable` for every call. Scripts (T41's restore and doctor) build the app this way, never call `prepare()` or `start()`, and call `container.get(Photos).verify_store()` and `container.get(ArtLibrary).verify_store()` when `container.has(...)` says those protocols are registered.

## 5. Loops

1. **Scheduler tick** (every `DEFAULTS.tick_seconds` = 30 s): record the scheduler heartbeat; run the outbox dispatcher as a background task (a new `drain(now)` only when the previous one has finished; the tick waits for it at most `DRAIN_FOREGROUND_BUDGET_S` = 20 s, a module constant in `plantnurse.app` that tests may set to None to wait without limit; a drain still running after that continues in the background and is cancelled and awaited by `close`; QA 2026-12-06), so a slow subscriber never delays jobs or the heartbeat; call `container.get(JobRunner).run_due(now)` if a `JobRunner` is provided, else the built-in minimal runner, which runs only the foundation's `foundation.backup` job once per local date. Its local date is in `await container.get(Household).time_zone()` when `plantnurse.domain.services` can be imported and `container.has(Household)`, else in `Settings.default_time_zone`; it keeps the date of its last run in `package_state` (package `foundation`, key `backup_last_date`, `domain.md` §8). A runner or job that raises is logged and does not end the loop.
2. **Polling** (foundation-owned): `dispatcher.start_polling(bot, handle_signals=False, allowed_updates=dispatcher.resolve_used_update_types())`, called in `start`, so the allowed update types reflect every package's routers. Updates are handled as tasks (aiogram's default). A request middleware on the bot session records the polling heartbeat after each successful `getUpdates`. HTTP 409 on `getUpdates` is fatal: the loop ends with the log line "polling conflict: another process is using this bot token" (aiogram's retry of the conflict is disabled). The bot package only adds routers and middlewares to `container.dispatcher`; it never starts or stops polling.
3. **Web**: uvicorn serving `container.web` on `WEB_HOST:WEB_PORT` with uvicorn's signal handlers off, `proxy_headers=False`, access log without query strings.

## 6. Heartbeats and health

```python
class HeartbeatSnapshot(BaseModel):
    started_at: datetime
    polling_at: datetime | None
    scheduler_at: datetime | None
    offline: bool

class Heartbeats:
    def record_polling(self, at: datetime) -> None: ...
    def record_scheduler(self, at: datetime) -> None: ...
    def snapshot(self) -> HeartbeatSnapshot: ...
```

`GET /healthz` (foundation, `plantnurse.health`; the web package never registers it) returns:

```json
{"status": "ok", "checks": {"polling": {"state": "ok", "age_s": 12.0},
                            "scheduler": {"state": "ok", "age_s": 3.0},
                            "database": {"state": "ok"}}}
```

- polling: `ok` when the last successful `getUpdates` is under 120 s old (`DEFAULTS.heartbeat_max_age`); `offline` in offline mode; `starting` when there is no heartbeat yet and the process started under 120 s ago; otherwise `stale`. scheduler: `ok` under 120 s, `starting` as above, otherwise `stale`. database: `ok` when `SELECT 1` succeeds, else `error`. `age_s` is null when there is no heartbeat.
- `status` is `ok` and the code 200 only when polling is ok, offline or starting, the scheduler is ok or starting, and the database is ok; otherwise `"fail"` and 503. Ages come from the injected clock. Nothing else is in the body: no version, no configuration, no secret. Headers: `Cache-Control: no-store`. Middlewares a package installs on `container.web` (the web package's header middleware) apply to `/healthz` and the fault hook too.

## 7. Supervisor (`python -m plantnurse`)

In order: take an exclusive non-blocking `fcntl.flock` on `DATA_DIR/plantnurse.lock` (held: log "another PlantNurse instance holds <path>" and exit 2); configure logging; `build_app` with the production aiohttp session and `AsyncAnthropic`; `app.prepare()`; `app.start()`; wait. If any loop ends, for any reason, stop the others and exit 1. SIGTERM and SIGINT call the one shutdown path (polling, scheduler, web, database) and exit 0. `python -m plantnurse --dev-only` (`make run`) exits 2 with "make run is for ENV=dev only" unless `ENV=dev`.

## 8. Development fault hook

`POST /__dev/fault/{loop}` with `loop` one of `polling`, `scheduler`, `web`: ends that loop, so the supervisor exits 1. Registered on `container.web` only when `ENV=dev`; absent (404) otherwise. Accepted only from a loopback peer (`127.0.0.1`, `::1`) with none of `X-Forwarded-For`, `X-Real-IP`, `Forwarded`, `CF-Connecting-IP`; otherwise 403. No Telegram authentication. Works in offline mode. Response 202 `{"ending": "<loop>"}`.

## 9. Backup, restore and migration status (`plantnurse.db.backup`, `plantnurse.db.migrate`)

```python
def backup_database(db_path: Path, dest_path: Path) -> None: ...
def create_backup(settings: Settings, clock: Clock, reason: Literal["nightly", "pre-migrate", "manual"], *, note: str = "") -> BackupResult: ...
def restore_backup(backup_dir: Path, target_data_dir: Path) -> RestoreResult: ...
def prune_backups(settings: Settings, clock: Clock) -> tuple[Path, ...]: ...

class BackupResult(BaseModel):
    path: Path
    database_bytes: int
    files_linked: int
    files_copied: int
    integrity_ok: bool

class RestoreResult(BaseModel):
    target: Path
    database_ok: bool                   # PRAGMA integrity_check
    files_restored: int
    files_mismatched: tuple[str, ...]   # files under photos/ and art/ whose content does not match the hash in their name

# plantnurse.db.migrate
def migration_status(settings: Settings) -> MigrationStatus: ...

class MigrationStatus(BaseModel):
    current: str | None                 # the database's Alembic revision; None when the file is absent or has none
    head: str                           # the newest revision the code ships
    at_head: bool                       # current == head
```

1. `backup_database`: Python's `sqlite3` online backup API (no command-line tool), safe while other connections write in WAL mode; the copy has mode 600 and passes `PRAGMA integrity_check`.
2. `create_backup` makes `DATA_DIR/backups/<UTC yyyymmddTHHMMSSZ>-<reason>/` (mode 700, and every directory inside it mode 700) holding `plantnurse.sqlite3` from `backup_database`, then hard links of every file under `DATA_DIR/photos/` (except `DATA_DIR/photos/derived/`, regenerated on read) and `DATA_DIR/art/` with the same relative paths (copied when a hard link is impossible; a file that disappears between listing and linking is skipped and not counted), files mode 600, and `manifest.json` (reason, note, created_at, database SHA-256, file count). Nothing else under `DATA_DIR` is copied: `render/` is derived and redrawn on read. The database is copied first: photo and art files are content-addressed and written before their rows commit, so every row in the snapshot has its file. After a successful backup, `prune_backups` deletes backup directories older than 14 days (`DEFAULTS.backup_retention_days`).
3. The **nightly job** `foundation.backup` (`Daily(time(3, 30))`, household-local) calls `create_backup(reason="nightly")`. The **pre-migration backup**: `db.migrate.upgrade_to_head(settings, clock)` calls `create_backup(reason="pre-migrate", note="<from>-to-<to>")` first when the database file exists, holds data and is not at head; a fresh, empty or current database is not backed up; if the backup fails, no migration runs and the error is raised.
4. `restore_backup` copies a backup directory into an empty `target_data_dir` (refuses a non-empty one with `FileExistsError`; every directory it creates is mode 700, files mode 600), checks database integrity and every file's hash against its name, and returns the result. Reference checks (every row's file exists) belong to the owners: after restoring, the restore script builds the app as §4 rule 5 says and asks `Photos.verify_store()` and `ArtLibrary.verify_store()` when those protocols are registered.
5. `scripts/backup.py` and `scripts/restore.py` (T41) are thin command-line wrappers around these functions.
6. `migration_status` is read-only: it never creates the database file, the data directory or a revision table, and never migrates. A missing database gives `current = None`, `at_head = False`.
7. **Migrations are transactional.** The Alembic connection runs each revision in its own explicit transaction (`transactional_ddl=True`, `transaction_per_migration=True`, pysqlite's implicit transaction handling off), so a revision that fails leaves the schema and the revision table as they were before it (QA 2026-12-06).

## 10. Logging (`plantnurse.logging`)

`configure_logging(settings)` sets one JSON-lines handler on the root logger; `uvicorn`, `uvicorn.error`, `uvicorn.access`, `aiogram` and `sqlalchemy` loggers propagate to it with no handlers of their own; `sqlalchemy.engine`, `aiosqlite`, `httpx`, `httpx2`, `httpcore`, `anthropic` and `aiohttp` are fixed at WARNING whatever `LOG_LEVEL` says, because their INFO and DEBUG records carry request URLs (coordinates, a typed city) and bodies (chat text, photos) (QA 2026-12-06); engines use `hide_parameters=True`. Redaction (tokens, keys, secret values, `initData` hashes, `Authorization: tma …`) runs on every formatted record. `update_fields(update) -> dict` returns only identifiers and the update type, for the bot's logs. Logs never carry message text, captions, chat answers or `initData`.

## 11. Data directory

`DATA_DIR` (default `/data`): `plantnurse.sqlite3`, `plantnurse.lock`, `photos/` (originals; derived copies under `photos/derived/`, `domain.md` §7 `photo_blobs`), `render/`, `art/`, `backups/`, `webapp/` (Mini App assets and release manifests, written by the web package). The photo and art stores write their files with mode 600: a backup hard-links them, and a hard link shares the live file's mode. Settings expose each as a derived path (`config.md`).

**Container image.** `WORKDIR /srv/plantnurse` holds `src/`, `scripts/`, `alembic.ini` and `webapp/dist/`, so the default `WEBAPP_DIST_DIR` resolves there. `DATA_DIR=/data`. The process runs as UID 10001.

## 12. Clock (`plantnurse.clock`)

```python
class Clock(Protocol):
    def now(self) -> datetime: ...                                # aware UTC
    async def sleep(self, seconds: float) -> None: ...
    async def sleep_until(self, instant: datetime) -> None: ...   # instant is aware

class SystemClock:                                                # implements Clock in real time
    def now(self) -> datetime: ...
    async def sleep(self, seconds: float) -> None: ...
    async def sleep_until(self, instant: datetime) -> None: ...

class ManualClock:                                                # implements Clock for tests
    def __init__(self, start: datetime) -> None: ...              # start is aware
    def now(self) -> datetime: ...
    async def sleep(self, seconds: float) -> None: ...
    async def sleep_until(self, instant: datetime) -> None: ...
    def set(self, instant: datetime) -> None: ...
    def advance(self, delta: timedelta) -> None: ...
```

1. Every package takes the time from the injected clock (`container.clock`); nobody calls `datetime.now()`. Code that waits for time to pass (render coalescing, the album wait, retry-after, repeated working states) waits with `sleep` or `sleep_until`, so tests can drive it.
2. `SystemClock` returns the system time in UTC and sleeps in real time. `sleep_until` with an instant not in the future returns at once.
3. `ManualClock` starts at `start` and moves only when `set` or `advance` is called. `sleep(seconds)` waits until `now() + seconds`. Each move resolves every sleeper whose instant is at or before the new time, in instant order; sleepers with the same instant resolve in the order they started sleeping. A sleeper whose instant is not in the future resolves at once.
4. `ManualClock` lives in `plantnurse.clock` (T01), so the foundation's own tests use it; `tests/fakes` re-exports it. It is the clock double for every fake and conformance suite. `Clock` has no `## Protocol:` section and no `FakeClock`.

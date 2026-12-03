# T41 — Deployment package

Track: web-ops · Agent: dev-ops · Order: alongside · Needs merged: foundation; its container checks need T23 · Builds against fakes of: —

## Goal

Everything the owner needs to run PlantNurse as one Docker container on an existing VPS behind the host's Nginx and Cloudflare, by following a runbook: an image, a compose file, an Nginx site file, backups that are proven to restore, a doctor that finds misconfiguration, and outside proof that the process supervisor and the single-instance lock work.

## You own

- `Dockerfile`, `.dockerignore`, `compose.yaml`
- `deploy/**`
- `scripts/backup.py`, `scripts/restore.py`, `scripts/doctor.py`
- `docs/RUNBOOK.md`
- `tests/deploy/**` (including `tests/deploy/conftest.py`)

Other files under `scripts/` belong to other tasks (`seed_demo.py` to the integration track, `ai_report.py` and the evaluation scripts to the ai track, `set_bot_profile.py` to the bot track). You do not edit `app.py`, `config.py`, `.env.example`, the Makefile, `pyproject.toml` or anything under `src/`. You never touch the VPS and never use real credentials.

## Read first

- `CLAUDE.md`.
- `docs/contracts/app.md`: the supervisor, the lock file, offline mode, the heartbeat accessor, the backup function and nightly backup job, the pre-migration backup, and the development-only fault hook.
- `docs/contracts/config.md`: every environment variable and its default.
- `docs/contracts/web-api.md`: `/healthz` and the headers the application sets.
- `src/plantnurse/app.py` and `src/plantnurse/config.py`, read only.

## Facts you build on (already built in the foundation; you verify them, you do not build them)

- One Python process runs Telegram long polling, the scheduler and the web server. At start it takes an exclusive lock on `/data/plantnurse.lock`; a second process cannot take it and exits non-zero with a clear log line. A polling conflict from Telegram (HTTP 409) is fatal.
- If any of the three loops ends, the process stops the others and exits non-zero. One signal handler shuts down in order: polling, scheduler, web, database.
- `/healthz` is green only when the last successful `getUpdates` and the last scheduler tick are each under two minutes old and the database answers. In offline mode (`TELEGRAM_OFFLINE=1`) polling is not started; its part of the check reports `offline` and does not turn it red.
- A development-only fault hook (`ENV=dev` only, defined in `app.md`) ends one named loop on request, so the supervisor can be tested from outside.
- **Docker does not restart a container because it is unhealthy.** `restart: unless-stopped` acts only when the process exits. The healthcheck is for visibility; the supervisor's exit is what triggers a restart. The runbook says this plainly.
- The backup function and the nightly backup job are built in the foundation and defined in `app.md`. Before migrating a schema, the application takes a backup with that same function. Migrations are additive for one release.
- The application sets the security headers (Content-Security-Policy with `frame-ancestors https://web.telegram.org`, `nosniff`, `no-store` on `/api/` and `index.html`, `immutable` on hashed assets) and never sends `X-Frame-Options`.
- `.env.example` defaults to `ENV=production`.

## Build

1. **Dockerfile.** Multi-stage. A Node stage runs `npm ci` and the build in `webapp/`. A `uv` stage installs Python dependencies from `uv.lock` without development groups. The runtime stage is `python:3.13-slim` with the virtual environment, the source, the built frontend, time-zone data and the bundled fonts; it runs as a non-root user with a fixed UID (10001) and has no Node, compilers or secrets. `WORKDIR` and `/data` as `app.md` states. The slim image has no `curl`, so the healthcheck uses Python.

2. **`.dockerignore`.** Excludes `.env`, `.env.*` except `.env.example`, `data/`, `.git/`, `node_modules/`, `webapp/dist/`, caches and test output.

3. **`compose.yaml`.** One service; `restart: unless-stopped`; `init: true`; `env_file: .env`; ports `127.0.0.1:${APP_PORT:-8087}:8080`; volume `./data:/data`; healthcheck `python -c` fetching `http://127.0.0.1:8080/healthz` (interval 30 s, timeout 5 s, retries 3, start period 60 s); `stop_grace_period: 30s`; logging `json-file` with `max-size: 10m`, `max-file: "3"`; image tagged `plantnurse:${PLANTNURSE_TAG:-latest}` (`config.md`) so the previous image can be kept for rollback.

4. **Nginx site file** `deploy/nginx/plantnurse.built2spark.com.conf`, ready for `sites-available`:
   - `server_name plantnurse.built2spark.com`; a TLS listener whose certificate lines are clearly marked placeholders ("copy from an existing site on this server"); a comment to match the server's existing HTTP-to-HTTPS redirect convention.
   - `proxy_pass http://127.0.0.1:8087` (with a comment: must equal `APP_PORT`) with the usual forwarding headers; the `Authorization` header passes through unchanged; `client_max_body_size 20m`.
   - **Headers are this file's own.** It includes no shared header snippet. It adds no `X-Frame-Options` and adds `proxy_hide_header X-Frame-Options;` as a guard. Because Nginx drops inherited `add_header` directives at any level that declares its own, the file declares `add_header X-Content-Type-Options nosniff always;` at server level so headers from `http`-level includes do not leak in. A comment at the top warns: do not copy another site's header includes; an inherited `X-Frame-Options` stops the Mini App loading in Telegram Web.
   - No caching or rewriting of `/api/`, `/app/` or `/healthz` by Nginx: the application's `Cache-Control` passes through.
   - Access log format logs the path without the query string.

5. **Backups.** `scripts/backup.py` is a thin command-line wrapper around the foundation's backup function named in `app.md`, the same function the nightly job and the pre-migration backup use. It parses arguments, calls the function, prints the result and sets the exit code; it contains no backup logic. Your tests verify that the function, called through the script, produces the following; if it does not, report the gap under "Requests" rather than reimplementing it:
   - Written from Python with SQLite's online backup API (no `sqlite3` binary exists in the image), into `/data/backups/<UTC timestamp>/`.
   - Order that makes a backup consistent while photos are being added: database snapshot first, then the photo and art blobs the snapshot references. Blobs are immutable and named by hash, so each is **hard-linked** from the live store (or from the previous backup) instead of copied. Derived images (thumbnails, render cache) are left out; the application regenerates missing derived images on read.
   - Files mode 600, directories 700. **Retention 14 days**: older backup directories are removed after a successful new one.
   - Exit 0 on success, non-zero with a one-line reason on failure.
   - The nightly run is the application's own job (`app.md`); no host cron is needed. The runbook shows how to run one by hand with `docker compose exec -T plantnurse python scripts/backup.py`.

6. **Restore.** `scripts/restore.py <backup-dir> <target-data-dir>` refuses a non-empty target, copies the database and blobs (real copies, not links), runs `PRAGMA integrity_check`, and verifies that every blob the database references exists and matches its hash. It prints what it restored and exits non-zero on any failure. The runbook restore procedure stops the container first.

7. **Doctor.** `scripts/doctor.py`, run inside the container. One line per check, `PASS`, `FAIL` or `SKIP` with a reason; exit non-zero if any check fails; never prints a secret value (tokens and keys appear only as "set" or "missing"). Checks:
   - Configuration: every required variable from `config.md` present and well-formed.
   - Database: opens, `integrity_check` passes, migrations at head.
   - Telegram `getMe` succeeds.
   - **Webhook and polling:** `getWebhookInfo` shows no webhook URL. The doctor reads the polling heartbeat from the local `/healthz` and fails if it is stale. It **never calls `getUpdates` while the app is running**: a second caller would end the live bot's long poll with a 409, which the application treats as fatal. If `/healthz` does not answer, it reports the app as not running (`FAIL` with that reason) and still does not call `getUpdates`.
   - **Admin ID:** `ADMIN_USER_ID` is numeric, and `getChat` for it succeeds (the admin has started the bot).
   - Anthropic: a model lookup for `claude-sonnet-5-5` and `claude-opus-5-5` that spends nothing.
   - Open-Meteo reachable.
   - Meta key, if set: a check that spends nothing according to Meta's current documentation; if no such call exists, `SKIP` with that reason.
   - Public Mini App URL answers over HTTPS; its response has a CSP containing `frame-ancestors` and no `X-Frame-Options`.
   - **`ENV` is not `dev` while the public URL answers**: `FAIL` if it is.

8. **Runbook** `docs/RUNBOOK.md`. Numbered steps, exact commands, the expected result after each. No step says "configure appropriately". Sections:
   - **BotFather:** create the bot; set the Mini App URL `https://plantnurse.built2spark.com/app/`; set the menu button to open it; turn **"Allow groups" off** (`/setjoingroups` → Disable).
   - **First deploy:** prepare `./data` owned by UID 10001; write `.env` from `.env.example` (keep `ENV=production`); pick a free local port; build; start; check health.
   - **Nginx:** copy the site file, fill the TLS lines from an existing site, `nginx -t`, reload; the header warning.
   - **Cloudflare:** proxied DNS record for the subdomain; a cache bypass rule for `/api/*`; origin TLS is already strict.
   - **Doctor:** how to run it and what each failure means.
   - **Health and restarts:** Docker does not restart an unhealthy container; the process exits when a loop dies and the restart policy restarts it; how to see the restart count and the last exit reason.
   - **Upgrades:** tag the running image as previous; build the new one; start it (the application backs up before migrating); verify. **Rollback:** stop, start the previous image, restore the pre-migration backup with `restore.py`, start; say that changes since that backup are lost.
   - **Backups:** where they are, retention, how to run one by hand, how to restore. **Off-site copy:** a concrete command that encrypts the latest backup directory (for example `tar` piped to `age` with the owner's public key as a placeholder) and copies it to another host with `rsync`; backups keep deleted data for up to 14 days.
   - Reading logs; rotating the bot token and the API keys.
   - "Never run a second copy with the production token": `make run` refuses outside `ENV=dev`, and the lock and the 409 rule stop a second copy on the server.

## Acceptance criteria

- `tests/deploy/` tests without Docker or network (pytest, temp directories, `httpx` mock transport):
  - Backup while a photo is being added: a test thread writes a photo blob and then commits its row while the backup runs; restored into an empty directory, the database passes `integrity_check`, every referenced blob exists, opens as an image and matches its hash, and the photo is either fully present with its row or absent with no row. Derived images are absent from the backup.
  - Unchanged blobs in two consecutive backups are hard links (same inode); backup files are mode 600 and directories 700; a backup older than 14 days (injected clock) is removed after a new one succeeds.
  - `restore.py` refuses a non-empty target and fails on a blob whose hash does not match.
  - Doctor: exits non-zero when a required variable is missing; output contains none of the dummy secret values; a set webhook fails; a stale polling heartbeat in `/healthz` fails; no test path ever calls `getUpdates` (the mock transport fails the test if it is called); a non-numeric admin ID fails; `ENV=dev` with the public URL answering fails; a public URL sending `X-Frame-Options` fails.
- Docker checks need T23's `webapp/` and `/healthz`, built in the same worktree. Your Lead tells you whether T23 is committed; if it is not, do everything else and state which container checks waited for it. If Docker is not available where you run, say so plainly and list each check below as not verified:
  - The image builds; the final image runs as UID 10001 and contains no `node` or `npm`.
  - The container started with dummy configuration in offline mode reports healthy.
  - **Supervisor from outside:** with `ENV=dev` and offline mode, use the fault hook from `app.md` to end the scheduler loop. The process exits non-zero, Docker restarts the container (its restart count increases), and `/healthz` is green again afterwards. With `ENV=production` the hook does nothing.
  - **Single instance:** a second container on the same `./data` exits non-zero with the lock message while the first keeps running.
  - The Nginx file passes `nginx -t` in an `nginx` container with temporary self-signed certificates substituted for the placeholders.
- A scan of the repository and the image finds no secrets; `.env` is ignored by git and by Docker.
- The runbook contains every section above, including "Allow groups" off, the unhealthy-container note, rollback as previous image plus pre-migration restore, and the off-site step.
- `make check-scope PKG=deploy` passes (ruff, mypy and pytest over `scripts/backup.py`, `scripts/restore.py`, `scripts/doctor.py` and `tests/deploy/`). The foundation's Makefile provides this scope.

## Out of scope

Running anything on the VPS. CI pipelines. Application code, including the supervisor, the lock, `/healthz`, the security headers and the regeneration of derived images (verify them and report gaps under "Requests"; do not change them). The end-to-end check that a restored timeline renders with regenerated images (the Chief's release acceptance).

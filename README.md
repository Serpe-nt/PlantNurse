<p align="center">
  <img src="docs/assets/banner.svg" alt="PlantNurse: a Telegram plant-care bot that knows when your plants need you, and stays quiet when they don't." width="100%">
</p>

<p align="center">
  <img alt="Python 3.13" src="https://img.shields.io/badge/python-3.13-1d5c3a?logo=python&logoColor=white">
  <img alt="aiogram 3.34" src="https://img.shields.io/badge/aiogram-3.34-1d5c3a?logo=telegram&logoColor=white">
  <img alt="FastAPI and Preact" src="https://img.shields.io/badge/Mini%20App-FastAPI%20%C2%B7%20Preact-1d5c3a?logo=fastapi&logoColor=white">
  <img alt="SQLite" src="https://img.shields.io/badge/SQLite-WAL-1d5c3a?logo=sqlite&logoColor=white">
  <img alt="mypy strict" src="https://img.shields.io/badge/mypy-strict-1d5c3a">
  <img alt="Tests" src="https://img.shields.io/badge/tests-4%2C700%2B-2f9e57">
</p>

<p align="center">
  <a href="https://github.com/Serpe-nt/PlantNurse/actions/workflows/release.yml"><img alt="Build and release" src="https://github.com/Serpe-nt/PlantNurse/actions/workflows/release.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/Serpe-nt/PlantNurse/actions/workflows/codeql.yml"><img alt="CodeQL" src="https://github.com/Serpe-nt/PlantNurse/actions/workflows/codeql.yml/badge.svg?branch=main"></a>
  <a href="https://scorecard.dev/viewer/?uri=github.com/Serpe-nt/PlantNurse"><img alt="OpenSSF Scorecard" src="https://api.scorecard.dev/projects/github.com/Serpe-nt/PlantNurse/badge"></a>
  <a href="https://github.com/Serpe-nt/PlantNurse/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/Serpe-nt/PlantNurse?color=1d5c3a"></a>
  <a href="https://github.com/Serpe-nt/PlantNurse/pkgs/container/plantnurse"><img alt="Container image on ghcr.io" src="https://img.shields.io/badge/ghcr.io-signed%20%C2%B7%20SBOM%20%C2%B7%20SLSA-1d5c3a?logo=docker&logoColor=white"></a>
</p>

PlantNurse looks after the 10 to 30 indoor and balcony plants of one household. Send it a photo and it identifies the plant, diagnoses what is wrong and takes over its care. Every plant gets its own care decision, re-checked quietly whenever something changes. People hear from the bot only when a plant actually needs them, and never more than one care message a day.

It runs entirely in Telegram: each member talks to the bot in their own private chat through inline menus, and a Mini App holds the room map, sun charts and timelines.

## Highlights

| | |
|---|---|
| 📷 **Photo intake** | Send one photo or a whole album. The bot identifies the species, asks only for the facts it is missing, and labels every guess as an estimate. |
| 🩺 **Diagnosis and rescue** | Symptoms are diagnosed from photos and history; a plant in trouble gets a staged rescue plan, with Opus 5.5 taking over for critical cases and a second opinion on request. |
| 💧 **One decision per plant** | Water, check first, skip or alert. It is re-evaluated silently when the plant is due or new evidence arrives, and a fallback estimator keeps care going when the AI is unavailable. |
| 🛡️ **Guarded advice** | One function decides what may be advised now. The latest soil reading wins, wet soil vetoes watering, weak plants are checked before they are watered, and care that really happened is always accepted. |
| 🔔 **Need-based nudges** | Nothing on a day when nothing needs doing. On a care day each member gets one message; whoever acts first clears the item for everyone. Frost, heat and critical plants get an urgent alert. |
| ☀️ **A real sun model** | Windows are modelled by wall, size, depth and obstruction. Solar positions and measured radiation give each plant's daily light at its exact spot, compared with what its species needs, plus scorch risk and the best spot in the home. |
| 🌱 **Growing media** | Soil, orchid bark, clay pebbles with a reservoir and water culture each follow their own rules, and soil readings are judged by species class, so a succulent is never watered early. |
| 💬 **A chat per plant** | Ask about one plant and only that plant's dossier is sent. A router works out which plant a message is about. |
| 🗺️ **Mini App and images** | A room editor, light heatmap, sun charts and health timelines in the Mini App, and rendered plant cards and room maps in chat. |
| 👥 **A household, not a group chat** | Single-use invite links that expire after 48 hours, admin and helper roles, claims ("Anna is on it"), undo and bounded snoozes. |

## How it decides

<p align="center">
  <img src="docs/assets/flow.svg" alt="Evidence feeds a silent evaluation, every proposal passes one guarded-advice check, and only then is anyone messaged: no message when nothing is due, one care message per person on a care day, an urgent alert for frost or a critical plant." width="100%">
</p>

Evaluation is silent. Readings, care entries, photos, weather and light all feed a per-plant decision, and every surface (the care message, the plant card, the Mini App, a completed task) asks the same guard function what may be advised right now. The care rules themselves are settled and written down in [`docs/contracts/care-rules.md`](docs/contracts/care-rules.md).

## Architecture

<p align="center">
  <img src="docs/assets/architecture.svg" alt="Telegram private chats and the Mini App talk to one Docker container running one Python process with three loops: the aiogram bot, a scheduler tick and the FastAPI Mini App API. Packages register themselves and share one SQLite database. Outside services: the Claude API, Open-Meteo, and optionally Meta images and Pl@ntNet." width="100%">
</p>

- **One process, three loops.** The bot uses long polling, so only the Mini App needs a public address. If any loop dies the process exits and Docker restarts it; a lock file refuses a second instance.
- **Durable events.** A change and its event are written in the same transaction (an outbox), and every subscriber tolerates a repeat.
- **Every table has one owner.** Packages talk through protocols in [`docs/contracts/`](docs/contracts/), each with a fake and a conformance suite, and each package registers its own handlers, jobs and routes.
- **Only `ai/` calls Claude**, with a cache policy per route, structured outputs, and `stop_reason` checked before any content is read.

| Package | Does |
|---|---|
| `services` | People and invites, household, inventory, care log, readings, tasks, photos, purge |
| `engine` | Scheduler jobs, the estimator, evaluation, guards, care windows, nudge planning |
| `care` | Plant-health rules: standing risks, recovery, pests, the monthly report |
| `ai` | The Claude gateway, identification, diagnosis, decisions, chat, routing, the cost ledger |
| `light`, `weather` | Room geometry, solar positions, Open-Meteo sync, daily light, verdicts, heatmaps |
| `render`, `art` | Plant cards, room maps, sun charts and timelines; optional decorative art |
| `bot` | aiogram handlers, screens, flows, care messages and plant chat |
| `web`, `webapp/` | The Mini App API (FastAPI) and its frontend (Preact, TypeScript, Vite) |

## Quick start

You need [uv](https://docs.astral.sh/uv/), Python 3.13 and Node.js (for the Mini App build).

```bash
git clone https://github.com/Serpe-nt/PlantNurse.git && cd PlantNurse
uv sync
cp .env.example .env
(cd webapp && npm ci && npm run build)
make run
```

For local development set these in `.env`:

| Setting | Value |
|---|---|
| `ENV` | `dev` (`make run` refuses to start otherwise) |
| `DATA_DIR` | a local folder, for example `./data` |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_BOT_USERNAME` | a test bot from [@BotFather](https://t.me/BotFather) |
| `ADMIN_USER_ID` | your numeric Telegram user ID |
| `ANTHROPIC_API_KEY` | your Claude API key |
| `TELEGRAM_OFFLINE` | `1` to run the scheduler and Mini App without polling Telegram |

Optional keys: `META_API_KEY` turns on decorative art and `PLANTNET_API_KEY` adds Pl@ntNet identification. Every variable is described in [`docs/contracts/config.md`](docs/contracts/config.md). Never commit `.env`.

## Deploying

PlantNurse ships as one Docker service bound to localhost, with an Nginx site file for the Mini App:

```bash
docker compose build
docker compose up -d
curl -s http://127.0.0.1:8087/healthz
docker compose exec -T plantnurse python scripts/doctor.py
```

[`docs/RUNBOOK.md`](docs/RUNBOOK.md) walks through BotFather, the first deploy, Nginx, Cloudflare, health checks, upgrades, rollback, backups and restore. [`docs/ACCEPTANCE.md`](docs/ACCEPTANCE.md) is a checklist to walk through in Telegram once it is running.

Backups are taken nightly and before every migration with SQLite's online backup; photos are content-addressed and hard-linked, and `scripts/restore.py` verifies every file against its hash.

## Testing

| Command | Runs |
|---|---|
| `make check` | ruff, strict mypy, the whole test suite in parallel (pytest-xdist), the wall-clock tests on their own, and the Mini App's typecheck, vitest and build |
| `make check-scope PKG=engine` | lint, types and tests for one package, including its conformance suites |
| `make check-web` | the Mini App only |

Unit tests never touch the network. The end-to-end suite in [`tests/e2e/`](tests/e2e/) drives the real application through a recording Telegram transport and a scripted Claude client, on a simulated clock: a household's first week, a healthy 30-day month, two members racing for the same task, a crash mid-evaluation, frost at night. Tests that call real APIs carry the `live` marker and run only with `--run-live`, because they spend money.

## Privacy

- Photos, chat messages and the care context of a plant go to Anthropic. The city's coordinates go to Open-Meteo. Scenery prompts go to Meta only if art is turned on, and photos go to Pl@ntNet only while that switch is on.
- Logs carry identifiers and event types only, never message text, captions, chat answers or Mini App `initData`; secrets are redacted.
- Strangers get one polite refusal and trigger no AI call. The admin can remove members, delete their chats, and purge a plant with everything recorded about it.

## How it was built

PlantNurse was planned in [`PLAN.md`](PLAN.md) and built by AI agents in [Claude Code](https://claude.com/claude-code). A Chief Lead wrote the contracts, fakes and conformance suites, then five Track Leads (core, light, ai, bot, web-ops) built in parallel in their own git worktrees. Each task went to a developer agent with a self-contained brief in [`docs/briefs/`](docs/briefs/) and was checked by a separate reviewer agent before it was merged. The status files in [`docs/status/`](docs/status/) and the requests in [`docs/requests/`](docs/requests/) are the record of that build.

## Repository layout

```text
src/plantnurse/   the application: one package per area, each with register(container)
webapp/           the Mini App frontend (Preact + TypeScript + Vite)
tests/            unit, contract (conformance) and end-to-end tests; fakes in tests/fakes/
deploy/           Nginx site file and container checks
scripts/          backup, restore, doctor, bot profile, demo data, AI reports
docs/             contracts, runbook, acceptance checklist, briefs and build records
```

## Credits

Weather data by [Open-Meteo.com](https://open-meteo.com/). Generated using Copernicus Climate Change Service information. Solar geometry by [pvlib](https://pvlib-python.readthedocs.io/). Images are drawn with Pillow and Matplotlib using the DejaVu fonts (licence in `src/plantnurse/render/fonts/`).

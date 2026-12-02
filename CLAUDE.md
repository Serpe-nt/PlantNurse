# PlantNurse

Telegram plant-care bot for one household: photo identification, diagnosis, an AI care decision per plant, a window-geometry sun model, and a Mini App. Python 3.13, aiogram 3.34, SQLite, FastAPI, Claude API.

- `PLAN.md` is the master plan. Leads read it. Dev agents do not; briefs are self-contained.
- `docs/contracts/` is the shared truth for data shapes, protocols and rules. Only the Chief Lead changes it.
- `docs/briefs/` holds one brief per dev task.
- `docs/status/<track>.md` is each Lead's status file. `docs/requests/` holds requests from tracks to the Chief.

## Who you are

The build is run by several Leads in parallel (`PLAN.md` section 13).

- **Chief Lead** (session on `main`): writes the contracts and runs the foundation tasks, then owns `main`, merges track branches, answers requests, runs the full check, runs the end-to-end tasks and the release.
- **Track Lead** (session in a track's worktree, on branch `track/<name>`): dispatches that track's briefs in order, has each reviewed, commits to its own branch, marks tasks ready, files requests. Never edits shared files or another track's folders, never merges to `main`.
- **Dev agent:** implements the one brief it was given. Read this file, your brief, and the contracts your brief names before writing code.
- **Reviewer:** judges one finished task against its brief, looking only at that task's manifest. Changes no files.

## Commands

| Command | Who | Does |
|---|---|---|
| `make check-scope PKG=<package>` | devs, reviewers, Track Leads | ruff, mypy for that package only, and that package's tests including its conformance suites |
| `make check-web` | web devs and reviewers | installs web dependencies if missing; type-check, vitest, build |
| `make check` | Chief Lead only, on `main` | everything, for the whole repository |
| `make test PKG=<package>` | anyone | that package's tests only |
| `make run` | owner, with `ENV=dev` only | start the app locally |

## Rules for every dev agent

1. Edit only the paths your brief lists under "You own". You also own your package's `__init__.py` files and `tests/<package>/conftest.py`.
2. These are Chief-only, whatever you need: every file the foundation tasks (T01–T04) created, and `docs/contracts/**`. That includes `pyproject.toml`, `uv.lock`, `Makefile`, `alembic.ini`, `.env.example`, the top-level modules of `src/plantnurse/` (`app.py`, `__main__.py`, `config.py`, `clock.py`, `events.py`, `logging.py`, `container.py`, `supervisor.py`, `health.py`, `state.py`), `db/**`, `domain/**`, `tests/fakes/**`, `tests/contracts/**` and `tests/conftest.py`. If you need a change there, say so in your report under "Requests"; your Lead files it. Meanwhile use the stated workaround: for data that needs a new column or table, the `package_state` store.
3. No git commits, stashes, branch switches or resets. Your Lead commits.
4. Do not start subagents.
5. Code against the protocols in `docs/contracts/` and the fakes in `tests/fakes/`. Never import another package's internals. If you implement a protocol, run its conformance suite from `tests/contracts/` against your implementation, wired from your own tests folder.
6. Unit tests never touch the network. Tests that spend money carry the `live` marker and are skipped by default; do not run them.
7. Never read, print, write or request real secrets.
8. Every behaviour in your acceptance criteria gets a test, or a stated manual check when a test is not possible.
9. Do not wait for another track. If the real code you need is not there, the fake is the answer.

## Conventions

- **Time.** Store UTC; convert to the household time zone at the edges. Inject a clock.
- **Facts carry two times:** when it happened and when it was recorded. Each record keeps its origin and the member who actually observed or acted.
- **Care rules are settled** (`docs/contracts/care-rules.md`): care cycle, readings by species class and growing medium, the guard table, task occurrences, undo, snooze, claims. Implement them as written.
- **One guarded-advice function** decides what may be advised now. Every surface uses it, and it is re-checked when an AI result is saved, when advice is shown, and when a suggested task is completed. Guards limit advice, never records: care that really happened is always accepted.
- **Nudges are need-based.** At most one care message per member per day; nothing on a day when nothing needs doing.
- **Actors.** People act as admin or helper. Schedulers and AI features act as the narrow system actor, which can never log care or a reading.
- **Three kinds of information stay separate:** forecasts, inferences from measured weather, and a person's readings.
- **Unknown is a valid answer.** Never invent prior care, a species or a measurement. Label estimates as estimates.
- **Events are durable.** A change and its event are written in one transaction (the outbox). Consumers tolerate a repeat.
- **Every table has one owning package.** Only the owner touches it with SQL; everyone else uses the owner's protocol.
- **Registration.** Each package exports `register(container)` for its subscribers, jobs, handlers and routers. Nobody edits `app.py` to add a feature.
- **Light.** Azimuth is compass degrees clockwise from north. A room's rotation is the azimuth of its +y axis; +x is +y turned 90° clockwise seen from above. SI units. Weather requests are in UTC with Unix timestamps.
- **Claude API.** Only `ai/` calls the SDK. Each route has its own cache policy. Chat replays earlier answers as text only.
- **Telegram.** HTML parse mode through one escape helper. Lengths are measured in UTF-16 units by one function: 4,096 per message, 1,024 per caption; callback data at most 64 bytes. Answer the callback first, then do the work. Edits go through the per-chat render queue. Private chats only.
- **Logging.** Identifiers and types only; never message text, captions, chat answers or `initData`.
- Deterministic output wherever content is hashed or cached. Typed Python; pydantic at boundaries; no bare `except`. Constants and thresholds live in one module per package with a one-line note each.

## Do not rely on memory for these

- **Telegram:** Bot API 10.5 and aiogram 3.34 (`docs.aiogram.dev`). Button `style` and `disabled`, `sendMessageDraft` and rich messages are new; each sits behind a capability flag with a fallback.
- **Claude API:** load the bundled `claude-api` skill before writing SDK code. Model IDs are `claude-sonnet-5-5` and `claude-opus-5-5`. No `temperature`, `budget_tokens`, prefill or forced `tool_choice`; structured outputs instead, with no length or range limits in schemas. Check `stop_reason` before reading content.
- **Open-Meteo:** request UTC and Unix time; hourly radiation is a mean over the preceding hour.
- **Meta image API:** read Meta's current developer docs before coding.

## Dev report format

Finish with exactly these sections:

```
## Result
One paragraph: what now exists.
## Files
Every path you changed or created, one per line. This is your manifest: the reviewer judges exactly these files, so it must be complete.
## Verification
Commands run and their outcome (paste the summary lines).
## Acceptance criteria
Each criterion from the brief: met / not met, and the test or check that shows it.
## Integrated against
For each protocol you used: the real implementation or the fake.
## Deviations
Anything done differently from the brief, and why.
## Requests
Changes you need outside your owned paths (contract, column, setting, dependency, a fix in another package), with the workaround you used, or "none".
## Risks and follow-ups
What your Lead should know.
```

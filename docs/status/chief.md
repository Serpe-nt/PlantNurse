# Chief Lead status

Updated 2026-12-03.

## What may start

The foundation is done and tagged `foundation` (commit 6f69b57). **All five tracks may start**: core, light, ai, bot and web-ops (`PLAN.md` §13.3), each in its own worktree on `track/<name>`, created from the `foundation` tag as `KICKOFF.md` describes. The integration track (T42, then T52 and T53) is the Chief's and starts once the tracks deliver.

Before starting each task, a Track Lead merges `main` into its branch to pick up contract changes.

`make` needs `uv` on the PATH (`KICKOFF.md` prerequisites).

## Merges done

| Commit | Task | Review |
|---|---|---|
| 74ba567 | Contracts (`docs/contracts/**`) and the T02b/T02c/T02d split of the domain task | Chief |
| 351c7cc | T01 foundation: project, config, clock, events, container, supervisor, health, state, logging, db engine, backup, migrate, 0001_core | accept |
| 12bacd2 | T02 schema: 53 tables, 0002_schema, `domain` ids, enums, actor, errors, presets, limits, tables, canonical | accept |
| e1908d1 | Fix: canonical JSON normalises datetimes inside models | Chief |
| 6fa4ef9, a7e97f7 | T02c light, weather, render and art domain types; aware datetimes and signature tests | accept |
| c639735 | T02b services, events, engine, nudges and care-advisor domain types | accept |
| 6fbf01c, 9cb8d9f | T02d AI and bot-framework domain types; key, size and screen-ref fixes | accept |
| 0a6758c | T03 core fakes and conformance suites, canonical household, test conftest | accept, then fixes |
| 6f69b57 | T04 edge fakes and suites, recording Telegram transport, fake Claude client | accept after one round of changes |

The full `make check` passes on the `foundation` commit.

### Integration passes

| Date | Merged | Also | `make check` on `main` |
|---|---|---|---|
| 2026-12-03 | light T11 (0b2583f), web-ops T23 (265ab6a) | `plantnurse.web` added to `PACKAGES`; backup fix 9953961 for web-ops-001 | green |

## Contract changes

All are in `main` at the `foundation` tag, so tracks start with them.

| Change | Tracks affected |
|---|---|
| `domain.md` §9: pydantic models go through `model_dump(mode="python")`, so a datetime nested in a model is written in UTC with `Z` and a naive one is refused. | all that hash or cache DTOs (core, ai, light) |
| `README.md`: every `datetime` in a DTO code block is `pydantic.AwareDatetime`. | all |
| `engine.md` §6: `CompletionArrange` (`occurrence`, `resolve`) is part of the arrange hooks for `CareGuardConformance` and `EngineWindowsConformance`. | core (T30, T35) |
| `services.md` Care rule 1: `occurrence_id` on `log_care` is passed only by `Tasks.complete`, which resolves that occurrence itself. | core (T10), bot |
| `services.md` Notes: empty text is `ValidationFailed("text", "empty")`, over 2,000 characters `ValidationFailed("text", "too_long")`. | core (T10), bot |
| `services.md` Tasks rule 6: a snooze `until` not after today is `ValidationFailed("until", "not_after_today")`. | core (T10), bot |
| `bot-framework.md` BotRegistry rule 4: the post-finalize reason is `after_finalize`, matching §5 rule 1. | bot (T13) |
| `app.md` §9 rule 2: every directory inside a backup is mode 700; a file that disappears between listing and linking is skipped (${fixHash}). | web-ops (T41) |
| `app.md` data directory: the photo and art stores write their files with mode 600 (${fixHash}). | core (T10), light (T43) |

## Notes for tracks

- **Conformance suites assert some details the contracts only imply** (T03): meter readings 1–3, 4–7 and 8–10 as dry, middle and wet; window row 4 as `max(3, round(0.2 * interval))`; delivery retry timing and quiet-hour release times. T30, T34 and T37: check these against your reading of the contract and file a request if one is wrong.
- **Extra arrange hooks** beyond the contracts: the AI arrange adds `actor("helper2")` and `ledger()`; the art and render arranges have their own hooks (T04). A real wiring must provide them.
- **The care-advisor fake models only part of the behaviour** (standing risks for the first four kinds, check wording, technique, pests, recovery, reports). `best_spot` is always `not_available` in the fake.
- **The JobRunner crash case** has no arrange hook; `FakeJobRunner.simulate_crash` exists on the fake only.
- **`RecordingSession`**: `getUpdates` ignores `offset`; `calls` grows with every empty poll, so filter `GetUpdates` in assertions; edits raise "message is not modified" like Telegram.
- **The BotRegistry suite** checks only `field="registry"` after finalize, not the reason code.
- **The bot registry fake** uses its own reason codes until the bot constants module exists (T13 owns it); `GROUP_NOTICE` is a literal in `tests/fakes/telegram.py` for the same reason.
- **`ScreenRef.params`** dumps subclass fields but loads as the base `ScreenParams`; store params separately, as the nav record does (T13).
- **`HealthTimelineInput.photos`** does not enforce `TIMELINE_MAX_PHOTOS`; T32's resolver must.
- **`PRICES`** keeps the contract's `claude-sonnet-5` fallback cache-read price of 0.20; T12 checks model IDs and prices against the `claude-api` skill before writing SDK code.
- **`Suggestion.payload`** is a plain union; if a payload gains an all-optional shape, set `extra="forbid"` on the payloads.
- **T52 brief**, scenario P now asserts the settings refusal (`evaluation_not_before_care_round`).

## Open defects (Chief-owned files, none blocking)

- T01: the minimal runner retries a failing nightly backup every tick (needs a retry gap); the outbox is never pruned and replay rescans it all; the supervisor takes the lock before logging is configured, so an unwritable `DATA_DIR` exits 1 unlogged; missing tests for `allowed_updates` after registration, a non-`getUpdates` 409 and a skipped local time; a `free_port` race in the subprocess tests.
- T02: no test asserts the required indexes by name; some plant-keyed tables (photo_attachments, notes, health_log, growth_entries) have no plant index (fine at household size); no `SpeciesKey` normaliser.
- Tests: `tests/conftest.py` loads `plugin_edges` after import, so pytest warns it cannot rewrite its asserts.

## Requests

| Request | State |
|---|---|
| `docs/requests/web-ops-001.md` (backup gaps, `PLANTNURSE_TAG`) | answered in 9953961; web-ops removes the two strict xfail markers and sets `compose.yaml` to `latest` |

# T02 — Schema, migrations, domain types

Track: foundation · Agent: dev-core · Order: 2 · Needs merged: T01 · Builds against fakes of: —

## Goal

The complete database schema, its single initial migration, the connection pragmas, and the shared domain types every track codes against. After this task the schema and domain types are Chief-only: a track that later needs a column keeps its data in `package_state` and asks. So every table, column, enum value and DTO that a later task needs must exist now.

## You own

- `src/plantnurse/db/engine.py` (taken over from T01: add the pragmas), `src/plantnurse/db/types.py`, `src/plantnurse/db/models/**` (except leave T01's `base.py` and `core.py` working), `src/plantnurse/db/migrations/versions/**`.
- `src/plantnurse/domain/__init__.py`, `ids.py`, `enums.py`, `actor.py`, `errors.py`, `presets.py`, `limits.py`, `tables.py`, `canonical.py`. The protocol modules of the other contracts (`services.py`, `engine.py`, `events.py`, `nudges.py`, `care_advisor.py`, `light_weather.py`, `render.py`, `art.py`, `ai.py`, `bot_framework.py`) belong to T02b, T02c and T02d, which run after you.
- `tests/db/**`, `tests/domain/__init__.py`, `tests/domain/base/**`.

## Read first

`docs/contracts/domain.md` (authoritative for every column, enum value and DTO), `services.md` (Actor rule and role matrix), `care-rules.md`, `nudges.md`, `engine.md`, `ai-routes.md`. Where this brief and `domain.md` differ, `domain.md` wins; say so in your report.

## Build

### 1. Models, one module per owning package

Every table has exactly one owning package; only that package reads or writes it with SQL, and every other package uses the owner's protocol. Put each owner's tables in its own module, `db/models/<owner>.py`, so ownership is visible in the code. Provide `domain/tables.py` with `TABLE_OWNERS: dict[str, str]` mapping every table name to its owner.

| Owner | Tables |
|---|---|
| foundation (T01, already built) | `outbox`, `package_state` |
| services | `users` (role, two nudge switches: care messages, urgent alerts), `invites` (hashed code, created-by, expiry, used-by, revoked), `household` (settings, including the quiet-week note on or off), `locations` (city, latitude, longitude, elevation, time zone; city-level only) |
| services | `rooms` (size, height, rotation, wall reflectance, indoor or outdoor), `windows` (wall A–D, offset, width, height, sill height, reveal depth, glazing preset, glazed fraction (the share of the opening that is glass, not frame; default 0.75), opens-for-airing, obstruction profile, overhang), `plants` (species link and confidence, growing medium, pot facts including drainage hole and pot size, flags, status, canopy height and width, height preset, revision, care-state revision, new-to-home date, indoor or outdoor, rain exposure, added-by and added-at, archived), `plant_placements` (dated: plant, room, floor position, canopy height, effective-from) |
| services | `care_events` (kind, happened-at, recorded-at, approximate flag, origin, member, task occurrence, batch, amount, voided and voided-by), `soil_readings` (same times and attribution, check kind, level, ready-to-water flag, optional meter value, voided), `environment_events` (inferred, e.g. measured rain on an exposed pot), `growth_entries`, `health_log`, `symptoms`, `diagnoses` (issue key, pest type, follow-up), `notes` |
| services | `task_occurrences` (kind, plant, window earliest and latest day, original latest day, state, snoozed-until, completed-by, claim holder and expiry, batch, origin, predecessor, idempotency key) |
| services | `photo_blobs` (bytes once per hash, metadata stripped: the original plus working copies at 1568 px and 2576 px on the long edge and a thumbnail, each with its own hash), `photo_attachments` (plant, date, source, album, view type, operation ID, uploader) |
| services | `message_plants` (chat ID + message ID → plant) |
| weather | `weather_hourly`, `weather_archive_hourly`, `sun_positions`, `light_tables`, `room_light_tables`, `light_daily`, `light_monthly`, `heatmaps` |
| engine | `decisions`, `evaluation_progress`, `job_runs`, `nudges` (one row per logical message), `nudge_pages` (per recipient per page: chat, message ID, the item IDs pinned to that page), `deliveries` (per recipient: pending, sent, uncertain, failed, skipped) |
| care | `standing_risks`, `care_protocols` (pest and recovery state) |
| ai | `species_profiles`, `species_synonyms`, `analyses`, `dossiers`, `conversations` (one per member per plant; exactly one general conversation, with no plant, per member), `messages`, `ai_calls` |
| render | `render_cache` |
| art | `art_assets` (with approval state) |
| bot | `fsm_state` |

All timestamps are stored in UTC. Provide a column type in `db/types.py` that refuses naive datetimes on write and returns aware UTC datetimes on read.

**State later tasks rely on.** Confirm that `domain.md` gives each of these a home (a table and column, or a named `package_state` key) and that your models implement it: FSM storage; evaluation progress per date; job runs with run keys; pest and recovery protocol state; notes; growth entries; the window "opens for airing" attribute; the served model per AI call (router stage counts live in `package_state`, owned by `ai`, not in a table); each member's active plant; markers that an urgent alert was already sent; the monthly health report; claim holder and expiry; snooze-until and original latest day; batch IDs for bulk completion. The estimator's learned factor and calibration count are derived from history, not stored. If `domain.md` has no home for one of these, do not invent one: list it under "Requests".

### 2. Constraints and indexes

- `conversations`: a partial unique index on member where plant is NULL (one general conversation per member; SQLite treats NULLs as distinct in an ordinary unique constraint, so a plain unique constraint does not work), and a unique index on (member, plant) where plant is not NULL.
- Unique: `photo_blobs.hash`; `photo_attachments.operation_id` (when present); `message_plants (chat_id, message_id)`; `task_occurrences.idempotency_key`; `deliveries (nudge_id, member_id)`; `nudge_pages (nudge_id, member_id, page_no)`; `job_runs.run_key`; `package_state (package, key)`; `invites.code_hash`.
- Foreign keys everywhere a row refers to another, with explicit delete behaviour: purging a plant (an admin action) removes its attachments, care events, readings, occurrences, decisions, conversations and messages; a photo blob is removed only when no attachment uses it (enforced in services, so the blob key is `RESTRICT`).
- Indexes for the reads every morning does: open occurrences by plant and state; readings and care events by plant and happened-at; decisions by plant and date.

### 3. Initial migration

Replace T01's `0001_core` with one initial migration that creates every table, index and constraint above, including `outbox` and `package_state` exactly as T01 defined them (nothing has been deployed, so the release ships a single initial migration). Downgrade drops everything. The migration and the models must agree: autogenerate against the migrated database produces no differences.

### 4. Connection pragmas (`db/engine.py`)

On every new connection: `journal_mode=WAL`, `foreign_keys=ON`, `busy_timeout=5000`, `synchronous=NORMAL`. Keep T01's `hide_parameters=True`.

### 5. Domain types (`domain/`)

Enums and frozen pydantic DTOs exactly as `domain.md` defines them. Expect at least these enum values (snake_case):

| Enum | Values |
|---|---|
| Actor kind | `admin`, `helper`, `none` (stranger), `system`. The system actor is used by schedulers and AI features. It may create and update task occurrences, store decisions and AI results, and record inferred environment events; it can never log care or a reading. The Actor type exposes this as data so services can enforce it. |
| Plant status | `healthy`, `stressed`, `critical` (a status upgrade moves one level at a time) |
| Light verdict | `too_dark`, `low`, `good`, `very_bright`; scorch risk is a separate boolean flag |
| Light class | `low_light`, `medium`, `bright_indirect`, `some_direct_sun`, `full_sun`; plus a direct-sun tolerance |
| Watering sensitivity class | `moisture_loving`, `average`, `drought_tolerant` |
| Growing medium | `soil`, `bark`, `clay_pebbles_reservoir`, `water_culture`, `unknown` |
| Check kind | `top_2cm`, `finger_depth`, `whole_pot`, `bark_weight`, `reservoir`; a reading stores the check kind, one of three levels, and the ready-to-water flag |
| Decision action | `water`, `check_first`, `skip`, `alert` |
| Task kind | at least `water`, `check`, `rotate`, `clean_leaves`, `feed`, `mist`, `pest_check`, `repot_check`, `follow_up`, `rescue_checkpoint`, `pest_treatment`, `pest_inspection`, `reservoir_check`, `refill`, `water_change`, `flush`, `photo_request`, `intake_question`, `risk_fix`, `isolate`, `set_traps`, `seasonal_advice` |
| Task origin | `decision`, `recurrence`, `calibration`, `first_check`, `diagnosis_follow_up`, `rescue_checkpoint`, `risk_fix`, `pest_protocol`, `seasonal_advice`, `photo_request`, `intake_question`, `ready_reading` (the must-do watering a ready reading opens) |
| Task state | `open`, `snoozed`, `done`, `cancelled`, `superseded` |
| Care entry origin | at least `app` (a person logged it), `task` (a task completion), `bulk` (a bulk batch), `intake` (a last watering reported at intake: stored as an approximate entry that seeds the estimator, starts no care cycle and is not counted as care done in the app) |
| Nudge kind and switch | `care_message` and `evening_reminder` (switch: care messages); `urgent_alert` (switch: urgent alerts); `quiet_week_note` (switch: care messages, plus the household's quiet-week on/off setting); `claim_question` ("Did you water it?" to the claimant when a claim expires; switch: care messages); `admin_notice` (admin only, always on) |
| Delivery state | `pending`, `sent`, `uncertain`, `failed`, `skipped` |
| Wall | `A` (+y), `B` (+x), `C` (−y), `D` (−x) |
| Glazing preset | `single`, `double`, `low_e_double`, `triple` |
| Height preset | `floor`, `sill`, `shelf`, `exact` |

Also a `NUDGE_SWITCH` mapping from every nudge kind to its switch, with a test that every kind is mapped.

### 6. Canonical JSON and content hash (`domain/canonical.py`)

`canonical_json(value) -> bytes`: UTF-8, sorted keys at every depth, no insignificant whitespace, enums by value, aware datetimes as ISO 8601 UTC with a `Z` suffix (naive datetimes refused), floats in shortest round-trip form with `-0.0` written as `0.0`, NaN and infinity refused, pydantic models through their JSON-mode dump. `content_hash(value) -> str`: SHA-256 hex of `canonical_json(value)`.

## Acceptance criteria

- `make check-scope PKG=db` and `make check-scope PKG=domain` pass.
- On an empty file, upgrade to head creates every table in `TABLE_OWNERS`; downgrade to base leaves no application tables; upgrade again succeeds. Autogenerate against the upgraded database reports no differences.
- `TABLE_OWNERS` equals the owner table in Build 1 (with `outbox` and `package_state` owned by `foundation`) (a test spells out the expected mapping), and every model table appears in it exactly once.
- A fresh connection reports `journal_mode` `wal`, `foreign_keys` 1, `busy_timeout` 5000 and `synchronous` 1 (NORMAL).
- Inserting a second general conversation (plant NULL) for the same member fails; a general conversation for a different member succeeds; two conversations for the same member and the same plant fail; the same member with two different plants succeeds.
- Each unique constraint in Build 2 rejects a duplicate in a test. Inserting a care event for a non-existent plant fails (foreign keys on). Deleting a photo blob still referenced by an attachment fails.
- Writing a naive datetime through the UTC column type raises; an aware non-UTC datetime is stored and read back as the same instant in UTC.
- A schema test shows the columns that carry the settled rules: `care_events` and `soil_readings` each have happened-at, recorded-at, member, origin and voided; `soil_readings` has check kind, level and ready flag; `task_occurrences` has original latest day, snoozed-until, claim holder and expiry, batch and predecessor; `plants` has revision and care-state revision; `nudges`, `nudge_pages` and `deliveries` exist with a care message for two members on two pages each stored as 1 nudge row, 2 delivery rows and 4 page rows.
- Every item in the "state later tasks rely on" list is mapped to its table and column (or `package_state` key) in a table in your report; any without a home is a request.
- Every enum in Build 5 has the listed values (or `domain.md`'s, if it differs); every nudge kind maps to a switch; the system actor's data says it cannot log care or readings.
- `content_hash` is equal for dictionaries that differ only in key order (also nested), differs when one value changes, is equal for `0.0` and `-0.0`, refuses NaN and naive datetimes, and gives the same hash for the same aware instant expressed in two time zones. A hypothesis test shows `canonical_json` is stable under key permutation.

## Out of scope

Service logic, repositories and queries beyond what the tests need (T10 and the other owners). Fakes, conformance suites, factories, the sample household (T03, T04). Changing T01's outbox, state API, supervisor or Makefile.

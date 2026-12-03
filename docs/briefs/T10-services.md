# T10 — Services I: people and invites, household, inventory and placements, photos, message map, purge

Track: core · Agent: dev-core · Order: 1 · Needs merged: foundation · Builds against fakes of: —

## Goal

The first half of the rule-enforcing service layer: who is in the household and what they may do, the household's settings, the rooms, windows and plants with their dated placements, photos, the message-to-plant map, and purging. T14 builds the second half (care, readings, health, notes, tasks) in the same package right after you, so you also build the small shared core both halves use: the actor checks, the unit of work, the plant-row helpers and the in-transaction lifecycle hooks.

## You own

- `services/__init__.py` (exports `register(container)`)
- `services/common/**` (shared by T10 and T14; T14 imports it and never edits it)
- `services/people/**`, `services/household/**`, `services/inventory/**`, `services/photos/**`, `services/message_map/**`
- `tests/services/**` except `tests/services/care_tasks/**` (T14's), including `tests/services/__init__.py` and `tests/services/conftest.py`

T14 will own `services/care_tasks/**` and `tests/services/care_tasks/**`. Do not create files there.

Tables you read and write: `users`, `invites`, `household`, `locations`, `rooms`, `windows`, `plants`, `plant_placements`, `photo_blobs`, `photo_attachments`, `message_plants`. The services package also owns the care and task tables, but only T14's code touches them; you reach them through the lifecycle hooks below. Never read or write another package's table with SQL; write the outbox only through the events API.

You do not edit `app.py`, `config.py`, `db/**`, `domain/**`, `tests/fakes/**`, `tests/contracts/**`, `tests/conftest.py` or `docs/contracts/**`. If a column you need is missing, keep the data in the `package_state` store (`app.md`) and say so under "Requests" in your report.

## Read first

`CLAUDE.md`; `docs/contracts/services.md` (Users, Household, Inventory, Photos including the stored copy for a given size, MessageMap, the Actor rule, the role matrix), `domain.md` (entities, enums, DTOs, columns), `events.md` (member removed, purge requested, plant purged, photo deleted and the rest; the subscriber rule), `config.md` (settings, defaults, photo directory), `app.md` (`register(container)`, the state store). The fakes in `tests/fakes/` and the conformance suites in `tests/contracts/`. Use the canonical sample household from `tests/fakes/` (built in T03) for fixtures; do not write a second seed.

## Build

### 1. Shared core (`services/common/`)

- **Actor checks.** One function per permission in the role matrix of `services.md`, raising a typed permission error. If `services.md` and this brief differ, `services.md` wins and you say so in your report. The minimum the matrix must give:
  - **Helper:** view everything; log care, record readings, answer, claim and snooze tasks (T14); add photos; delete a photo they uploaded within 24 hours of upload; record symptoms, growth and notes (T14); edit the facts of a plant they added, within 24 hours of adding it.
  - **Admin:** everything a helper can, plus rooms, windows, plants (create, edit, move, archive, restore, purge), status changes, settings, invites and members, deleting any photo, voiding any entry or reading at any time.
  - **System actor** (scheduler and AI features): may set species links, record message-map rows, and do what T14 lists for it. It may never log care or record a reading.
  - **None** (stranger): nothing.
- **Unit of work.** A short transaction helper that writes the change and exactly one outbox event per change through the events API; a rolled-back change writes none.
- **Plant-row helpers** for T14, all inside the caller's transaction: lock a plant row; `bump_plant_revision`; `bump_care_state_revision` (returns the new value); `set_plant_status` (writes the status and bumps the plant revision).
- **Lifecycle hooks.** A registry of async hooks called inside the same transaction as: plant archived, plant purged (called before the plant row is deleted), member removed. T14 registers its hooks (cancel occurrences, delete care rows, release claims). With no hook registered the operation still works.
- Time comes from the injected clock. Everything is stored in UTC; conversion to the household zone happens only where a local date or time is asked for.
- No imports from `ai/`, `bot/`, `web/`, `engine/`, `care/`, `light/` or `weather/`.

### 2. Users and invites (`services/people/`)

- Resolve a Telegram user ID to an `Actor`: admin (the configured `ADMIN_USER_ID`, read on every start), helper (redeemed an invite and not removed), or none.
- **Invites.** Only the admin creates one. The code has at least 128 random bits (`secrets.token_bytes(16)` or more), encoded as base64url without padding; the full start parameter is under 60 characters and uses only `A–Z a–z 0–9 _ -`. Only a SHA-256 hash of the code is stored. A code works once and expires 48 hours after creation. The admin lists pending invites (unused, unexpired, not revoked) with creation and expiry times and can revoke one. Redeeming a used, expired, revoked or unknown code is refused with one typed reason. Redeeming makes that Telegram user a helper.
- **Nudge switches per member:** care messages on or off, urgent alerts on or off; both default on. `recipients(switch)` returns active members with that switch on, in a stable order. `is_eligible(member, switch)` answers for one member and is called again immediately before sending. A query returns the admin's chat for admin notices, which ignore switches.
- **Removing a member** (admin only; the admin cannot remove themselves), in one transaction: the user row is kept with a removed flag so their name stays on care history; the member-removed hooks run (T14 releases their claims); their next request resolves to no actor; one member-removed event carries whether the admin chose to purge their conversations. The bot and the AI package clean up their own data from that event.
- **Purging a member's conversations** is requested with the removal, or later by the admin, and only writes the purge-requested event. The AI package owns conversations and deletes them.

### 3. Household (`services/household/`)

- One household row and one location row. The location holds city name, latitude, longitude, elevation and time zone at city level only; it may be unset. Until a city is set, the time zone is the default from `config.md`.
- Settings and defaults: care-round time 08:00; evening reminder 19:00; quiet hours 22:00–07:00; routine cut-off 20:00; evaluation time 06:00; preferred care days none; quiet-week note on; Pl@ntNet off; the soft spend threshold (a monthly amount in US dollars, off by default; the AI package reads it through the Household protocol); capability flags (button styles, message drafts, rich messages) as `config.md` gives them.
- **Validation on every write.** A care-round time or evening reminder inside quiet hours is refused with a typed reason and the old value kept; so is either time after the routine cut-off, and a cut-off inside quiet hours. Quiet hours may span midnight. With quiet hours 22:00–07:00, care-round times 23:00 and 06:30 are refused; 07:00 and 08:00 are accepted.

### 4. Inventory (`services/inventory/`)

- **Rooms:** name, indoor or outdoor, size, height, compass rotation, wall reflectance (light, medium, dark).
- **Windows:** wall (A, B, C, D), offset, width, height, sill height, reveal depth (default 0.2 m), glazing preset (single, double, low-e double, triple; default double), glazed fraction, the share of the opening that is glass (default 0.75), opens-for-airing (default no), obstruction profile, optional overhang.
- **Plants:** species link and confidence (may be unknown), nickname (defaults to the species' common name, else "Plant N" with N the next free number), growing medium (soil, bark, clay pebbles with a reservoir, water culture, unknown), pot facts (diameter, depth, material, drainage hole yes / no / unknown, saucer), flags (near a radiator, draughty spot, outdoor, rain exposure per pot), status, canopy height (floor, sill or shelf preset, or an exact value; when skipped, an estimate is stored and flagged as an estimate), canopy width, new-to-home date, who added it and when, archived. A plant can be created with nothing but a name and a room.
- **Fact updates.** Each plant fact is editable on its own through Inventory (pot size, material, drainage and saucer; medium; flags; canopy height and width; new-to-home date), so a fact update proposed in plant chat and confirmed by a member is applied with one call, under the same role rules as any edit. A pot change is one such call; the repot itself is a care entry and a new symptom a Health record (T14).
- **"Same as the last plant":** the room, pot and medium of the last plant this member added.
- **Dated placements.** Every move adds a placement row with the time it took effect; earlier rows are never rewritten. Queries: placement in effect at a given time; placement history of a plant since a time; all placements in a room since a time; plants whose current position is within a given distance of a plant in the same room.
- **Geometry hash** per plant: SHA-256 of canonical JSON (sorted keys) of its room, the room's windows and its placement.
- **Plant revision** increases on a change of species, status, placement (room, position or canopy), archive and restore, and on nothing else (`services.md` Inventory rule 5).
- **Archive** hides the plant and runs the archived hooks (T14 cancels its open occurrences) in the same transaction. Restore reopens nothing.
- **Purge** (admin) runs the purged hooks (T14 deletes care, reading, health, note and task rows), deletes the plant's placements, attachments (releasing unreferenced blobs as in Photos) and message-map rows, then the plant, and writes one plant-purged event so other packages delete their own rows.

### 5. Photos (`services/photos/`)

- **Intake:** apply the EXIF orientation to the pixels, strip all metadata (EXIF including GPS, XMP, comments), hash the stripped original with SHA-256, and store it once per hash under the photo directory from `config.md`. Derived copies: working copies at most 1568 px and at most 2576 px on the long edge, and a thumbnail at most 320 px (starting value). Encoding settings are fixed constants so a regenerated copy is byte-identical to the first one.
- **Attachments:** each intentional use is its own attachment: plant, date, source, album ID, view type, uploader, operation ID. The same image can be attached to two plants. A retry with the same operation ID returns the existing attachment and adds nothing.
- **Stored copy for a size** (original, 2576, 1568, thumbnail): returns the stored bytes exactly, never re-encoded on the way out. A missing derived copy is regenerated from the original on read and saved. A missing original is reported as missing, never invented.
- **Delete** (the uploader within 24 hours of upload, or the admin): removes the attachment; when no attachment still references the blob, the blob and its derived copies are deleted. One photo-deleted event carries the attachment ID, the blob hash and whether the blob was deleted, so the AI package discards analyses built on it.

### 6. Message map (`services/message_map/`)

`record(chat_id, message_id, plant_id)` and `lookup(chat_id, message_id)`; the key is chat and message together. The bot decides which messages are mapped. Rows go when the plant is purged.

### 7. Registration and conformance

`services/__init__.py` exports `register(container)`. It builds your services with the clock and the database, then registers the optional sub-package `services.care_tasks` if it exists, using the sub-module discovery that `app.md` defines, so T14 adds its half without editing your files. Its one job is `services.photo_cleanup` (`app.md`, `services.md` Photos rule 4). Wire the conformance suites from `tests/contracts/` for Users, Household, Inventory, Photos and MessageMap against your real implementations from `tests/services/`.

Starting values you choose that are not given here (for example the thumbnail size or JPEG quality) go in one constants module with a note, and each is listed in your report.

## Acceptance criteria

- The conformance suites for Users, Household, Inventory, Photos and MessageMap pass against the real implementations, run from `tests/services/`.
- Role matrix: a table-driven test calls every mutating method you own as admin, helper, stranger and system actor. A helper can edit a plant they added at 23 h 59 min and cannot at 24 h 01 min; a helper cannot edit another member's plant; only the admin archives, restores and purges.
- Invites: a code matches `^[A-Za-z0-9_-]{22,59}$` and decodes to at least 16 random bytes; the stored value is its SHA-256 hash, not the code; it works once; at 47 h 59 min it works and at 48 h 01 min it is refused; a revoked code is refused; the pending list shows an unused, unexpired, unrevoked invite and nothing else; only the admin can create, list or revoke.
- Removal: a removed member resolves to no actor on the next call; a registered test hook runs inside the same transaction (a failure in it rolls back the removal); their name is still returned for their user ID; one member-removed event is written with the purge choice; the admin cannot remove themselves.
- Switches: `recipients("care messages")` excludes a member who switched care messages off and `recipients("urgent alerts")` still includes them; `is_eligible` is false for a removed member.
- Settings: with quiet hours 22:00–07:00, care-round times 23:00 and 06:30 are refused and the old value kept; 07:00 is accepted; an evening reminder of 20:30 with cut-off 20:00 is refused; the soft spend threshold is off by default and, once set by the admin, is returned through the Household protocol; a helper cannot set it.
- A pot change (diameter 14 cm to 18 cm) is applied with one Inventory call by the admin, or by the member who added the plant within 24 hours, and refused for another helper.
- A plant is created with unknown species, unknown medium and only a name and room. "Same as the last plant" returns the last plant this member added, not another member's.
- Placement: a move adds a row and leaves earlier rows untouched; the placement in effect at a past time is returned; the plant revision rises on the move; plants within 1 m in the same room are found and one 1.2 m away is not.
- Plant revision rises on species, status (through `set_plant_status`), room or position, and archive changes only; `bump_care_state_revision` changes the care-state revision and not the plant revision.
- Archive and purge run their registered hooks in the same transaction; a hook that raises rolls the whole operation back.
- Photos: a JPEG carrying GPS EXIF and a rotation tag is stored with no metadata and upright pixels; the stored copies for 1568 and 2576 have long edges at most those sizes; one image attached to two plants yields one blob and two attachments; the same operation ID twice yields one attachment; deleting the 1568 copy and asking for it regenerates bytes identical to the deleted ones; deleting one of two attachments keeps the blob and deleting the second removes the blob and its copies; a helper can delete their own upload at 23 h and not at 25 h, and cannot delete another member's.
- Purge: removes the plant, its placements, attachments and message-map rows, keeps a blob still attached to another plant, and writes one plant-purged event.
- Message map: the same message ID in two chats maps to two different plants; an unmapped message returns none.
- `register(container)` works with and without a `services.care_tasks` package present.
- Events: each committed mutation writes exactly one outbox row; a rolled-back mutation writes none.
- All stored times are UTC: a test with household zone `Pacific/Auckland` reads back the same instants.
- `make check-scope PKG=services` passes.

## Out of scope

Care entries, readings, the care cycle, health, notes, tasks, undo, claims and snooze (T14); windows, guards and advice (the engine); conversations, analyses, species profiles (the AI package); light and weather data; any Telegram or web code.

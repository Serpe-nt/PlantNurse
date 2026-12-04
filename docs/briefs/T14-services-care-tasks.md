# T14 — Services II: care entries, readings and the care cycle, health, notes, tasks, undo, claims, snooze

Track: core · Agent: dev-core · Order: 2 · Needs merged: T10 · Builds against fakes of: engine guard

## Goal

The second half of the service layer: everything that records what happened to a plant and everything that tracks what is still to do. Care entries and readings with both times and attribution, the care cycle exactly as the settled rules define it, health records, notes, and task occurrences with completion, bulk, undo, claims, snooze and reconciliation. Services do not decide care. Whether a completion is still allowed is answered by a guard the engine supplies through a protocol; you call it, you do not implement it.

## You own

- `services/care_tasks/**`, including `services/care_tasks/__init__.py` with `register(container)`
- `tests/services/care_tasks/**`, including `tests/services/care_tasks/__init__.py` and `tests/services/care_tasks/conftest.py`

Everything else under `services/` and `tests/services/` is T10's: import from `services/common/` (actor checks, unit of work, plant-row helpers, lifecycle hooks) and call the Inventory and Photos protocols, but never edit those files. T10's `services/__init__.py` finds your sub-package and calls your `register(container)`. If you need a change in T10's files, ask under "Requests" in your report.

Tables you read and write: `care_events`, `soil_readings`, `environment_events`, `growth_entries`, `health_log`, `symptoms`, `diagnoses`, `notes`, `task_occurrences`. Plant rows change only through T10's plant-row helpers. Never read or write another package's table with SQL. You do not edit `app.py`, `config.py`, `db/**`, `domain/**`, `tests/fakes/**`, `tests/contracts/**`, `tests/conftest.py` or `docs/contracts/**`; if a column is missing, use the `package_state` store and say so under "Requests" in your report.

## Read first

`CLAUDE.md`; `docs/contracts/services.md` (Care, Health, Notes, Tasks, the Actor rule, the role matrix), `care-rules.md` (care cycle, readings, task occurrences, undo, snooze, claims), `domain.md`, `events.md` (reading recorded, care logged, voided, occurrence resolved, claim expired, status changed, diagnosis recorded), `engine.md` (only the completion-guard protocol you call), `config.md`. T10's `services/common/` code. Use the canonical sample household from `tests/fakes/`.

## Build

### Rules

- Every mutating method takes an `Actor` and uses T10's actor checks. Helpers may log care, record readings, record symptoms, growth and notes, and complete, claim and snooze tasks. The admin may also change status and void any entry or reading at any time. The **system actor** may create, re-date, supersede and cancel task occurrences, store diagnoses, record environment events and record a status worsening from a diagnosis; it may never log care or record a reading.
- Every committed change writes exactly one event through T10's unit of work; a rolled-back change writes none.
- Time comes from the injected clock; everything is stored in UTC.

### 1. Care entries

Watering (optional amount in ml), feeding (full or half strength), misting, rotating, leaf cleaning, repotting, pest check (nothing found or found something), reservoir refill, water change, flush. Each stores happened-at (defaults to now; may be earlier; never more than 5 minutes in the future), recorded-at (the clock), an approximate flag, origin (app, task, bulk, intake), the member who observed or acted (defaults to the actor), the occurrence it completed (if any), a batch ID (bulk only), and void fields (voided-at, voided-by, reason).

**Intake watering.** A last watering reported at intake is an approximate care entry with origin "intake", attributed to the reporting member. It seeds the estimator and is shown as reported, but it starts no care cycle, resolves and reconciles no task, and is not counted as care done in the app. "I don't know" stores nothing.

### 2. Readings

The same two times, attribution, origin, task link and void fields, plus check kind, level and a ready-to-water flag that you compute when storing:

| Check kind | Levels (in order) | Ready to water when |
|---|---|---|
| Soil, top 2 cm (moisture-loving) | dry · still moist · wet | dry |
| Soil, a finger deep (average) | dry · moist · wet | dry |
| Soil, whole pot (drought-tolerant) | dry through · moist below · wet | dry through |
| Bark | light and silvery · still heavy or green · wet | light and silvery |
| Reservoir | empty · low · fine | empty or low |

- The caller passes the check kind (the bot gets it from the care advisor). Refuse a kind that does not fit the plant's medium: soil and unknown take the three soil kinds; bark takes bark; clay pebbles take reservoir; water culture takes no readings at all.
- A meter value 1–10 may be given instead of a level for soil kinds only; store it raw and map 1–3 to the first level, 4–7 to the second, 8–10 to the third (starting value).
- There is no bulk API for readings: each reading is its own call for its own plant.
- A not-ready or wet reading releases any claim on the plant's watering occurrence.

### 3. Care cycle

Exactly as `care-rules.md`:

- A non-voided watering with origin app, task or bulk starts a cycle. Intake waterings and inferred rain never do.
- The current cycle is the one started by the latest such watering, ordered by happened-at.
- A reading belongs to the current cycle only if its happened-at is after the watering's happened-at **and** its recorded-at is after the watering's recorded-at. A ready reading at 12:30 and a watering entered at 21:00 dated 08:00: the reading is not in that cycle.
- The current reading is the latest non-voided reading in the cycle, ordered by happened-at. For a plant with no cycle yet, it is the plant's latest non-voided reading.
- `care_cycle(plant)` returns the starting watering (or none), the current reading (or none), and the cycle's readings in happened-at order. Give a history query of non-voided waterings and readings per cycle for the estimator.
- **Care-state revision** (through T10's helper) increases on every care entry, reading, void and task resolution (done, cancelled, superseded, and reopening by undo), and on nothing else. Snoozes and claims do not change it.

### 4. Reconciliation

In the same transaction as the entry: care logged outside a task resolves the plant's open or snoozed occurrences of the matching kind; a watering also resolves any open check for that plant; a reading resolves the plant's open check. Each resolved occurrence records the entry that resolved it and the member. Logging real care is never refused because of advice; only roles can refuse it.

### 5. Environment events

Inferred events such as measured rain on an exposed pot, recorded by the system actor. They are never readings, never start a cycle, and are not returned by any reading or cycle query.

### 6. Health, growth, notes

- **Status** (the levels in `domain.md`): changed by the admin with a reason and source, through T10's `set_plant_status`, logged in `health_log`; the system actor may record a worsening from a diagnosis, never an improvement. One status-changed event carries old and new status. Query the status history over a period, including the date of the last improvement.
- **Symptoms:** kind (yellowing, brown tips, drooping, soft stem, leaf drop, spots, pests, stretched growth, other), note, both times and member; closed by "symptom gone" with both times and member.
- **Growth entries:** new growth, optionally a height, with both times and member.
- **Diagnoses:** stored by the system actor with ranked causes, typed actions, issue key, optional pest type, standing risks noticed, a follow-up (due date and observation to collect) and the analysis reference; one diagnosis-recorded event.
- **Photo-comparison outcomes:** the AI package records every comparison result other than inconclusive (better, same, worse) through Health, as the system actor, with the two attachment IDs and the time; an inconclusive result is refused. The care package reads them from here.
- **Notes:** text up to 2,000 characters, on one plant, with member and both times.
- **Fact updates from chat.** A fact update proposed in plant chat and confirmed by a member is applied through the protocol that owns the fact. Yours: a repot date is a repotting care entry with that happened-at (approximate when the member gave no exact day); a new symptom is a symptom record. Each takes the confirming member as the actor and needs no extra method.

### 7. Tasks

- An occurrence has identity, kind, plant, origin (decision, ready reading, recurrence, calibration, first check, diagnosis follow-up, rescue checkpoint, risk fix, pest protocol, seasonal advice, photo request, intake question), window (earliest and latest day), the original latest day (never changed by a snooze), state (open, snoozed, done, cancelled, superseded), snoozed-until, completed-by, claim, batch, predecessor and, for follow-ups, the issue key.
- **Create** with an idempotency key: the same key returns the existing occurrence. The caller supplies the window; you do not compute windows. Creating a diagnosis follow-up supersedes the plant's open follow-ups with the same issue key, and only those. Follow-ups are created automatically when a diagnosis with a follow-up is stored (T35 does this); nothing waits for a member to accept one.
- **Cancel from the card:** a member (helper or admin) may cancel an open diagnosis follow-up, with an optional reason; it becomes cancelled, records who, and resolves nothing else.
- **Re-date, supersede, cancel:** system-actor operations used by the engine and the care package.
- **Complete** takes the occurrence, the actor, the care-state revision the caller saw, and the response. It calls the injected completion guard, which answers one of three:
  - fine: write exactly one record of the kind the task asks for (a care entry for care tasks, a reading for checks, a growth entry or symptom closure for follow-ups, a photo attachment link for a photo request, an acknowledgement for an alert), linked to the occurrence, and mark it done, all in one transaction;
  - already resolved: refuse, returning who resolved it and when;
  - advice changed: refuse, returning the guard's evidence; the occurrence stays open.
  The caller then offers "I watered it too" or "I already watered it", which go through ordinary care logging and are never refused. Resolution is checked again inside the transaction, so two members completing the same occurrence at once produce one record and one refusal.
- **Bulk** completes a list of watering occurrences only, re-checking each with the guard at that moment; eligible ones become waterings with one shared batch ID attributed to the actor; the others are returned with their reason; an item of any other kind is skipped with reason `not_watering` (`services.md` Tasks rule 5).
- **Undo** works within 10 minutes of recorded-at, by the member who recorded it or the admin, for a care entry, a reading or a whole bulk batch. It voids the record (kept as voided history), reopens the occurrence it completed with its original window (shown as overdue if that window has passed), reopens occurrences it resolved by reconciliation, cancels every open occurrence whose predecessor is a reopened occurrence, increases the care-state revision, and writes one voided event. A second undo changes nothing and says so. The admin may void any entry or reading at any time with the same effects.
- **Snooze** takes the new date and a limit from the caller (the engine's `snooze_limit`: the latest date allowed, or none when snooze is not offered). It refuses when the limit is none or the date is past it. It moves the same occurrence (state snoozed, snoozed-until set), keeps the original latest day, releases any claim, and never creates a second occurrence.
- **Claim** (watering occurrences only) records member and time with an expiry passed by the caller (default 2 hours). States: active, expired-unconfirmed (after expiry, until the claimant answers), released. Released by the claimant, by any completion or snooze, by a not-ready or wet reading on the plant, and by the claimant's removal. `expire_claims(now)` moves every active claim past its expiry to expired-unconfirmed and writes one claim-expired event per claim; running it twice changes nothing more. A claim never records care.
- Queries: open occurrences for a plant or the household, by state; an occurrence with its claim and resolver; the occurrences of a batch.

### 8. Lifecycle hooks, registration, conformance

`register(container)` builds the Care, Health, Notes and Tasks services with the injected completion guard and registers your hooks with T10's registry:

- plant archived: cancel all its open and snoozed occurrences;
- plant purged: delete its rows in your nine tables;
- member removed: release every claim the member holds.

Wire the conformance suites from `tests/contracts/` for Care, Health, Notes and Tasks against your real implementations from `tests/services/care_tasks/`. List every starting value you used in your report.

## Acceptance criteria

- The conformance suites for Care, Health, Notes and Tasks pass against the real implementations, run from `tests/services/care_tasks/`.
- Role matrix: a table-driven test calls every mutating method you own as admin, helper, stranger and system actor. The system actor cannot log a watering or record a reading; a helper cannot change status or void another member's entry after 10 minutes.
- Intake: an intake watering "about a week ago" is stored approximate with origin intake and the reporting member, starts no cycle, resolves no open check, and is excluded from care-done counts.
- Readings: each of the five check kinds stores the right ready flag for each of its three levels (fifteen cases). A bark kind on a soil plant is refused; any reading on a water-culture plant is refused; meter values 2, 5 and 9 on a soil plant map to the first, second and third level.
- Care cycle, as a table-driven test: ready then watered: no current reading; ready then not-ready: current is not-ready; a reading dated earlier but recorded later is ordered by happened-at; a voided watering starts no cycle; an inferred rain event starts no cycle and is not returned as a reading; ready reading at 12:30, then a watering entered at 21:00 dated 08:00: no current reading; a plant with no cycle and two readings returns the later as current.
- Care-state revision rises by exactly one on each care entry, reading, void and task resolution, and does not change on a snooze or a claim.
- Reconciliation: a watering logged outside any task resolves the plant's open watering occurrence and its open check with that entry, and leaves its open rotation open; a reading resolves the plant's open check.
- Completion: completing twice writes one record; two concurrent completions write one record and one already-resolved refusal naming the first member; a guard fake answering "advice changed" leaves the occurrence open and writes nothing; a failure injected after the care-entry insert leaves neither the entry nor the state change; completing a check writes a reading and no care entry.
- Undo: within 10 minutes it voids the entry, reopens its occurrence with the original window (overdue when that window has passed), and cancels an open successor whose predecessor is that occurrence; at 10 min 01 s it is refused; a second undo changes nothing; undo of a reading voids it and reopens the check it completed; undo of a bulk batch of three waterings voids all three and reopens all three; the admin can void a three-day-old reading.
- Snooze: with limit none it is refused; past the limit, refused; snoozing until Friday then reading on Thursday in a new process shows one occurrence due Friday with its original latest day unchanged; snoozing releases a claim.
- Claims: visible with the claimant's name; no care recorded; `expire_claims` at 2 h 01 min moves it to expired-unconfirmed and writes one event, a second run writes none; a not-ready reading releases it; completion by another member releases it; the member-removed hook releases it.
- Bulk: three waterings where the guard fake reports one as already resolved record two waterings with one batch ID and return the third with its reason; a rotation in the list is skipped with reason `not_watering`.
- Follow-ups: a new follow-up with issue key "overwatering" supersedes the open "overwatering" follow-up and leaves an open "spider-mites" follow-up open.
- Hooks: archiving a plant through T10's Inventory cancels all its open occurrences and restore reopens none; purging deletes its rows in all nine tables; removing a member releases their claims.
- A helper cancels an open diagnosis follow-up: its state is cancelled with the helper recorded, and the care-state revision rises once.
- Photo comparisons: "better" and "worse" recorded by the system actor are returned for the plant in time order; "inconclusive" is refused; a helper cannot record one.
- Fact updates: a confirmed repot "about two weeks ago" is stored as an approximate repotting entry by the confirming member; a confirmed new symptom is an open symptom record.
- Health: a status worsening by the system actor is accepted and an improvement by it is refused; each change writes one event with old and new status; a symptom is recorded and closed with both times.
- Events: each committed mutation writes exactly one outbox row; a rolled-back mutation writes none.
- All stored times are UTC, shown with household zone `Pacific/Auckland`.
- `make check-scope PKG=services` passes.

## Out of scope

People, household, inventory, photos, message map and purge orchestration (T10); windows, snooze limits, guards and advice (the engine); deciding when to message anyone; conversations and analyses (the AI package).

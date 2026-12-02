# T35 — Care windows and occurrences

Track: core · Agent: dev-core · Order: 4 · Needs merged: T30 · Builds against fakes of: care advisor

## Goal

Turn decisions, readings and recurring chores into dated task occurrences, each with the window the settled rules give it: the earliest and latest acceptable day. Plants in trouble get zero-width windows for their waterings and checks, but their next check comes from the drying forecast, never daily. Also calibration checks, chore recurrence, snooze limits and the Upcoming query. You decide what is due and when; T37, which runs after you, decides which days produce a message.

## You own

- `engine/care_windows/**`, including `engine/care_windows/__init__.py` with `register(container)` and `engine/care_windows/constants.py`
- `tests/engine/care_windows/**`, including `tests/engine/care_windows/__init__.py` and `tests/engine/care_windows/conftest.py`

T30's `engine/__init__.py` finds your sub-package and calls your `register(container)`. You edit no other file under `engine/` or `tests/engine/`; T37 will own `engine/nudge_planning/**`. You own no tables: occurrences live in the Tasks service (T14), decisions in T30's store; small private state (for example the calibration-day ledger) goes in the `package_state` store. You do not edit `app.py`, `config.py`, `db/**`, `domain/**`, `tests/fakes/**`, `tests/contracts/**`, `tests/conftest.py` or `docs/contracts/**`.

## Read first

`CLAUDE.md`; `docs/contracts/care-rules.md` (the only home of the window table; reproduced below), `engine.md` (`window_for`, `snooze_limit`, `next_check_in_days`, Upcoming, `guarded_advice`, the decision store, the evaluation state), `app.md` (`register(container)`, sub-module discovery, the job registry), `services.md` (Tasks, Care, Inventory), `care-advisor.md`, `events.md`, `domain.md`, `config.md`. T30's code for the estimator and evaluation state.

## Build

All numbers live in `engine/care_windows/constants.py` with a one-line note each. Values marked "starting value" are not in the owner's defaults: mark them so in the module and list every one in your report.

### 1. Windows

`window_for(kind, origin, plant, due_day)` returns the earliest and latest day. Rows are applied in this order; the first that matches wins:

| Item | Window around its due day |
|---|---|
| Follow-up, rescue checkpoint, any pest-protocol item (isolate, treatment round, neighbour or clean inspection) | The due day, or one day late |
| Watering or check for a stressed or critical plant | The due day only |
| Watering, healthy drought-tolerant plant | Never early; late by up to the larger of 3 days or 20% of the estimated interval, rounded half up |
| Watering, healthy average plant | 1 day early to 1 day late |
| Watering, healthy moisture-loving plant | 1 day early, never late |
| Reservoir check, water change | 1 day early to 1 day late |
| Calibration check | The due day, or one day late (starting value) |
| First check of a new plant | Due the day after the plant was created, or one day late (starting value) |
| Rotate ±7 days; clean leaves ±7; feed −3/+7; pest check (including the new-plant pest watch) ±5; repot check ±14; intake question 0/+14 | As listed, for every plant, stressed or not |
| Mist, humidity care ±3; risk fix, seasonal advice, photo request 0/+6 | Starting values |

The zero-width row applies to waterings and checks only; reservoir checks and water changes keep their own row, and chores of a plant in trouble keep their ordinary wide windows. A must-do watering opened by a ready reading always has the window today to today (section 2). A plant with unknown class uses the average row; bark plants use their class's watering row. `window_for` is the engine-protocol entry the care package (T34) uses for occurrences it creates.

### 2. Occurrences from decisions and readings

- **From decisions** (subscriber on T30's decision-stored event): create or re-date the plant's watering or check occurrence from the decision with `window_for`; supersede one that no longer applies. Watering and check occurrences come only from decisions, with the one exception below.
- **A ready reading opens a must-do watering for today.** On a reading-recorded event with the ready flag, if `guarded_advice` now allows watering, create the plant's watering occurrence with origin `ready_reading` and the window today to today, superseding any open decision watering for the plant. If that reading is voided while the occurrence is open, cancel it.
- **Troubled plants after a not-ready or wet reading** (stressed, critical, new or calibrating): the next check is due today + min(4, `next_check_in_days`): at least one day later after a not-ready reading and at least two after a wet one, usually two to four, never daily. Soil does not dry overnight, and daily asking teaches people to ignore the bot. A healthy plant's watering is re-dated to today + `next_check_in_days` after "Not yet".
- **Calibration:** during a plant's first three cycles, one extra check per cycle, due at 60% of the estimated interval (starting value). At most five calibration checks may be due on one day across the household; the excess moves to the next day with room, in stable order by plant ID.
- **New plants:** the first watering-related item is a first check (origin first check), whatever an intake watering says.
- **Diagnosis follow-ups:** on a diagnosis-recorded event with a follow-up, create the follow-up occurrence automatically; nothing waits for a member to accept it (a member may cancel it from the card through the Tasks service). The Tasks service supersedes open follow-ups with the same issue key only.

### 3. Chore recurrence

Rotate, clean leaves, feed, mist (only where the species profile says misting helps), humidity care (heating season only), pest check and repot check. Starting intervals: rotate 14 days, clean leaves 30, feed 14 (only in the species' feeding months and never while the feed guard holds), mist 7, humidity care 7, pest check 30, repot check 365. Species facts come from T30's evaluation state.

- The first occurrence of each is created when the plant first has a species class, due at a day offset of (plant ID mod interval), so the chores of many plants do not fall on one day.
- The next occurrence is created when the previous one is resolved, counted from when the care happened, with a predecessor link. Undoing that completion cancels it (the Tasks service does this through the predecessor link).
- Idempotency keys make the generator safe to run twice.

### 4. Snooze limits

`snooze_limit(occurrence)` returns the latest date a snooze may reach, or none when snooze is not offered. Not offered for stressed or critical plants, follow-ups, rescue checkpoints or any pest-protocol item. Elsewhere: the latest day + an allowance by the plant's watering class: drought-tolerant 3 days, average 1, moisture-loving 0 (unknown class: average). Snooze moves an item to tomorrow and is offered only when tomorrow is within the limit. The bot passes the limit to the Tasks service. Snoozing never changes the original latest day, from which escalation counts.

### 5. Upcoming

`upcoming(from_date, days=14)` returns the next care day and, per plant, its next expected action and date. It applies the care-day rule to the open occurrences over those days: a day is a care day when an open item reaches its latest day or is overdue, or when it is a household preferred care day and something is inside its window; an item snoozed until a date counts from that date; a preferred care day never pulls a drought-tolerant watering before its due day. Put this rule in one pure function, `care_days(occurrences, preferred_days, from_date, days)`, which T37 uses as well. Used by Today and the Mini App.

### 6. Registration and conformance

`register(container)` adds your subscribers (decision stored, reading recorded, reading or entry voided, occurrence resolved, diagnosis recorded, plant created, species set) and a daily job that creates missing first chore occurrences. Wire the conformance suites from `tests/contracts/` for `window_for`, `snooze_limit` and Upcoming against your real implementations from `tests/engine/care_windows/`.

## Acceptance criteria

- The conformance suites for `window_for`, `snooze_limit` and Upcoming pass against the real implementations, run from `tests/engine/care_windows/`.
- Windows: a table-driven test covers every row, including a drought-tolerant plant with a 10-day interval (late by 3) and a 30-day interval (late by 6), a moisture-loving plant (−1/0), a stressed average plant's watering (0/0), a stressed plant's rotation (±7), a pest treatment round (0/+1), and the feed chore (−3/+7).
- Drying forecast: a critical plant with a wet reading on Monday gets its next check due no earlier than Wednesday; a not-ready reading gives at least the next day; no troubled plant ever gets two checks on consecutive days from repeated not-ready readings when `next_check_in_days` says 2.
- A diagnosis stored with a follow-up due Thursday creates one follow-up occurrence due Thursday (window to Friday) with no member action; replaying the event creates no second one.
- A stressed plant's reservoir check gets the reservoir row (−1/+1), not the zero-width row.
- A ready reading on a critical plant at 10:00 creates a watering occurrence with origin `ready_reading` and earliest and latest day today; voiding that reading at 10:05 cancels the occurrence; a ready reading that `guarded_advice` still holds (a wet reading 3 hours earlier) creates nothing.
- Calibration: eight plants calibrating at once never have more than five calibration checks due on one day; each plant gets exactly one extra check in each of its first three cycles and none afterwards.
- A new plant with an intake watering "a few days ago" gets a first check due the next day and no watering occurrence.
- Recurrence: completing a rotation that happened on 3 March creates the next one due 17 March with a predecessor link; undoing the completion cancels it; running the generator twice creates no duplicates; misting is never created for a species whose profile says misting does not help; no feed occurrence is created outside feeding months or for a critical plant.
- Snooze limits: none for a stressed plant, a follow-up and a treatment round; a healthy cactus watering with latest day Monday may be snoozed up to Thursday; a fern watering cannot be snoozed past its latest day; snooze is not offered on the latest day of a fern watering.
- Care days: twenty healthy plants with a fixture of due dates over a week produce exactly the care days the fixture asserts, fewer than the number of due dates; a preferred care day pulls in an average plant's watering one day early and does not pull a cactus watering due tomorrow; a chore alone is never a care day before its latest day.
- Upcoming returns the next care day and each plant's next action date for a fixture.
- `make check-scope PKG=engine` passes.

## Out of scope

Guards, the estimator, evaluation and the decision store (T30); which days produce messages, recipients, release, reminders, escalation, the nudge store (T37); standing risks and protocols (T34); rendering and sending (T40).

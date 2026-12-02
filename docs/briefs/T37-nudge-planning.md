# T37 — Nudge planning

Track: core · Agent: dev-core · Order: 5 (together with T34) · Needs merged: T35 · Builds against fakes of: nudge sink, care advisor

## Goal

Turn open occurrences into as few messages as possible: at most one care message per member per day, sent only on a day when something reaches the end of its window, with plants in trouble as a section of it. Also the evening reminder, escalation to urgent alerts, the quiet-week note, the claim question, the admin notice when nobody can be told, release times and quiet hours, recipients by switch, and the nudge store the bot delivers from. Planning decides what to send and when; the bot (T40) renders and sends through the nudge sink.

## You own

- `engine/nudge_planning/**`, including `engine/nudge_planning/__init__.py` with `register(container)` and `engine/nudge_planning/constants.py`
- `tests/engine/nudge_planning/**`, including `tests/engine/nudge_planning/__init__.py` and `tests/engine/nudge_planning/conftest.py`

T30's `engine/__init__.py` finds your sub-package and calls your `register(container)`. You edit no other file under `engine/` or `tests/engine/`. T34 runs at the same time in `care/`; you share no files.

You own these tables and no others: `nudges` (one per logical message), `nudge_pages` (per recipient per page: chat, message ID, items), `deliveries` (per recipient: pending, sent, uncertain, failed, skipped). Read everything else through protocols: services and T30/T35's engine (real), the care advisor and the nudge sink (fakes). You do not edit `app.py`, `config.py`, `db/**`, `domain/**`, `tests/fakes/**`, `tests/contracts/**`, `tests/conftest.py` or `docs/contracts/**`.

## Read first

`CLAUDE.md`; `docs/contracts/nudges.md` (nudge kinds and switches, recipients, the nudge store and sink protocols, the urgent-alert and admin-notice entry points), `care-rules.md`, `engine.md` (Upcoming, `guarded_advice`, the evaluation-completed event), `app.md` (`register(container)`, sub-module discovery, the job registry), `services.md` (Users switches and eligibility, Household settings, Tasks including `expire_claims`), `care-advisor.md` (the monthly report's ready and announced flags), `events.md`, `domain.md`, `config.md`. T35's `care_days` function.

## Build

All numbers live in `engine/nudge_planning/constants.py` with a one-line note each. Values marked "starting value" are not in the owner's defaults: mark them so in the module and list every one in your report.

### 1. Care days and the care message

- **Rule** (use T35's `care_days`): a day is a care day when at least one open item has reached its latest day or is overdue, or when it is a preferred care day and something is inside its window. On a care day each member with care messages on gets one care message holding every open item whose window includes today. On any other day nobody gets one.
- Waterings and checks of plants in trouble have zero-width windows, so they make a care day by themselves and appear as a section of that day's message, never as a separate ping.
- **At most one care message per member per day.** Items that become due after that day's care message was released go into the evening reminder if they are must-do, and otherwise wait for the next care day. If no care message has been released yet that day, a must-do item arising before the cut-off (for example a watering opened by a ready reading) produces that day's single care message.
- **Content** (data only; T40 renders): the date; the items grouped by room in a stable order, each with its occurrence ID; check items for plants still waiting for their first check summarised per room as a soil-walk link when the message holds more than five of them (starting value); one "monthly health report ready" line when the care advisor says a report is ready and not yet announced, marked announced through the care advisor on release. The report line never makes a care day and is never a message of its own.
- **Prerequisite.** A care message for a date is planned only after T30's evaluation-completed event for that date. Urgent alerts never wait for it.

### 2. Release, cut-off, quiet hours

- Care messages are released at the care-round time (default 08:00), or at once when planning completes after that time (catching up after downtime), and never after the routine cut-off (default 20:00). A care message not released by the cut-off is cancelled with its deliveries skipped (reason "cut-off"); its items stay open and go out the next morning.
- Quiet hours default to 22:00–07:00. Nothing routine is released inside them. A frost alert goes out at once, whatever the hour; every other urgent alert waits until quiet hours end. Urgent alerts and admin notices ignore the routine cut-off.
- The care-round time cannot lie inside quiet hours: the Household service refuses such a value. If a stored value is inside quiet hours anyway, release at the end of quiet hours and log a warning.
- A release job (every scheduler tick) hands due pending deliveries to the nudge sink after re-checking eligibility; an ineligible recipient's delivery becomes skipped. An uncertain delivery is handed over once more and then left uncertain.

### 3. Evening reminder and escalation

- **Evening reminder** at the reminder time (default 19:00): to each member with care messages on, listing only must-do items (at or past their latest day) still open, claimed ones included. Not sent to a member whose care message was released less than three hours earlier. At most one per member per day.
- **Escalation.** Open must-do items carry into the next morning's care message. For a stressed or critical plant, an item still open two days past its original latest day becomes one urgent alert, once per occurrence. Snoozes never move the original latest day.

### 4. Other nudges

- **Urgent alerts:** frost within 12 hours (raised by the weather package), an overdue stressed or critical plant (section 3), pests found next to other plants (raised by the care package). Other packages raise them through the urgent-alert entry point in `nudges.md`, which you implement; it is idempotent per alert key. Recipients: members with urgent alerts on.
- **Quiet-week note:** a member who has received no message of any kind for seven consecutive local days, with care messages on and the household's quiet-week note on, gets one note at the care-round time on the eighth day, built from Upcoming: "All good. Next care day is likely Thursday (6 plants)." It is sent only if nothing is overdue; overdue items are never reported this way. One per silent stretch.
- **Claim question:** a job every tick runs the Tasks service's `expire_claims`; on each claim-expired event, a nudge of kind `claim_question` asks only the claimant "Did you water it?". It is under the care-messages switch and subject to quiet hours and the cut-off.
- **Admin notice, nobody to tell:** when a must-do item has had no eligible recipient for 48 hours (every member has care messages off, or none is eligible), the admin gets one admin notice for that item regardless of their own switches. Not repeated for that item until someone becomes eligible again.
- **Admin notices from other packages** (spend threshold crossed, system problems) arrive through the admin-notice entry point in `nudges.md` and are released at once outside quiet hours.
- **Switches:** care messages, evening reminders, quiet-week notes and claim questions use the care-messages switch; urgent alerts use the urgent-alerts switch; admin notices are always on. Eligibility is checked at planning and again at release.

### 5. Nudge store

Implement the nudge-store protocol in `nudges.md`. A nudge is one logical message: kind, local date, idempotency key, item occurrence IDs, release time. A delivery is one per recipient with state pending, sent, uncertain, failed or skipped, a reason, and a retry count (at most one retry from uncertain). Pages are recorded by the sink: per recipient per page, the chat, message ID and the occurrence IDs pinned to that page. Queries: due deliveries; every page showing an occurrence (for re-rendering all copies after a change); the page for a chat and message ID; nudges by date and kind; when a member last received any message. On a member-removed event, their pending deliveries become skipped.

### 6. Planning runs and safety

Planning is driven by outbox events (evaluation completed, occurrence created, re-dated or resolved, reading or entry voided, member removed, settings changed, alert raised, claim expired) and by the release, reminder and claim jobs. Every nudge and delivery has an idempotency key built from kind, local date and scope, so running planning twice for the same event creates nothing new. Wire the conformance suites from `tests/contracts/` for the nudge store and the urgent-alert and admin-notice entry points against your real implementations from `tests/engine/nudge_planning/`.

## Acceptance criteria

- The conformance suites for the nudge store and the two entry points pass against the real implementations, run from `tests/engine/nudge_planning/`.
- Care days: a day with nothing at its latest day produces no message; a preferred care day with items inside their windows produces one.
- Onboarding: 30 new plants, 5 of them critical, simulated for 14 days with readings answered from fixtures: no member ever gets more than one care message a day; the critical plants' checks appear as a section; the first care message summarises first checks as soil-walk links per room.
- A must-do watering opened at 15:00 on a day whose care message went out at 08:00 produces no second care message and appears in the 19:00 reminder; one opened at 15:00 on a day with no care message yet produces that day's single care message at once.
- Evening reminder: a care message released at 17:30 suppresses that day's 19:00 reminder; one released at 08:00 does not; a claimed must-do item still appears; with no must-do item open, no reminder.
- Escalation: a critical plant's check with latest day Monday, still open on Wednesday morning, becomes one urgent alert and is not alerted again on Thursday; a healthy average plant's item does not escalate; for a plant that turns critical after its item was snoozed, escalation counts from the original latest day.
- Urgent alerts are planned and released while that date's evaluation has not completed; a frost alert raised at 23:00 is released at once; a pest-neighbour alert raised at 23:00 waits until 07:00; raising the same alert key twice creates one alert.
- One plant flagged failed by evaluation still appears with "check first", and the others' care message and a frost alert go out.
- Release: planning finishing at 11:30 after downtime releases the care message at once; a care message not released by 20:00 is cancelled with deliveries skipped and its items appear in the next morning's message; nothing routine is released in quiet hours; a stored care-round time of 23:00 releases at 07:00 with a logged warning.
- Quiet-week note: seven silent days with nothing overdue produce exactly one note on day eight; with the household setting off, none; with an item overdue, none.
- Nobody to tell: with every member's care messages off and a must-do item open, the admin gets exactly one admin notice after 48 hours and none at 47 hours.
- Claim question: a claim expiring at 14:00 creates one `claim_question` nudge for the claimant only; one expiring at 23:00 is released at 07:00; a claimant with care messages off gets none.
- Recipients: a member with care messages off gets no care message but gets an urgent alert; a member removed between planning and release gets a skipped delivery and nothing is handed to the sink for them.
- A simulated month for a healthy twenty-plant household yields between three and ten care days.
- The monthly report line appears in exactly one care message and never makes a care day.
- Store and idempotency: planning run twice for the same event creates one nudge and one delivery per recipient; an uncertain delivery is handed over once more and not again; the pages for an occurrence are found across two members' copies.
- `make check-scope PKG=engine` passes.

## Out of scope

Windows, occurrences, recurrence, snooze limits and Upcoming (T35); guards and evaluation (T30); rendering, paging and sending (T40 through the nudge sink); frost detection (the weather package); the health report itself (T34).

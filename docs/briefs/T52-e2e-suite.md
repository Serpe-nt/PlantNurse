# T52 — End-to-end suite I: care and nudges

Track: integration · Agent: dev-core · Order: 2 (together with T53) · Needs merged: every track task · Builds against fakes of: the Claude client only

## Goal

Prove over simulated weeks that the finished system gives the right care advice and sends the right messages, no more and no fewer: guards, windows, care days, readings by growing medium, mixed and bulk care messages, snooze, claims, escalation, timing, pests, health rules and failure isolation. This task runs on `main` under the Chief Lead after every track has finished. T53 runs at the same time on disjoint files and covers everything else. You do not fix other packages: a scenario blocked by a defect elsewhere is marked blocked and reported.

## You own

`tests/e2e/care_nudges/**` (scenarios, their helpers and their fixtures). T42's harness (`tests/e2e/harness.py`, `tests/e2e/conftest.py`, `tests/e2e/fixtures/**`, `tests/e2e/test_first_integration.py`) is read-only for you: if it lacks something, build a helper inside your folder on top of it, or request the change. T53 owns `tests/e2e/system/**`.

## Read first

`docs/contracts/care-rules.md`, `engine.md`, `nudges.md`, `care-advisor.md`, `services.md`, `light-weather.md`, `web-api.md`, `events.md`. Read only: `src/plantnurse/app.py`, `tests/e2e/harness.py`, `tests/e2e/test_first_integration.py`, `tests/fakes/household.py`, `tests/fakes/telegram.py`, `tests/fakes/claude_client.py`, `tests/conftest.py`.

## Build

### 1. Harness use

Use T42's harness. Every package is merged now, so every harness switch must be `real`; the suite fails at start if any is `fake`. Only the Claude client, the Telegram transport, recorded Open-Meteo responses and the clock are fakes. Add the fixtures you need under `tests/e2e/care_nudges/fixtures/`, in Open-Meteo's format with UTC timestamps: a frost forecast for Berlin, a rain week, and a December week.

### 2. Rules the scenarios check

Copied here so you need nothing else. If a contract states one differently, the contract wins; note it in the report.

**Readings by medium and class.**

| Growing medium and class | The check | Ready to water when |
|---|---|---|
| Soil, moisture-loving | Top 2 cm: dry · still moist · wet | Top 2 cm dry |
| Soil, average | A finger deep: dry · moist · wet | Dry at that depth |
| Soil, drought-tolerant | Whole pot: dry through · moist below · wet | Dry through |
| Bark | Light and silvery · still heavy or green · wet | Light and silvery |
| Clay pebbles with a reservoir | Reservoir: empty · low · fine | Empty or low |
| Water culture | Not checked; the task is a water change or top-up | — |

**Cycle and guards.** A watering logged in the app starts a care cycle. A last watering reported at intake is stored as an approximate care entry with origin "intake": it seeds the estimator, starts no cycle and does not count as care done in the app. Inferred rain starts none. A reading belongs to the current cycle only if it both happened and was recorded after the cycle's watering. The current reading is the latest non-voided reading in the cycle; for a plant with no cycle yet, it is the plant's latest non-voided reading. Stressed, critical, new (no cycle) and calibrating plants may be advised to water only with a current ready reading at most 24 h old; otherwise "check first", and every new plant's first watering-related action is a check. Healthy plants past calibration may be advised without a reading, but a not-ready reading in the last 24 h blocks it. A wet reading (or a "fine" reservoir) in the last 24 h blocks it for every plant. Never within 12 h of a logged watering. A ready reading that makes watering allowed opens a must-do watering for today. Logged care is always accepted, resolves the matching open task, and a logged watering also resolves any open check for that plant. Watering and check tasks come from decisions, except that must-do watering.

**Windows.**

| Item | Window around its due day |
|---|---|
| Watering, healthy drought-tolerant | Never early; late by up to the larger of 3 days or 20% of the interval |
| Watering, healthy average | 1 day early to 1 day late |
| Watering, healthy moisture-loving | 1 day early, never late |
| Watering or check for a stressed or critical plant (wins over the rows above) | The due day only; their chores keep the ordinary windows |
| Follow-up, rescue checkpoint, pest treatment round | The due day, or one day late |
| Reservoir check, water change | 1 day early to 1 day late |
| Chores | Rotate ±7 days; clean leaves ±7; feed −3/+7; pest check ±5; repot check ±14; intake question +14 |

A day is a care day when an item reaches its latest day or is overdue, or when it is a preferred care day and something is inside its window; a preferred care day never pulls a drought-tolerant watering before its due day. On a care day each member gets one care message holding every item whose window includes today; on other days nobody is messaged. After a not-ready or wet reading the next check comes from the drying forecast: at least one day later, usually two to four.

**Messages and timing.** Care message 08:00; evaluation 06:00; evening reminder 19:00, only for open must-do items and not within 3 h of a late care message; quiet hours 22:00–07:00; nothing routine after 20:00 (a message that misses it goes next morning); Settings refuses a care-message time inside quiet hours. Urgent alerts: frost within 12 h, an overdue critical plant, pests next to other plants; a frost alert goes out at once whatever the hour, other urgent alerts wait for the end of quiet hours. Urgent alert 2 days past the original latest day for a stressed or critical plant's must-do item. Admin notice after 48 h with a must-do item and no eligible recipient, regardless of the admin's own pause. Quiet-week note after 7 days with no message, and only if nothing is overdue; overdue items are never reported in it. Switches: care messages (care message, evening reminder, quiet-week note, which also has its own switch), urgent alerts; admin notices are always on.

**Tasks.** Snooze: to tomorrow; never past the latest day plus the allowance (drought-tolerant 3 days, average 1, moisture-loving none); never for stressed or critical plants, follow-ups or treatments; escalation always counts from the original latest day. Claim: "I'll water this" shows "Anna is on it" everywhere; it expires after 2 h, after which only the claimant is asked "Did you water it?" and others see "claimed, not confirmed"; a not-ready reading or the claimant's removal cancels it; claimed must-do items still appear in the evening reminder; a claim never records care. Calibration: 3 cycles, one extra check per cycle, at most 5 calibration checks on any day.

**Pests.** Spider mites 3 rounds 5–7 days apart; mealybug and scale 4 rounds 7–10 days; thrips 4 rounds 5–7 days; aphids 3 rounds 5–7 days; fungus gnats: dry top soil and traps, no spray series. Inspect every plant within 1 m, on the same shelf (both on a shelf preset, same room, within 2 m), or that shared the spot in the last two weeks. The protocol ends after two clean inspections, at about +7 and +21 days after the last round. A plant new to the home gets a two-week pest watch.

**Health.** A plant becoming critical gets one Opus rescue plan per episode; a stressed plant gets a staged plan from its diagnosis. A status upgrade needs positive evidence (new growth logged, or a photo comparison saying better) and two weeks without new symptoms, moves one level, and check-first stays for one more full cycle. Four weeks with no positive sign (eight in the dark months) triggers one Opus second opinion. No feeding for stressed, critical or dormant plants, except half-strength feeding when a diagnosis names a nutrient deficiency and the roots are sound, and the dilute nutrients a reservoir plant gets with every refill. Repotting is held back unless the cause is rot, pests, no drainage, a pot far too large, waterlogged soil or a severely root-bound plant. Standing risks include no drainage hole, pot far too large, chronically wet (wet at the due date in two consecutive cycles, soil only) and dries too fast (drooping reported before the due date, or a ready reading at an early check, twice). The monthly health report is a screen with a Home badge and one line in the next care message, never its own message.

### 3. Scenarios (`tests/e2e/care_nudges/test_<letter>_<name>.py`)

Each scenario uses the canonical household (or the subset it names) and asserts on the database and on the recorded Telegram traffic, not only on message text.

**B. Balcony frost and rain.** At 23:30 (inside quiet hours) the forecast drops to within 2 °C of the basil's minimum inside 12 h: one urgent alert per member with urgent alerts on, sent at once, and not repeated by the next evaluation. An overdue-critical urgent alert raised at 23:00 is held until 07:00. Measured rain (at least 2 mm in 24 h) on the exposed rosemary postpones its watering and asks for a check, without a reading, a watering or a new cycle; the sheltered pelargonium is unaffected.

**C. AI outage during evaluation.** The fake client is unavailable at 06:00: every plant gets a fallback decision that passes the guards, the care message is correct, and the next day's evaluation uses the AI again.

**D. Restart at 11:30 after a missed 06:00.** Evaluation and the care message each happen exactly once that day.

**I. Message volume (C8, C12; release item 10).**
- A healthy 20-plant household over a simulated month: between 3 and 10 care days; no message on a day when nothing reached its latest day.
- Seven silent days with nothing overdue produce exactly one quiet-week note. With an item overdue, no quiet-week note is sent at all, and the overdue item is handled by the evening reminder and escalation instead.
- Onboarding 30 plants with five critical: at most one care message per member per day across the first 21 days (urgent alerts counted separately and listed); at most 5 calibration checks asked on any day; the first care message after onboarding links to the soil walk instead of listing 30 checks.
- A critical plant whose reading is wet is not asked again the next day.
- Both members pause care messages; a must-do item has no eligible recipient for 48 h: the admin gets one admin notice.

**J. A mixed care message (C9, C21).** One message holding a watering, a check, a rotation and a pest check, answered partly in Telegram and partly in the Mini App: the exact care entry kinds and counts. A ready reading on the critical calathea opens one must-do watering for today. A watering logged outside the task resolves that plant's open check. "Mark N waterings done" after Anna handled one item: the preview lists the plants, each is re-checked at confirmation, the handled one is skipped, the rest recorded, the rotation stays open.

**K. New plants (C23).** An unknown indoor plant with no watering on record: its first action is a check. A plant whose intake says "about a week ago": one approximate entry with origin `intake`, no cycle, and its first action is still a check; its only reading so far counts as current. The plant's estimator due date moves with the reported date.

**M. Pests (C13).** A spider-mite diagnosis on the fern: isolation advice; 3 treatment rounds 5–7 days apart, each due on its day or one day late; inspections for every plant within 1 m, on the same shelf, or that shared the spot in the last two weeks (including one now in another room); rounds travel in care messages; the protocol ends only after two clean inspections at about +7 and +21 days. A plant new to the home gets a two-week pest watch. Pests found next to other plants raise an urgent alert.

**P. Evaluation order.** Settings refuses a care-message time earlier than the evaluation time (`Refused("evaluation_not_before_care_round")`, `services.md` Household rule 2). A crash half-way through evaluation: no care message goes out before every plant has a current decision or a failure default. A configured time that does not exist on the spring clock-change day runs at the next valid minute; one that occurs twice in autumn runs once, at its first occurrence.

**S. Growing media and guards (C1–C5; release item 11).** The reservoir pothos is never blocked by a "fine" reading as too wet, never gets a chronically-wet risk, and gets refill tasks. The water-culture tradescantia gets water changes and no checks. The orchid's check asks for pot weight and root colour and its watering is a soak. The fern's check says "top 2 cm" and it is watered when the top 2 cm is dry. The sansevieria's check is "whole pot", and a preferred care day never pulls its watering before its due day (C3). A healthy average plant answered "still moist" is not advised to water and its task is re-dated from the estimator; "still moist" and "wet" are stored as different levels. For the critical calathea, a ready reading at 12:30 followed by a watering entered at 21:00 dated 08:00 leaves no current reading, so watering is not advised (C4). A stressed plant's watering has a zero-width window while its rotation keeps ±7 days.

**T. Snooze, claims and escalation (C7, C14).** Snooze is not offered for the critical calathea or for a follow-up; a healthy average watering may be snoozed to one day past its latest day and no further. A stressed plant's must-do item still open two days past its original latest day becomes an urgent alert, counted from the original day. Anna claims a watering: "Anna is on it" in both chats; at expiry a claim-expired event fires, only Anna is asked "Did you water it?", and Alex sees "claimed, not confirmed"; a not-ready reading cancels a claim; claimed must-do items appear in the evening reminder; no claim creates a care entry.

**U. Timing (C22).** Settings refuses a care-message time of 22:30. A late care message at 17:30 is not followed by an evening reminder at 19:00. A planned message that misses 20:00 goes out the next morning.

**V. Failure isolation (C11; release item 12).** One plant raises an error in code during evaluation: it gets a guarded "check first" default flagged as failed, the others' care message goes out, and a frost alert for the balcony goes out without waiting for evaluation. A plant added after planning gets an on-demand evaluation.

**W. Health rules (C16–C20, C23).** The calathea becoming critical gets exactly one rescue plan for the episode; the stressed fern gets a staged plan. A status upgrade without positive evidence is refused; with new growth and two clean weeks it moves one level and check-first stays one more cycle. Four weeks with no positive sign triggers exactly one second opinion; in December it takes eight. A nutrient-deficiency diagnosis with sound roots allows half-strength feeding on a stressed plant. The calathea's no-drainage risk and the aloe's oversized pot each allow repot advice. The aloe's oversized pot opens "pot far too large"; two early ready checks open "dries too fast". A new diagnosis supersedes only follow-ups for the same issue key. The monthly health report appears as a screen with a Home badge and one line in the next care message, never as its own message.

## Acceptance criteria

- `make check-scope PKG=e2e` passes. Your scenarios pass three runs in a row with identical recorded traffic and finish in under 2 minutes together.
- Every scenario B, C, D, I, J, K, M, P, S, T, U, V, W exists and either passes or is marked `xfail(strict=True)` with a reason naming the defect and its owning package. The report lists every blocked scenario with the defect, the failing assertion and the owning track, so the Chief can file requests.
- The specific numbers hold: 3–10 care days for the healthy month; at most one care message per member per day during onboarding; at most 5 calibration checks a day; exactly one quiet-week note in the silent week and none while something is overdue; exactly one frost alert per member, sent inside quiet hours; the held urgent alert sent at 07:00.
- No scenario opens a socket; no Telegram call goes to a non-private chat.
- No file outside `tests/e2e/care_nudges/` is changed.

## Out of scope

Scenarios A, E, F, G, H, L, N, O, Q, R, X, Y, Z, the demo seed and `docs/ACCEPTANCE.md` (T53). Changes to T42's harness, `tests/fakes/`, `tests/contracts/`, `tests/conftest.py` or any `src/` package: request them. Live API tests.

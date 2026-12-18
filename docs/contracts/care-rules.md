# Care rules (settled)

These rules are settled. Implement them as written; do not reinterpret. Numbers come from `plantnurse.config.DEFAULTS` (`config.md`) where named there, otherwise from the owning package's constants module as stated. Times are compared as UTC instants; days are household-local dates.

Who implements what: services (T14) the cycle, records, undo, snooze, claims (§2, §3, §9); engine (T30) the guards, `guarded_advice`, `can_complete`, the estimator (§4, §5); engine (T35) windows, occurrences, calibration, recurrence, snooze limits, care days (§6, §7, §10); engine (T37) release, reminders, escalation (§7); care (T34) the health rules (§11). The fakes (T03) enforce the same rules.

## 1. Readings by growing medium and class

The check asks about the depth that matters, in words that fit the plant, and stores the level and its meaning.

| Medium and class | Check kind | Question (short) | Levels, in button order, with meaning |
|---|---|---|---|
| Soil or unknown medium, moisture-loving (ferns, calathea) | `top_2cm` | Top 2 cm | `dry` ready · `still_moist` not_ready · `wet` veto |
| Soil or unknown medium, average or unknown class | `finger_depth` | A finger deep (top third) | `dry` ready · `moist` not_ready · `wet` veto |
| Soil or unknown medium, drought-tolerant (succulents, cacti, sansevieria) | `whole_pot` | Whole pot, by skewer to the bottom or by lifting | `dry_through` ready · `moist_below` not_ready · `wet` veto |
| Bark (orchids) | `bark_weight` | Pot weight and root colour | `light_silvery` ready · `heavy_or_green` not_ready · `wet` veto |
| Clay pebbles with a reservoir | `reservoir` | Reservoir level | `empty` ready · `low` ready · `fine` veto |
| Water culture | none | not checked; its task is a water change on an interval | — |

1. A reading's check kind must belong to the plant's medium (soil and unknown: the three soil kinds; bark: `bark_weight`; clay pebbles: `reservoir`; water culture: none). The level must belong to the check kind.
2. A meter number (1–10, soil kinds only) maps to the dry / middle / wet level of that kind: 1–3, 4–7, 8–10 (starting values).
3. "Ready" means meaning `ready`. "Not ready" means `not_ready`. "Veto" means `veto` (wet soil or bark; a "fine" reservoir).
4. For a reservoir, `fine` blocks a refill for 24 hours like a veto, but it is never "too wet": it never opens the chronically-wet risk and never counts as overwatering evidence.

## 2. The care cycle

1. Every care entry and reading records when it happened (`happened_at`) and when it was entered (`recorded_at`), its origin, and the member who acted or observed.
2. **Cycle-starting watering:** a non-voided, non-approximate care entry of kind `water`, `refill` or `water_change` with origin `app`, `task` or `bulk`. An intake watering (origin `intake`) starts no cycle and is never used by cycle logic; it only seeds the estimator (and the plant card may show it, labelled "(reported)", through `Care.last_watering(..., include_intake=True)`). Inferred rain (an environment event) starts no cycle. The plant's **current cycle** starts at its cycle-starting watering with the latest `happened_at`.
3. A reading **belongs to the current cycle** only if it happened after **and** was recorded after the cycle-starting watering. So a watering entered late with an earlier time cannot make an older reading current.
4. The **current reading** is the latest (by `happened_at`) non-voided reading in the cycle. For a plant with no cycle yet, it is the plant's latest non-voided reading.
5. A watering after a ready reading leaves the plant with no current reading.
6. A plant is **new** while it has no cycle. It is **calibrating** while fewer than 3 cycles have completed (`DEFAULTS.calibration_cycles`); a cycle completes when the next cycle-starting watering is logged. It is **recently upgraded** while fewer than 2 cycle-starting waterings have happened since its last status improvement.

## 3. Care-state revision

Each plant's `care_state_revision` rises by one with every care entry, reading, void or undo, and task resolution (done, cancelled, superseded), and on nothing else: not on snooze, claim, occurrence creation or re-dating, decisions, photos or facts. A screen or button carries the revision it showed; completions are checked against it (§5).

## 4. Guards: what may be advised

Guards limit **advice**, never **records**. Care that really happened is always accepted.

**When "water" may be advised** (for clay pebbles read "refill"):

1. Stressed, critical, new, calibrating and recently upgraded plants: only with a current ready reading at most 24 hours old (`DEFAULTS.ready_reading_fresh`). Otherwise the advice is "check first". Every new plant's first watering-related action is a check.
2. Healthy plants past calibration: allowed without a reading, but any non-voided not-ready reading in the last 24 hours blocks it.
3. A veto reading in the last 24 hours (`DEFAULTS.veto_window`) blocks it for every plant, even if a later reading says ready.
4. Never within 12 hours (`DEFAULTS.no_water_after_watering`) of a cycle-starting watering.
5. Water culture has no reading guards; its watering is a water change on its interval.
6. A ready reading that makes watering allowed opens a must-do watering task for today, so a check answered "dry" is never left hanging (§10).

**The seven cases** (a critical soil plant; all within an hour unless stated). The engine suite and the fake engine both pass this table:

| Events in order | "Water" allowed? |
|---|---|
| Ready reading | Yes |
| Ready reading, then Watered | No: new cycle, no reading yet |
| Ready, then not-ready | No: the latest reading wins |
| Ready, then wet | No |
| Wet, then ready | No: wet veto |
| No reading | No |
| Ready reading at 12:30, then a watering entered at 21:00 dated 08:00 | No: the reading does not belong to that cycle |

**Other guards.**

7. Review at most 3 days out for stressed plants and 1 day for critical ones (a silent re-evaluation, not a message).
8. **Feeding.** No feeding for stressed, critical or dormant plants (dormant: the current month is in the species profile's dormancy months), except (a) half-strength feeding when the plant's open diagnosis has `nutrient_deficiency` true and does not name root damage or rot (`roots_sound` is not false and no cause is `overwatering_or_root_rot`), and (b) the dilute nutrients a reservoir plant gets with every refill. A healthy plant outside its dormancy is also held in the dark months (§11 rule 7; the dark months the estimator uses, `engine.md` Engine rule 7), except a reservoir plant (b) (QA round 9). The feed advice is one of full, half, held.
9. **Rain.** An inferred rain event (an environment event of kind `rain`: at least `DEFAULTS.rain_event_mm` in 24 hours, `light-weather.md` Weather rule 11) on an exposed outdoor pot in the last 24 hours postpones watering advice (water becomes "check first") and the plant is asked for a check. It is never a reading and trains nothing.
10. Every guard that changes the model's or the estimator's proposal records the guard and the reason on the decision, and the displayed reason and amount are built from the guarded outcome.

## 5. One function, everywhere

1. `Engine.guarded_advice(plant_id)` returns what may be advised now, the evidence behind it (facts with time and member, kept apart from estimates), which parts are estimates (an unreviewed or generic species profile, a height nobody entered, an estimator date), the feed advice, holds on watering and feeding, and any alert that must stay visible beside a check request. Care messages, action sheets, the Mini App, plant chat, diagnoses and rescue plans all use it. It is re-checked when an AI result is saved, when advice is shown, and when a suggested task is completed.
2. `CareGuard.can_complete(occurrence_id, seen_care_revision)` returns exactly one of: **fine**; **already resolved** (by whom, when); **advice changed** (with the evidence). "Advice changed" applies only when the care-state revision moved since `seen_care_revision` and `guarded_advice` no longer allows the occurrence's action (for `water`/`refill`: water no longer allowed). Chores and checks are fine whenever they are open.
3. **Stale buttons.** If the task was already handled, the surface says who and offers "I watered it too" for a second real watering (a direct `Care.log_care`). If newer evidence changed the advice, it shows the current position and offers "I already watered it", which records the watering (`Tasks.complete(..., override_stale=True)`). A watering or refill occurrence the engine has already superseded because its advice no longer applies counts as "advice changed", not as "handled": the surface shows the current position (`Engine.guarded_advice`) and offers "I already watered it", which records the watering with a direct `Care.log_care` (the superseded occurrence stays superseded). Real care is never refused.

## 6. Windows (the only home of this table)

Every open item has a window: its earliest and latest acceptable day around its due day. `Engine.window_for(kind, origin, plant_id, due_on)` applies the rows in this order; the first that matches wins. Numbers: `DEFAULTS` where listed there, otherwise `engine/care_windows/constants.py` (starting values marked).

| # | Item | Window |
|---|---|---|
| 1 | Must-do watering opened by a ready reading (origin `ready_reading`) | Today to today |
| 2 | Follow-up, rescue checkpoint, any pest-protocol item (kind `isolate`, `pest_treatment`, `pest_inspection` or `set_traps`) | The due day, or one day late |
| 3 | `water` or `check` for a stressed or critical plant | The due day only |
| 4 | `water`, healthy drought-tolerant plant | Never early; late by the larger of 3 days or 20% of the estimated interval, rounded half up |
| 5 | `water`, healthy average plant (also unknown class) | 1 day early to 1 day late |
| 6 | `water`, healthy moisture-loving plant | 1 day early, never late |
| 7 | `reservoir_check`, `refill` (not from a ready reading), `water_change`, `flush` | 1 day early to 1 day late |
| 8 | Calibration check (origin `calibration`) | The due day, or one day late (starting value) |
| 9 | First check of a new plant (origin `first_check`) | Due the day after the plant was created, or one day late (starting value) |
| 10 | `check` for a healthy plant (other origins) | Its class's watering row (4–6) |
| 11 | Chores (`DEFAULTS.chore_windows_days`): rotate ±7 days; clean leaves ±7; feed −3/+7; pest check (including the new-plant pest watch) ±5; repot check ±14; intake question 0/+14 | As listed, for every plant, stressed or not |
| 12 | Mist, humidity care ±3; risk fix, seasonal advice, photo request 0/+6 | Starting values |

The zero-width row (3) applies to waterings and checks only. Reservoir items keep row 7; a plant in trouble keeps ordinary chore windows. Bark plants use their class's watering row. A pest-watch item is a `pest_check` (origin `pest_protocol`): a chore under row 11, not a pest-protocol item.

## 7. When a message is sent

1. **Care day.** A day is a care day when at least one open item has reached its latest day or is overdue, or when it is a household preferred care day and a watering, check or reservoir item is inside its window. A chore alone never makes a day a care day before its latest day, preferred day or not. A preferred care day never pulls a drought-tolerant watering before its due day. A snoozed item counts from its `snoozed_until`. Risk photos (`photo_request` of a healthy plant from a standing risk), `risk_fix` items, intake questions ((owner decision 2026-12-13, final QA round)) and seasonal advice items (owner confirmed 2026-12-15, QA round 3 fixes) never make a care day by themselves; they join the next care message that goes out (owner decision 2026-12-13, QA Q17). An open must-do item of a healthy plant makes a care day by itself only on its start day and the two days after it; its start day is the later of its latest day (for a snoozed item, `snoozed_until`) and the household-local day it was created. Past those three days it is stale, and all stale items of healthy plants together make a care day every third day counted from the earliest start day among them (that start + 5, + 8, …), so one stale item gives care days on its latest day, +1, +2, +5, +8, and several stale items never make every day a care day (owner decision 2026-12-13, QA Q16; shared phase (owner decision 2026-12-13, final QA round)). Stale items still appear in any care message that goes out. This is one pure function, `care_days(...)` (`engine.md`), used by planning and by Upcoming.
2. On a care day each eligible member gets **one** care message containing every open item whose window includes that day (plus overdue items). A plant shows at most 3 of them, the most important first; the rest sit behind one More button (`nudges.md` §3 rule 11) (owner decision 2026-12-15, per-plant cap). An early decision item (before its due day, §10) appears in care messages only: the Today screens of the bot and the Mini App show it from its due day (`Occurrence.on_today_list`) (owner decision 2026-12-15, combined care days). On any other day nobody is messaged (urgent alerts, the evening reminder, the claim question, the quiet-week note and admin notices are the only other messages; `nudges.md`).
3. **Plants in trouble.** Their waterings and checks have zero-width windows, so they make a day a care day by themselves and appear as a section of that day's message. After a not-ready or veto reading on a stressed, critical, new or calibrating plant, the next check is due today + min(4, `next_check_in_days`), never sooner than tomorrow after not-ready and the day after tomorrow after veto: usually two to four days, never daily. A healthy plant's watering is re-dated to today + `next_check_in_days` after "Not yet".
4. **Calibration checks** are spread so that at most 5 are due on any one day across the household (`DEFAULTS.calibration_checks_per_day`); the excess moves to the next day with room, in stable order by plant ID. **Intake questions** are spread the same way: at most 2 are due on any one day across the household; the excess moves to the next day with room, in stable order by plant ID (owner decision 2026-12-13, QA Q18). One care message carries at most 2 intake questions, earliest due first, then by plant ID; the others wait for a later message (owner decision 2026-12-13, final QA round).
5. **Reminders and escalation.** Must-do items (at or past their latest day) still open at the evening reminder time get one evening reminder (a healthy plant's item only on its start day, rule 1; items that ride along, rule 1, never; owner decision 2026-12-13, QA Q16 and (owner decision 2026-12-13, final QA round)), unless that day's care message went out less than 3 hours earlier (`DEFAULTS.reminder_gap`). Claimed must-do items are included. Open must-do items carry into the next morning's message. Two days past the original latest day (`DEFAULTS.escalate_after`), a stressed or critical plant's open item becomes one urgent alert (once per occurrence); photo requests (risk and episode photos), risk fixes, intake questions and seasonal advice items never do, while chores and every other item still do (owner decision 2026-12-15, QA round 3 choices).
6. **Snooze** (§9.4) never moves escalation: escalation counts from `original_latest_on`.
7. **Urgent alerts and quiet hours.** A frost alert goes out at once, whatever the hour. Other urgent alerts wait until quiet hours end.
8. **Nobody to tell.** If every eligible member has paused care messages and a must-do item has had no recipient for 48 hours (`DEFAULTS.no_recipient_notice_after`), the admin receives an admin notice regardless of their pause.
9. **Release time.** Planned care messages are released at the care-round time, or at once when catching up after downtime, and never later than the delivery cut-off (`routine_cutoff_time`). A message that misses the cut-off is not sent late: its items are planned into the next morning's message, and that morning counts as a care day for those items even if no other rule makes it one. The care-round time lies outside quiet hours (Settings refuses otherwise).
10. **Quiet week.** After 7 days (`DEFAULTS.quiet_week_days`) in which a member received no message, and only if nothing is overdue, one short note: "All good. Next care day is likely Thursday (6 plants)." It is never sent while anything is overdue, and can be switched off for the household (`quiet_week_note_on`).
11. **Lapse** (owner decision 2026-12-14, QA round 3; counting, delivery, cut-over, cap and re-date rules (QA round 3 fixes, 2026-12-15); parts marked "default" (owner confirmed 2026-12-15, QA round 3 fixes)). An ignored round of an open item is a released care message that showed it (an item behind a More button is not shown) (owner decision 2026-12-15, per-plant cap) while the item stayed open, on a local date on or after the item's current due day (`due_on`, or `snoozed_until` when that is later) (default), and that has a `sent` delivery to at least one member: a message nobody received is not a round. Care messages released before the engine first applied this rule never count (the engine keeps that day in `package_state`), so an upgrade never lapses items all at once. These items lapse after 3* ignored rounds, at the next planning, and are then left out of that care message: a chore (`CHORE_KINDS` with origin `recurrence`: rotate, clean leaves, feed, mist, humidity care, pest check, repot check) is re-dated by the system to a full interval later (the window for a due day of today + its interval, `reset_original`; nothing is recorded as done), except that when its kind does not apply on that day (a feed outside the feeding months) it is superseded instead and the next one comes when recurrence would make it; a pest-watch inspection (`pest_check`, origin `pest_protocol`, from the new-to-home watch) is re-dated a full pest-check interval later the same way (default); an intake question is withdrawn (superseded by the system) and its fact is asked again after the usual gap (§10), so other questions get their turn; a risk fix is re-dated 30* days later (the risk stays open on the card); a risk photo or a seasonal advice item (default) is withdrawn (superseded), and the next monthly risk photo comes as usual. Waterings, checks, reservoir items, water changes, flushes, episode photos, follow-ups, rescue checkpoints and the other pest-protocol items never lapse. The pest watch ends, its open inspection cancelled, when the new-to-home risk closes (default; `care-advisor.md` §2.2 rule 3). **Cadence question:** when a plant's recurrence chore of a kind lapses and that plant's question for the kind was never answered, a cadence question waits (at most one per plant and kind): "<Chore> (<plant>) was left 3 times. Keep it, do it half as often, or stop it for this plant?" with Keep, Half as often and Stop for this plant, answered through `Engine.set_chore_cadence`. A care message carries at most 2* waiting questions, oldest first, and the rest wait for the next ones; a question counts as asked once a care message carrying it has a `sent` delivery. No answer means Keep. Any answer, Keep included, is final: the question is never asked again for that plant and kind. A question delivered but never answered is asked again the next time that chore lapses (owner decision 2026-12-15, QA round 3 choices). Half as often doubles that chore's interval for the plant; Stop supersedes the plant's open occurrence of that kind and none is created while stopped. The plant card shows the changed chores ("Chores changed: rotate stopped, clean leaves half as often"); the Chores screen sets each back to normal: Edit → Chores for the admin, and a Chores button on the card for a helper, who has no Edit (default).

## 8. Task kinds: responses and records

`Tasks.complete` accepts only the responses listed for the kind (`ValidationFailed("response", "not_for_kind")` otherwise) and writes exactly one record. In code this table is `TASK_RESPONSES` (`plantnurse.domain.services`, `services.md`), which the bot and the Mini App use to offer responses.

| Task kind | Responses (`TaskResponse`) | Record written |
|---|---|---|
| `water`, `refill` | `watered` · `reading` (Not yet: the middle level, or Not yet: the veto level) | `watered`: a care entry (`water`/`refill`), starts a cycle. `reading`: a reading; the task stays open and the engine re-dates it from the estimator. |
| `water_change`, `flush` | `done` | A care entry of that kind |
| `check`, `reservoir_check` | `reading` (the three levels of §1) | A reading. A ready reading may open a must-do watering (§10) and the surface offers Watered. |
| `rotate`, `clean_leaves`, `mist`, `humidity_care`, `isolate`, `set_traps` | `done` | A care entry of the same name |
| `feed` | `done` (with strength; when none is given, half when `Engine.guarded_advice(plant_id).feed` is `half`, otherwise full) | A `feed` care entry |
| `pest_check`, `pest_inspection`, `repot_check` | `nothing_found` · `found_something` | A `pest_check` care entry with that result (`repot_check`: no care entry, the response only). "Found something" opens a diagnosis on the surface. |
| `pest_treatment` | `done` | A `pest_treatment` care entry |
| `follow_up`, `rescue_checkpoint` | `observed` with `same`, `worse`, `better`, `new_growth` or `symptom_gone` | `new_growth`: a growth entry; `symptom_gone`: closes the diagnosis (the one the occurrence's `source_ref` names, else the plant's open diagnosis) and every open symptom of the plant recorded before it (every open symptom when there is no diagnosis), in the same transaction, all listed in `occurrence_resolved`; others: the response only. All feed the health rules. |
| `photo_request` | `photo_sent` (with the attachment) · `not_now` | `photo_sent`: links the attachment. `not_now`: the task is done with no record; the next weekly request comes as scheduled. |
| `intake_question` | `not_now` | `not_now`: fact state `skipped`, asked again later. The answer itself never goes through `Tasks.complete`: the member answers through the method that owns the fact, passing `occurrence_id` (`services.md` Inventory rule 9; "I don't know" is `set_fact_state` with state `unknown`, which stores nothing else). That call resolves the occurrence (response `answered`) in its own transaction and lists it in its event's `resolved_occurrence_ids`. |
| `risk_fix`, `seasonal_advice` | `done` · `not_now` | The response only; the care package closes the risk when its condition is gone. |

Snooze is offered only where `snooze_limit` is not None (§9.4). Alerts are nudges, not tasks: "Acknowledge" is `NudgeStore.acknowledge` (`nudges.md`).

## 9. Tasks: completion, undo, snooze, claims

1. **Occurrences.** Each thing to do is a task occurrence with identity, kind, plant, window and state (open, snoozed, done, cancelled, superseded). Completing, undoing and snoozing act on that occurrence and never create a second one.
2. **Complete** writes exactly one record linked to the occurrence, committed together with it (§8). Logged care outside a task resolves the matching open task; a logged watering also resolves an open check (and a refill an open reservoir check).
3. **Undo** (10 minutes, `DEFAULTS.undo_window`, by the same member or the admin) applies to care entries, readings, growth entries and bulk batches. It voids the record, reopens the occurrence it completed with its original window (overdue if that window has passed) and any it resolved by reconciliation, cancels any occurrence generated from it (a successor chore, a ready-reading watering), and, because learning is derived from history, removes its effect on the estimator. A second undo does nothing. The admin can void an entry or reading at any time.
4. **Snooze** moves the same occurrence to a later day (offered: to tomorrow) within the limit from `snooze_limit`: not offered for stressed or critical plants, follow-ups, rescue checkpoints, any pest-protocol item (§6 row 2), checks, reservoir checks, photo requests or intake questions; elsewhere the latest day + an allowance by watering class: drought-tolerant 3 days, average 1, moisture-loving 0, unknown as average (`DEFAULTS.snooze_allowance_days`). Snooze is offered only when tomorrow is within the limit, and never before the item's window has opened (today < `earliest_on`, in any state; owner decision 2026-12-13, QA rounds).
5. **Claim** ("I'll water this", watering and refill tasks only) shows "<name> is on it" everywhere and records no care. It expires after 2 hours (`DEFAULTS.claim_ttl`); then only the claimant is asked "Did you water it?", and until they answer others see "claimed, not confirmed". A not-ready or veto reading on the plant, any completion or snooze of the task, or the claimant's removal cancels the claim. Claimed must-do items still appear in the evening reminder.
6. **Bulk.** "Mark N waterings done" covers watering tasks only, previews the plants, re-checks each at confirmation, and gets one Undo for the whole batch. Readings have no bulk form.
7. **Who wrote it.** People act as admin or helper. Schedulers and AI features act as the system actor, which can never log care or a reading. Every record keeps its origin, the member who observed or acted, and both times.

## 10. Where occurrences come from

| Origin | Created by | When |
|---|---|---|
| `decision` | engine (T35) | From the plant's current decision: `water`/`refill` for action water, `check`/`reservoir_check` for check first; created or re-dated with `window_for`; one that no longer applies is superseded. A decision made before the plant's latest `water` or `refill` care entry was recorded creates no item, and an open item it made is superseded, until a newer decision exists (QA round 3 fixes, 2026-12-15). A skip that no guard made (the plant is not due yet) gives the same item from the earliest day of the window `window_for` gives for the decision's due day: a watering, or a check where `Engine.guarded_advice` asks for a check first. So every decision watering and check exists from its earliest window day, and one whose window has not opened is not created (owner decision 2026-12-15, combined care days). A skip that a guard made from a proposed water or check first makes no item while the hold stands; once `Engine.guarded_advice` gives that proposed action again (the hold lapsed, or the care that caused it was voided), the decision gives that item, due on the advice's `next_on`, without waiting for a new decision (QA round 6, 2026-12-16). None while the plant's `first_check` occurrence is open, and none for water culture (its only watering task is the `water_change` recurrence) |
| `ready_reading` | services (`Care.record_reading`) | A ready reading after which `CareGuard.water_allowed` is true: one must-do `water` (or `refill`) for today, superseding the plant's open decision watering; cancelled if the reading is voided |
| `first_check` | engine (T35) | A new plant's first watering-related item, due the day after creation, whatever an intake watering says |
| `calibration` | engine (T35) | One extra check per cycle (`DEFAULTS.calibration_extra_checks_per_cycle`) in the first 3 cycles, due at 60% of the estimated interval (starting value) |
| `recurrence` | engine (T35) | Chores (rotate 14 d, clean leaves 30, feed 14 in feeding months and never while feed is held, mist 7 only where misting helps, humidity care 7 in the heating season for plants whose species profile's humidity need is medium or high (owner decision 2026-12-15, QA round 3 choices), pest check 30, repot check 365, water change 7 for water culture, flush 30 for clay pebbles; starting values). The first one when the plant first has a species class, due at day offset (plant ID mod interval); the next when the previous is resolved, counted from when the care happened, or from the previous one's due day when that is later (done early), so doing a chore early never shortens its interval (owner decision 2026-12-13, QA Q9), with a predecessor link. An open recurrence chore whose kind is known to no longer apply (for example humidity care after the heating season ends, or for a plant with low humidity need) is superseded by the system at the next planning; while the heating season or the plant's species class is unknown, nothing is withdrawn (QA round 3 choices, 2026-12-15) |
| `diagnosis_follow_up` | engine (T35) | On `diagnosis_recorded` with a follow-up: due on the follow-up date, kind `follow_up`, with the issue key and observation, `source_ref` `diagnosis:<diagnosis_id>`, idempotency key `engine:follow_up:<diagnosis_id>`; no member has to accept it; any member may cancel it. A newer diagnosis supersedes only follow-ups with the same issue key |
| `rescue_checkpoint`, `pest_protocol`, `risk_fix`, `seasonal_advice`, `photo_request` | care (T34) | From plans, protocols, risks and seasons (§11), with `window_for` |
| `intake_question` | engine (T35) | One lazy-fact question per plant at a time, from `Inventory.next_missing_fact`; payload `{"fact": <LazyFact value>}` |

`Inventory.archive` cancels all of the plant's open and snoozed occurrences in its own transaction (`services.md` Inventory rule 7); the engine creates no occurrence for an archived plant.

## 11. Plant-health rules

1. **Standing risks** are one-time fixes shown on the plant card until resolved: no drainage hole; pot far too large (pot diameter more than 2 × the canopy width and at least 10 cm larger than it; both must be known; starting values); growing-season light below survival; scorch risk; near a radiator in the heating season; cold draught (a window that opens for airing within 1 m, in frost); species unknown; chronically wet (a true wet soil reading at the due date in two consecutive cycles; soil only); dries too fast (drooping reported before the due date, or a ready reading at an early check, twice); new to the home. Bark and clay pebbles never get chronically wet.
2. **Light first.** For a plant outside its range, propose the best available spot from the heatmap, in words; look ahead by season and warn of spring scorch; step moves to brighter spots; if nothing in the home is enough, say so. In the dark months only compare spots ("this is the brightest spot you have").
3. **Start from what is known.** Unknown is a valid answer. Never invent prior care. An unidentified plant gets a conservative generic profile.
4. **Recovery.** A stressed plant gets a staged plan from its diagnosis; a critical plant gets an Opus rescue plan automatically when it becomes critical, once per episode. Stages are dated tasks. No feeding (§4.8 exceptions apply). Repotting is held back unless the cause is rot, pests, no drainage, a pot far too large, waterlogged soil or a severely root-bound plant. Keep the plant in one place for the first two weeks unless light is the cause. A weekly photo from the same angle.
5. **Getting better.** A status upgrade needs positive evidence (new growth logged, or a photo comparison saying better) and two weeks without new symptoms (`DEFAULTS.upgrade_clean_period`; a check-in answered "worse" counts as a new symptom here). It moves one level at a time; the care package suggests it to the admin, who applies it; check-first stays for one more full cycle (§2.6). Four weeks with no positive sign, where a check-in answered "better", "new growth" or "symptom gone" also counts (eight in the dark months; `DEFAULTS.stall_after`, `DEFAULTS.stall_after_dark`) triggers a second opinion from Opus, at most one per recovery episode.
6. **Pests.** A pest diagnosis starts a protocol by pest type: isolate; treatment rounds with tight windows (spider mites 3 rounds 5–7 days apart; mealybug and scale 4 rounds 7–10 days; thrips 4 rounds 5–7 days; aphids 3 rounds 5–7 days), or for fungus gnats letting the top soil dry and traps, no spray series; inspect every plant within 1 m, on the same shelf (both on a shelf preset, same room, within 2 m), or that shared the spot in the last 14 days. It ends after two clean inspections, at about +7 and +21 days after the last round. A plant new to the home gets a two-week pest watch of `pest_check` items (§6 row 11). Starting values.
7. **Seasons.** Less water and no feeding in the dark months and dormancy. Humidity measures in the heating season, only for plants whose humidity need is medium or high: a plant with low humidity need (succulents and other dry-air plants) gets no humidity care item, from recurrence or from a decision's extra task, and an open one it has is superseded by the system at the next planning (owner decision 2026-12-15, QA round 3 choices). Cold-glass and airing-draught warnings in frost. Intervals stretch from two weeks before the dark months; when they end, one spring wake-up round brings the first feed and the year's repot checks (`engine.md` T35) (owner decision 2026-12-13).
8. **Measure outcomes.** A monthly household report: plants recovering, stable or declining, risks opened and closed, items done on time, late or skipped.

## 12. Growing media

| Medium | Tasks | What does not apply |
|---|---|---|
| Soil (and unknown, until asked) | `water` and `check` as above | — |
| Bark | `water` (soak ten to fifteen minutes and drain) when light and silvery; `check` with `bark_weight` | Chronically-wet risk |
| Clay pebbles with a reservoir | `reservoir_check`; `refill` to a third with dilute nutrients; `flush` monthly | Wet veto as "too wet" (fine still blocks a refill for 24 h), chronically-wet risk, soil drying rate (the estimator learns the refill interval instead) |
| Water culture | `water_change` on an interval (7 days, starting value) | Checks, reading guards, drying rate |

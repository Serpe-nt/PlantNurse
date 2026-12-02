# T40 — Nudge delivery and care-message interface

Track: bot · Agent: dev-bot · Order: 3 (together with T44) · Needs merged: T22, T26 · Builds against fakes of: services, nudge store, engine, care advisor, intelligence, render

## Goal

The messages the household will actually live with: care messages that arrive only on a care day, at most one per member per day, in each person's own private chat; the evening reminder, urgent alerts, the quiet-week note and admin notices; and tap-to-answer action sheets that record exactly what happened. The chats stay in step: when one person acts on an item, every member's copy shows it. There is no group chat and no daily message. The engine decides whether, when and what to send; you deliver and render it.

If this brief proves too large for one session, the Lead may split it at this line: delivery, rendering and paging (steps 1–4) first, then action sheets, undo, stale buttons, bulk, claims and shared re-rendering (steps 5–10).

## You own

- `bot/nudges/**` (you take over the stub `bot/nudges/__init__.py` from T13 and fill its `register_bot(ext)`)
- `tests/bot/nudges/**`

You do not edit T13's, T22's or T26's files. Plant chat (`bot/chat/**`) is T44's, built at the same time.

## Read first

`CLAUDE.md`; `docs/contracts/nudges.md` (nudge kinds, switches, recipients, the NudgeStore and NudgeSink protocols, delivery states, page rows), `care-rules.md` (task occurrences, undo, snooze, claims, the guard table), `engine.md` (`guarded_advice`, `can_complete`, Upcoming), `care-advisor.md` (check wording, technique), `services.md` (Users, Tasks, Care, Health, Photos, MessageMap), `bot-framework.md` (slots, screen names, callback prefixes), `events.md`, `config.md` (timeouts, undo and claim defaults). `ai-routes.md` (PlantIntelligence photo comparison). T13's `TelegramOut`, render queue, `rendered_length` and keyboard intents; T26's `check_soil`, `soil_walk`, `intake_question` and `triage` screens, which you open by name.

## Build

Slots you fill: `routers`; `screens` (`action_sheet`); `task_sheet` (Today items open the action sheet); `today_annotations` (claim and done-by lines); `today_actions` (nothing required). Through the container you provide the **NudgeSink** implementation the engine calls. Nothing you render makes an AI call. No handler decides care: eligibility of advice, guards, windows, snooze limits and wording come from the Engine, Tasks and CareAdvisor protocols.

1. **Delivery.** The engine hands the sink a nudge (a logical message: kind, items, household date) with one delivery record per recipient. For each recipient, in order:
   - Re-check eligibility immediately before sending: still a member, and the member's switch for this kind is on (care messages switch: care message, evening reminder, quiet-week note; urgent switch: urgent alert; admin notices go to the admin whatever their switches). Not eligible → `skipped`.
   - Send through `TelegramOut`. Success → `sent`, with the page rows (chat, message ID, the occurrence IDs pinned to that page). A timeout after the request was written (10 s) → `uncertain`, retried exactly once; a second timeout → `failed`. A member who blocked the bot (`TelegramForbiddenError`) → `failed`, never retried.
   - Delivery is driven by outbox events and is safe to run twice: a recipient already `sent` is never sent again. If the process stops between two recipients, the second is delivered after restart and the first is not resent. Delivery never writes care, so a duplicate message can never become a duplicate entry.
2. **Care message.** One per member per care day. Layout:

   ```
   Plant round - Tue 1 Dec
   Overcast, 4 C, low-light day

   Living room
    1. Monstera - water. About 400 ml, soak and drain. Top soil dry for 3 days (estimate).
    2. Ficus - quarter turn.
   Bedroom
    3. Calathea (critical) - check the top 2 cm first.
   Kitchen
    4. Basil - water.

   [1] [2] [3] [4]   [Mark 2 waterings done]   [Open app]
   ```

   - Items grouped by room so the round is one walk through the home; check-ins for plants in trouble are part of this message, never separate messages.
   - Each item: plant, the task, the technique and amount for waterings (CareAdvisor), and the evidence line from `guarded_advice`, with facts and estimates told apart: "Soil reported wet today at 07:55 by Anna" is a fact; "probably dry by Thursday (estimate)" is an estimate; thresholds from an unreviewed species profile and a height nobody entered say "estimate". An alert for a plant stays visible next to a check request for it.
   - A **photo request** is an item like any other ("Calathea - weekly photo, same angle as last time"). An **intake question** item opens T26's `intake_question` screen.
   - When more than five items are first checks (origin "first check"), they are collapsed into one line per room ("Check soil: 7 plants") with a button that opens T26's `soil_walk` screen for that room.
   - Keyboard: one button per item number, carrying the occurrence ID; "Mark N waterings done" when N ≥ 2 waterings are open; Open app (`web_app` button) when the Mini App URL is set. No banner image or photo is ever attached.
   - Under the weather line, render the lines returned by the providers in T13's `care_message_lines` slot for this member (T50 adds the health-report line).
3. **Other kinds.**
   - **Evening reminder:** only the must-do items still open, including claimed ones shown as "claimed by Anna, not confirmed"; same item buttons.
   - **Urgent alert:** one plant, its own message (the engine decides timing: a frost alert at any hour, other urgent alerts after quiet hours end; you deliver when handed it), with Acknowledge or the relevant action; recorded in MessageMap (chat ID and message ID → plant).
   - **Quiet-week note:** "All good. Next care day is likely Thursday (6 plants)." from Upcoming. The engine sends it only when nothing is overdue; it never reports overdue items. Buttons: Today, Open app.
   - **Admin notice:** spend above the soft threshold; a must-do item with no eligible recipient for 48 hours (naming the plant and task); a system problem. Text and one relevant button.
   - Care messages, reminders and notes are never recorded in MessageMap.
4. **Paging.** Split a message into pages by `rendered_length`, never truncating. Size each page for the longest state each item can reach (its done-by line and its claim line added), so later edits always fit. Each item is pinned to the page it was first sent on; its button is on that page. If an edit is still rejected as too long, that page re-renders its items in compact form ("3. Calathea - done by Anna").
5. **Action sheets.** Tapping an item edits that member's page (through the render queue) into the sheet for that task, with Back to the list. The sheet depends on the task kind and, for watering and checks, on the growing medium; never on plant health alone.

   | Task | Responses | What is recorded |
   |---|---|---|
   | Watering, soil | Watered · Not yet: <middle reading> · Not yet: <wet reading> · I'll water this · Snooze (where allowed) | Watered: a watering. Not yet: a reading at the middle or wet level; the task is re-dated from the estimator |
   | Watering, bark | Soaked and drained · Not yet: <middle reading> · Not yet: <wet reading> · I'll water this · Snooze | as above |
   | Reservoir (clay pebbles) | Refilled · Not yet: reservoir fine · I'll do this · Snooze | Refilled: a refill. Not yet: a reading |
   | Water culture | Water changed · Topped up · Snooze | that care |
   | Check (stressed, critical, new or calibrating plants) | The three readings worded for the species and medium | A reading only. A ready reading opens a must-do watering for today and the sheet then offers Watered |
   | Rotate, clean leaves, feed | Done · Snooze | that kind of care |
   | Pest check, repot check | Nothing found · Found something | The check; "Found something" opens T26's `triage` screen |
   | Follow-up, rescue checkpoint | The observation it asks for, including New growth, Symptom gone, Same, Worse | That observation |
   | Photo request | Send photo · Not now | The photo |
   | Alert | Acknowledge, or the relevant action | The acknowledgement or action |

   - All reading labels, including both "Not yet" labels, come from CareAdvisor's check wording for that plant's species class and medium: "Not yet: still moist" for a moisture-loving soil plant, "Not yet: moist" for an average one, "Not yet: moist below" for a drought-tolerant one, "Not yet: still heavy or green" for bark. None is written in your code. Watering sheets show amount and technique from CareAdvisor.
   - **Snooze** appears only when the engine's `snooze_limit` allows it (never for stressed or critical plants, follow-ups or treatments). Snooze always means "to tomorrow", and only within the limit the engine returns (not past the latest day plus the class allowance: drought-tolerant 3 days, average 1, moisture-loving none); you never compute the limit.
   - **Send photo** waits for the next photo in that chat, attaches it through Photos, shows T13's working state while the PhotoComparison protocol runs, and shows the result: better, same, worse, or inconclusive with a Retake button and no status change.
6. **Undo.** After any completion, reading or bulk batch, show Undo for ten minutes (same member or the admin). It goes through the Tasks or Care protocol; a second Undo does nothing.
7. **Stale buttons.** Every action carries the occurrence ID and the care-state revision the sheet showed, and calls `can_complete` before acting:
   - Fine → act.
   - Already resolved → "Sam watered it at 09:12." with "I watered it too", which records a second, real watering.
   - Advice changed → the current position and its evidence, with "I already watered it", which records the watering.
   Real care is never refused. Two members acting on one occurrence at the same moment produce one care entry; the second sees who handled it.
8. **Bulk watering.** "Mark N waterings done" covers open watering tasks only. It shows a preview naming the plants; confirming re-checks each with `can_complete`, records the eligible ones attributed to the member who tapped, as one batch, reports any skipped and why, and offers one Undo for the whole batch. Checks, chores, follow-ups, photo requests and alerts are never completed in bulk.
9. **Claims.** "I'll water this" claims through Tasks and records no care. Every copy and Today show "Anna is on it". When the claim expires (2 hours), the engine hands the sink a `claim_question` nudge for Anna only (switch: care messages); render it in her chat as "Did you water the Monstera?" with "Yes, watered" (records the watering) and "Not yet" (releases it); until she answers, others see "claimed, not confirmed". A not-ready reading or Anna's removal cancels the claim (the service does this; you re-render).
10. **Shared state.** Item state lives in the database. After any change to an occurrence on a sent nudge, including an undo, a claim or care logged elsewhere, re-render every member's page that shows it from the NudgeStore's page rows, through the render queue. A copy that no longer exists is skipped quietly. A copy showing a sheet for an item that just resolved returns to its list with a one-line notice.

## Acceptance criteria

All against the recording Telegram transport and protocol fakes.

- Two members each receive one copy of a care message; member A completes an item; both copies show "done by A"; Undo within ten minutes reopens it in both copies and in Today; replaying the Undo callback changes nothing; the old completion button then goes through `can_complete` again.
- A recipient who turned care messages off is `skipped` for a care message and still receives an urgent alert while their urgent switch is on; the admin receives an admin notice with both switches off.
- An urgent alert handed to the sink at 23:30 is delivered at once: the sink applies no quiet-hours rule of its own.
- The quiet-week note renders with the next care day and plant count from Upcoming and contains no overdue item.
- Delivery: a simulated stop after the first recipient delivers the second after restart and does not resend the first; a timed-out send is `uncertain`, retried once and not again; a blocked member is `failed` and not retried; a member removed before sending is `skipped`.
- The care message groups items by room, shows the technique and an evidence line on waterings, and marks estimates with "estimate"; it carries no photo and no banner; rendering it makes zero AI calls (asserted on the AI fake).
- Six first checks across two rooms render as two soil-walk lines with buttons that open `soil_walk` for each room.
- A mixed message with a watering, a check, a rotation, a pest check, a follow-up and a photo request: each item opens its own sheet with only the responses in the table; tapping one response on each records exactly one watering, one reading, one rotation, one pest check and one observation, asserted by type and count.
- Watering sheets for a soil plant, a bark plant, a reservoir plant and a water-culture plant show the responses in the table, with reading labels taken from the CareAdvisor fake.
- The "Not yet" labels on a watering sheet equal the CareAdvisor fake's middle and wet wording for the plant ("moist below" for a cactus, "still heavy or green" for an orchid in bark); "Not yet: still moist" on a fern's watering records a middle-level reading and no watering, and the occurrence is re-dated.
- A ready reading on a critical plant's check opens a watering and the sheet offers Watered; Watered records one separate watering.
- Snooze is absent for a critical plant's item and a follow-up, and present for a healthy plant's rotation.
- Stale: A opens a watering sheet; a watering is logged through the Care fake elsewhere; A taps Watered and sees who watered and "I watered it too"; tapping it records a second watering. Newer evidence (a wet reading) shows the current position and "I already watered it", which records the watering.
- Two simultaneous completions of one occurrence produce one care entry and one "handled by" notice.
- Bulk: the preview lists the open waterings only; another member completes one before confirmation; confirming records the rest as one batch, reports the skipped one, leaves the rotation and the check open; one Undo voids the whole batch.
- Claim: A claims; B's copy and Today show "A is on it"; no care entry exists; a `claim_question` nudge for A renders only in A's chat as "Did you water…"; until she answers B sees "claimed, not confirmed"; "Yes, watered" records one watering; a not-ready reading from B clears the claim in every copy.
- Paging: thirty items with maximum-length names and evidence lines split into pages within 4,096 UTF-16 units each, every item's button on its page; after every item gets both a done-by line and a claim line every page still fits; a forced "message too long" edit falls back to the compact form.
- After a re-render with new numbering, an old item button still acts on its own occurrence.
- An urgent alert is recorded in MessageMap; a care message and an evening reminder never are.
- The evening reminder lists only open must-do items, including claimed ones.
- Photo request: Send photo, then a photo, attaches it; while the PhotoComparison fake is held open, the page shows the working line and the transport records repeated chat actions; then the comparison shows; an inconclusive result shows Retake and no status change. A recipient removed before a photo request is sent receives nothing.
- One member's deleted copy and one member who blocked the bot do not stop re-rendering the others' copies.
- A stranger's tap on a nudge button does nothing but the refusal.
- `make check-scope PKG=bot` passes.

## Out of scope

Whether and when anything is sent, windows, quiet hours, recipients and escalation (engine); guards and the advice itself (engine, care advisor); plant chat and reply routing (T44); the health-report line and visual polish (T50).

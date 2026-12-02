# T26 — Bot flows II: intake, readings, soil walk, triage, care logging, plant edits

Track: bot · Agent: dev-bot · Order: 2 (together with T22) · Needs merged: T13 · Builds against fakes of: services, engine, intelligence, care advisor

## Goal

Getting 10–30 mostly unidentified, partly dying plants into the bot in a few taps each, and everything a member does with one plant by hand: readings, the per-room soil walk, triage with a diagnosis card, care logging, photos, editing, archiving and purging. All in each person's own private chat with the bot; there is no group chat. Onboarding, members and settings are T22, built at the same time on separate files.

If this brief proves too large for one session, the Lead may split it at this line: intake, lazy facts, readings and Soil walk (steps 1–4) first; then triage, care logging, photos, edits and Second opinion (steps 5–10).

## You own

- `bot/plants/**` (you take over T13's stub `bot/plants/__init__.py` and fill its `register_bot(ext)`)
- `tests/bot/plants/**`

You do not edit T13's files (`bot/__init__.py`, `runner.py`, `container.py`, `registry.py`, `storage.py`, `middlewares/**`, `ui/**`, `screens/**`) or T22's (`bot/flows/**`). Everything reaches the interface through T13's slots.

## Read first

`CLAUDE.md`; `docs/contracts/bot-framework.md` (slots, screen names, callback prefixes), `services.md` (Inventory, Care, Health including the stored rescue plan, Tasks, Photos, MessageMap, the Actor rule and role matrix), `domain.md` (growing media, statuses, task kinds and origins, DTOs), `care-rules.md` (readings, the care cycle, undo), `engine.md` (`guarded_advice`, `can_complete`), `care-advisor.md` (check wording by species class and medium, technique), `ai-routes.md` (PlantIntelligence: identify, diagnose, second opinion), `config.md`. T13's kit in `bot/ui/`, its working-state helper and `TelegramOut`.

## Build

Slots you fill (T13 names): `routers`; `screens` (`add_plant`, `intake_question`, `check_soil`, `soil_walk`, `triage`, `log_care`, `photos`, `edit_plant`); `home_menu` (Add plant, Triage); `home_checklist` (a count of plants with facts still to add); `card_actions` (Log care, Check soil, Diagnose, New photo, Photos, Edit / Move / Archive / Purge, Second opinion); `room_actions` and `today_actions` (Soil walk); `photo_fallbacks` (priority 50: a photo outside any flow starts Add plant; T44's chat handler uses priority 10 and runs first while a member is chatting with a plant).

Every flow has Cancel, returns to the screen it started from, keeps its state in the flow storage across a restart, and leaves exactly one live screen. No handler contains a business rule: who may do what is decided by the services; guards, check wording and technique come from the Engine and CareAdvisor protocols.

1. **Lean intake (Add plant).**
   - **Photo first.** One photo, or an album of up to ten collected by chat and `media_group_id` (wait 1.5 s after the last part) as one plant. Each part goes to Photos with an operation ID built from the Telegram message ID and file unique ID, so a redelivered update adds nothing. With more than three photos the member picks up to three for identification.
   - **Working state** (T13's helper) while identification runs. Then up to three candidates as buttons with confidence, "None of these" (type a name) and "Not sure yet" (species unknown). If identification is unavailable, say so and offer "Type the name instead".
   - **Room.** Room buttons, plus "Same as the last plant" when this member added one before, which pre-fills room, pot and growing medium from it. That creates the plant. The nickname defaults to the species' common name or "Plant N" and can be changed later.
   - If identification reported visible problems, offer Triage at once. "Add several" loops back to the photo step.
   - **Add without a photo.** A typed name creates a plant; it works with identification unavailable and no city set.
   - Nothing is invented: "I don't know" is valid for species, medium and last watering.
2. **Lazy facts** (`intake_question`, parameters: plant ID and fact key). Asked one at a time: when a card is opened for the first time with facts missing (one question, then the card), and from a care-message item of origin "intake question" (T40 opens this screen by name). Answers:
   - Spot: on the sill, under 1 m, 1–2 m, 2–3 m, over 3 m from the window; left, centre or right of it.
   - Height: on the floor, on the sill, on a shelf or table, an exact number, or skip (stored as an estimate and labelled so).
   - Pot: size, drainage hole yes / no / unknown, material.
   - Medium: potting soil, bark, clay pebbles with a reservoir, water culture, I don't know (treated as soil until answered).
   - Last watering: today, a few days ago, about a week ago, longer, I don't know. An answer is stored through the Care protocol as an **approximate care entry with origin "intake"**, attributed to the member. It seeds the estimator, starts no care cycle, and is shown as "reported" ("Last watering: about a week ago, reported by Anna"), never as care done in the app. The plant's first watering-related action stays a check. "I don't know" stores nothing.
   - New to the home: yes starts the two-week pest watch through the service.
3. **Readings** (`check_soil`, and every place a reading is taken). The question and three buttons come from CareAdvisor's check wording for the plant's species class and medium; never write them in a handler. They are:

   | Growing medium and class | The check | Buttons | Ready to water when |
   |---|---|---|---|
   | Soil, moisture-loving (ferns, calathea) | Top 2 cm | dry · still moist · wet | dry |
   | Soil, average | A finger deep (top third) | dry · moist · wet | dry |
   | Soil, drought-tolerant (succulents, cacti, sansevieria) | Whole pot, by skewer to the bottom or by lifting | dry through · moist below · wet | dry through |
   | Bark (orchids) | Pot weight and root colour | light and silvery · still heavy or green · wet | light and silvery |
   | Clay pebbles with a reservoir | Reservoir | empty · low · fine | empty or low |
   | Water culture | not checked | no buttons; the task is a water change or top-up | — |

   A meter number can be entered instead; the service maps it to the same three levels. A reading records only a reading, with the member and both times. After a reading show Undo for ten minutes (same member or the admin; a second Undo does nothing) and the current advice from `guarded_advice`. When a ready reading makes watering allowed, the service opens a must-do watering for today; show "Watered" as a second, separate action that records the watering.
4. **Soil walk** (`soil_walk`, parameter: room ID; reached from Today, the room view and a care-message link). One row per plant in the room: name, the check in short, and that plant's three reading buttons. Each tap is its own reading for its own plant; there is no bulk. A recorded row shows the reading and Undo for ten minutes; a ready row that opened a watering shows Watered. Water-culture plants show "not checked" and no buttons. Long rooms page by rendered length.
5. **Triage** (`triage`, optional parameters: plant ID, photo ID). The screen lists plants by severity. Then: symptom checklist as toggles (yellowing, brown tips, drooping, soft stem, leaf drop, spots, pests, stretched growth, other) → a reading (step 3) → optional extra photo → working state while diagnosis runs.
   - The **diagnosis card is sent as its own message**, never inside the navigation screen, and recorded in MessageMap (chat ID and message ID → plant), so a reply to it routes to that plant. It shows status, likely causes, what to do now, what not to do, when to check again. "What to do now" passes each watering and feeding action through `guarded_advice`: a held action is shown as "Check the soil first", never as an instruction to water or feed.
   - The follow-up is created automatically when the diagnosis is stored (by the services; a newer diagnosis supersedes only follow-ups for the same issue). The card shows when it is due ("Check again on Thu 3 Dec: new leaves?") and offers Cancel, which cancels it through Tasks. There is no accept button. For a critical result, "Rescue plan" shows the plan the Health protocol holds for the plant, or "Being prepared; you will see it here."
6. **Care logging** (`log_care`). Water, feed, mist, rotate, clean leaves, repot, pest check, **new growth**, and **symptom gone** for each open symptom (closes it through Health). Each asks when it happened (now, earlier today, yesterday). Real care is always accepted, whatever the current advice; the service resolves any matching open task, and a watering also resolves an open check. Show Undo for ten minutes. A watering shows the amount and technique from CareAdvisor.
7. **New photo.** Attaches a photo to the plant's timeline (album rules as in step 1) and offers "Diagnose with this photo", which opens `triage` with that photo.
8. **Photos** (`photos`). A paged list of the plant's photos. "Delete photo" is shown to the member who uploaded it for 24 hours after upload and to the admin; the Photos service enforces it. The confirmation says analyses built on the photo are discarded.
9. **Edit rights, edit, move, archive, purge** (`edit_plant`).
   - Rename, change species, room and spot (a move is dated), pot, medium, flags (near a radiator, draughty, outdoor, exposed to rain): offered to the admin always, and to the member who added the plant for 24 hours after adding it.
   - Archive and restore: admin.
   - Purge: admin, two confirmations, saying it cannot be undone and that backups keep data for up to 14 days.
10. **Second opinion (admin).** On the card. Asks PlantIntelligence for a second opinion with the working state; the result is sent as its own message and recorded in MessageMap.

## Acceptance criteria

All against the recording Telegram transport and protocol fakes.

- Intake: photo → candidate → room creates a plant in three taps after the photo; "Same as the last plant" copies room, pot and medium; "None of these" and "Not sure yet" both work; identification raising `AIUnavailable` offers "Type the name instead"; "Add without a photo" works with identification unavailable and no city.
- A six-photo album with one update delivered twice creates one plant, one identification call with at most three photos, and six attachments.
- While identification and diagnosis run, the screen shows the working line and the transport records repeated chat actions.
- Lazy facts: opening a new plant's card asks exactly one question, then shows the card. "A few days ago" stores one approximate care entry with origin "intake", attributed to the member; the Care fake shows no new care cycle; the card shows it as "reported"; the next watering-related action from the Engine fake is a check. "I don't know" stores nothing.
- Readings: for a fern, an average soil plant, a cactus, an orchid in bark and a reservoir plant, the check screen shows the wording in the table taken from the CareAdvisor fake (no wording string appears in `bot/plants/` code); a water-culture plant offers no reading.
- A ready reading on a critical plant shows Watered; tapping it records one watering separate from the reading. Undo of a reading within ten minutes voids it; after ten minutes Undo is refused; a second Undo changes nothing.
- Soil walk for a room with four plants records four separate readings for four plants, each with its own Undo.
- Triage ends in each status; the diagnosis card is a separate `sendMessage`, not an edit of the screen, and MessageMap holds its chat and message ID; a diagnosis whose first action is "water" for a plant whose guarded advice is "check first" shows "Check the soil first"; the card shows the follow-up's due date from the Tasks fake, and Cancel cancels that occurrence; Rescue plan is offered only for critical results and reads the plan from the Health fake.
- Care logging: each of the eight kinds records exactly that kind of entry; "symptom gone" closes the symptom; logging a feed for a critical plant is accepted; Undo works as for readings.
- New photo attaches one photo and offers Diagnose.
- Photo deletion is offered to the uploader within 24 hours and not after, always to the admin, never to another helper; a crafted callback from another helper is refused by the service.
- Edit is offered to the member who added the plant within 24 hours and not after; archive and purge only to the admin; purge needs two confirmations.
- Second opinion is visible only to the admin, and its result is a separate message recorded in MessageMap.
- Cancel at every step leaves no flow state and exactly one live screen.
- No file outside your owned paths is changed.
- `make check-scope PKG=bot` passes.

## Out of scope

Onboarding, rooms, members, My nudges and Settings (T22); care messages and their action sheets (T40); plant chat (T44); images, Light, History, help and "This profile looks wrong" (T50). Deciding care: guards, windows, check wording, technique and permissions live in the engine, care advisor and services.

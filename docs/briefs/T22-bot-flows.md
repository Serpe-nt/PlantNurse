# T22 — Bot flows I: onboarding, rooms, members, My nudges, settings

Track: bot · Agent: dev-bot · Order: 2 (together with T26) · Needs merged: T13 · Builds against fakes of: services, geocoding, chat

## Goal

Getting a household set up: the admin's resumable onboarding, quick room setup, inviting members and letting them join, removing a member cleanly, each member's own nudge switches, and the admin's Settings. All in each person's own private chat with the bot; there is no group chat. Plant intake, readings, triage and care logging are T26, built at the same time on separate files.

## You own

- `bot/flows/__init__.py` (you take over T13's stub and fill its `register_bot(ext)`; it registers only your modules)
- `bot/flows/onboarding.py`, `rooms.py`, `members.py`, `join.py`, `my_nudges.py`, `settings.py`, and any further module you add whose name starts with `setup_`
- `tests/bot/flows/setup/**`

T26 owns `bot/plants/**` and its tests; do not touch them. You do not edit T13's files (`bot/__init__.py`, `runner.py`, `container.py`, `registry.py`, `storage.py`, `middlewares/**`, `ui/**`, `screens/**`). Everything reaches the interface through T13's slots.

## Read first

`CLAUDE.md`; `docs/contracts/bot-framework.md` (slots, screen names, callback prefixes), `services.md` (Users with invites, Household, Inventory for rooms and windows, the Actor rule and role matrix), `domain.md`, `events.md` (member removed), `ai-routes.md` (the Chat protocol's `end_member_sessions(member, purge)`), `light-weather.md` (geocoding), `config.md` (time settings and defaults, switches, keys present). T13's kit in `bot/ui/`, `TelegramOut` (its record of keyboard messages per chat) and `clear_chat`. The Bot API page for `CopyTextButton` and start parameters.

## Build

Slots you fill (T13 names): `routers`; `screens` (`onboarding`, `room_setup`, `members`, `my_nudges`, `settings`, `welcome_tour`); `home_menu` (My nudges for everyone; Settings for the admin); `home_checklist` (setup still missing: city, first room, first plant, members); `start_payload` (invite join); `start_screen` (onboarding for the admin while setup is missing, otherwise empty so Home opens).

Every flow has Cancel, returns to the screen it started from, keeps its state in T13's flow storage across a restart, and leaves exactly one live screen. No handler contains a business rule: who may do what, invite validity and time rules are decided by the services.

1. **Onboarding (admin, resumable).** Welcome → city → first room → add the first plant (navigates to T26's `add_plant` screen by name; if it is not registered, the step shows "Add plants from Home") → invite household members. Each step can be left and resumed; Home's checklist shows what is still missing.
   - **City.** Free text → up to five candidates from Geocoding as buttons → confirm. "Skip for now" stores no location; light and weather then say "not available" and everything else works.
2. **Quick room setup** (`room_setup`, also reachable from Rooms for the admin).
   - Name → indoor, or balcony / outdoor spot.
   - **Indoor:** window direction on an eight-point compass keyboard (N 0°, NE 45°, E 90°, SE 135°, S 180°, SW 225°, W 270°, NW 315°) with a two-line "stand facing out of the window and read your phone's compass" help → window size preset (small, medium, large, balcony door) → obstruction preset (open sky, partly blocked, heavily blocked).
   - **Balcony or outdoor:** exactly three questions: which way it faces (the same compass keyboard), whether there is a slab or balcony above (yes, no), and the railing (solid, glass, open).
   - One line says exact geometry is edited in the Mini App. Everything is saved through Inventory.
3. **Members and invites (admin, Settings → Members).**
   - Members are listed with their roles.
   - "Invite someone" asks the Users service for an invite; the link is `https://t.me/<bot username>?start=<code>`, where the code comes from the service (single use, 48 hours, at least 128 random bits, base64url without padding). Before showing it, check the start parameter is at most 64 characters of `A–Z a–z 0–9 _ -`. Show the link with a Copy button (`copy_text`) and one line: "Works once, for 48 hours."
   - **Pending invites** are listed with their expiry and a Revoke button; a revoked code is refused like an unknown one.
4. **Joining** (`start_payload`). `/start <code>` goes to the Users service. A valid code makes the sender a helper; they see the welcome tour (three screens: what the bot does, how care messages work, My nudges) ending on Home, and the admin gets one message saying who joined. A used, expired, revoked or unknown code gets one polite refusal and nothing is stored. A current member who opens a link lands on Home.
5. **Removing a member (admin).** Confirm, then ask whether to also delete that member's chat transcripts and summaries ("Their name stays on care history."). The Users service removes them; it releases their claims and emits "member removed". On that event (subscribe through the container; tolerate a repeat) the interface:
   - clears their flow storage with `clear_chat`;
   - calls Chat's `end_member_sessions(member, purge)`, with `purge` true if the admin chose to delete their transcripts and summaries;
   - edits every message `TelegramOut` recorded with a keyboard in their chat to the stub "You are no longer a member of this household." with no buttons, through the render queue.
   The admin cannot remove themselves.
6. **My nudges (every member).** Two switches for this member only: care messages on or off (covers care messages, evening reminders and the quiet-week note), and urgent alerts on or off. One line: "The bot writes only when something needs doing."
7. **Settings (admin).**
   - City: change, or skip.
   - Times: care-round time (default 08:00), evening reminder (19:00), quiet hours (22:00–07:00), routine cut-off (20:00). A care-round time inside quiet hours is refused with the reason, and the old value is kept. One line explains that a frost alert can arrive at any hour and other urgent alerts wait for the end of quiet hours.
   - Preferred care days: weekday toggles.
   - Quiet-week note on or off (household-wide).
   - Pl@ntNet switch, shown only when its key is configured, off by default, with "While this is on, plant photos are also sent to Pl@ntNet."
   - Members and invites (step 3).
   Settings is laid out as sections so T50 can add the Art and spend-threshold sections.

## Acceptance criteria

All against the recording Telegram transport and protocol fakes.

- Onboarding completes end to end; resumed after a simulated restart mid-way, it continues at the same step; "Skip for now" at the city step stores no location and the next steps still work.
- The eight compass buttons map to 0, 45, …, 315 degrees.
- An indoor room asks direction, size and obstruction; a balcony asks exactly direction, slab above and railing (solid, glass, open), and Inventory receives those three values.
- Invites: the admin creates a link whose start parameter matches `^[A-Za-z0-9_-]{1,64}$` and is shown with a `copy_text` button; a stranger opening it becomes a helper, sees the three tour screens and lands on Home; the admin receives one "joined" message; the same link fails the second time; an expired link and a revoked link each get one refusal; the pending list shows an unused invite and Revoke removes it; a helper cannot reach invites, including by crafted callback.
- Removing a member: their flow state is gone; the Chat fake records one `end_member_sessions` call with `purge` matching the admin's choice; every recorded keyboard message in their chat is edited to the stub with no keyboard; their next message gets the stranger refusal. Delivering the "member removed" event twice changes nothing more.
- The admin is never offered "Remove" for themselves.
- My nudges changes only that member's two switches.
- Settings refuses a care-round time of 23:00 with default quiet hours and keeps 08:00; the Pl@ntNet switch is absent without a key and defaults to off with one; a helper cannot reach Settings, including by crafted callback.
- Cancel at every step leaves no flow state and exactly one live screen.
- No file outside your owned paths is changed.
- `make check-scope PKG=bot` passes.

## Out of scope

Adding plants, lazy facts, readings, Soil walk, triage, care logging, photos, editing plants (T26); care messages and alerts (T40); plant chat (T44); Help, art and stats (T50).

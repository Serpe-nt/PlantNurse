# T13 — Bot framework, registration and slots, core screens

Track: bot · Agent: dev-bot · Order: 1 · Needs merged: foundation · Builds against fakes of: services, engine, light and weather, species knowledge

## Goal

The app-like menu system every later bot task builds on: the polling runner, middlewares, SQLite flow storage, a screen framework that keeps one live screen per private chat and stays visible under pushed messages, a per-chat render queue, and the core read-only screens. Later bot tasks (T22, T26, T40, T44, T50) add features by registering into slots this task provides; they never need to edit your files.

If this brief proves too large for one session, the Lead may split it at this line: runner, middlewares, flow storage, `TelegramOut` with the render queue, and the UI kit (steps 1–7) first; then the registry with its slots and the core screens (steps 8–9).

## You own

- `bot/__init__.py` (exports `register(container)`), `bot/runner.py`, `bot/container.py`, `bot/registry.py`, `bot/storage.py`
- `bot/middlewares/**`, `bot/ui/**`, `bot/screens/__init__.py`, `bot/screens/home.py`, `plants.py`, `plant_card.py`, `rooms.py`, `today.py`
- Stub sub-packages, each only an `__init__.py` with an empty `register_bot(ext)`: `bot/flows/__init__.py`, `bot/plants/__init__.py`, `bot/nudges/__init__.py`, `bot/chat/__init__.py`, `bot/insights/__init__.py`. T22, T26, T40, T44 and T50 take these over.
- `tests/bot/conftest.py`, `tests/bot/framework/**`, `tests/bot/screens/**`

The bot package owns exactly one table, `fsm_state`. Everything else goes through the protocols in the contracts.

## Read first

`CLAUDE.md`; `docs/contracts/bot-framework.md` (registration, slots, callback prefixes: where it names something differently from this brief, the contract wins), `app.md` (`register(container)`, the supervisor, heartbeats), `domain.md` (the `fsm_state` table, DTOs, statuses, task kinds), `services.md` (Users, Household, Inventory, Tasks, Photos, MessageMap, the Actor rule and role matrix), `engine.md` (`guarded_advice`, Upcoming), `config.md` (capability flags, the Mini App URL, throttle and render-queue defaults). The recording Telegram transport and the protocol fakes in `tests/fakes/`. aiogram 3.34 docs for `Dispatcher.start_polling`, routers, `BaseStorage`, `CallbackData`, session middlewares and `TelegramRetryAfter`; the Bot API page for `editMessageMedia`, `deleteMessage` and `InlineKeyboardButton`.

## Build

1. **Runner, through `register`.** `bot.register(container)` builds the `Bot` from the container's Telegram transport and the `Dispatcher`, wires the middlewares, registers the core screens, calls `register_bot(ext)` on each sub-package in one fixed tuple (`flows`, `plants`, `nudges`, `chat`, `insights`), and hands the polling loop to the supervisor as `app.md` describes. Polling runs with aiogram's own signal handling off (`handle_signals=False`) and `allowed_updates` from `dp.resolve_used_update_types()`. A session middleware records a heartbeat after every successful `getUpdates` through the health API in `app.md`. A polling conflict (`TelegramConflictError`, HTTP 409) logs one clear line and ends the loop with an error so the supervisor exits. At start the runner sets the command list for private chats (`/start`, `/home`, `/today`, `/add`, `/help`) from one constant and, when the Mini App URL is configured, a menu button that opens it.
2. **Private chats only.** An outer middleware drops every update not from a private chat before any handler. When a `my_chat_member` update shows the bot added to a group, it sends that group exactly one "I only work in private chats" notice and leaves the group.
3. **Middlewares, in this order.**
   - **Error boundary** (outermost). Catches any exception from a handler, logs the update type, update ID, chat ID, user ID and the exception type only (never message text, captions or callback data contents beyond the prefix), sends the user one short line ("Something went wrong. Nothing was recorded twice; please try again."), and makes sure the callback was answered.
   - **Answer the callback first.** For every callback query, `answerCallbackQuery` is called before the handler runs. Handlers show feedback by redrawing the screen, never by a second answer.
   - **Throttle.** Callbacks: one per second per member; an extra tap within the second has already been answered and is ignored. Texts are never dropped: each member's texts are queued and handled one at a time, in the order received. Photos, documents and every update carrying a `media_group_id` (album parts) are exempt.
   - **Actor resolution.** Resolve the Telegram user through the Users protocol into an `Actor` (admin or helper). A stranger gets one polite refusal per day (remembered in memory only) and nothing else: no handler, no AI call, no state written. The one exception: `/start` carrying a start payload is passed to the `start_payload` slot (T22 fills it with the invite join), whatever the sender's membership.
   - **Dependency injection.** Every protocol in the contracts is available to handlers through one typed `BotDeps` object built from the container: Users, Household, Inventory, Care, Health, Notes, Tasks, Photos, MessageMap, Engine (guarded advice, can-complete, Upcoming), NudgeStore, CareAdvisor, Light, Weather (which includes geocoding), PlantIntelligence, SpeciesKnowledge, PhotoComparison, Chat, Router, LedgerQueries, Render, ArtLibrary, the events API, the state API, the clock and settings. Later tasks add nothing here.
4. **Flow storage.** An aiogram `BaseStorage` on the `fsm_state` table, so flow state, the screen record and the back stack survive a restart. A `clear_chat(chat_id)` helper removes everything stored for one chat (T22 uses it when a member is removed).
5. **Outgoing messages and the render queue.** Every message the bot sends or edits, from any sub-package and from the scheduler, goes through one `TelegramOut` service.
   - One queue per chat, processed in order. Edits to the same message coalesce to the latest requested state within one second (`render_coalesce_seconds`, default 1).
   - On `TelegramRetryAfter` the queue for that chat waits the stated `retry_after` and retries; other chats keep going.
   - It records, per chat, the highest message ID seen (from incoming updates and from its own sends) and a list of sent messages that carry an inline keyboard, with send time (kept for 30 days, at most 500 per chat), so a removed member's messages can be stubbed.
   - A send that times out (10 s, `delivery_timeout_seconds`) is reported to the caller as uncertain, not as failed.
6. **Screen framework.** A screen is a class with a name and `render(ctx) -> View`, where a `View` is HTML text, an optional photo and keyboard rows. The navigator keeps one live screen message per private chat, a back stack of at most ten entries, and these rules:
   - If the screen message is still the latest message in the chat (no message, from anyone, has a higher ID), edit it in place: text to text by `editMessageText`, photo to photo or text to photo by `editMessageMedia`.
   - Otherwise, and always for photo to text (no edit can turn a photo message into a text message), send a new screen message and retire the old one: delete it if it was sent less than 47 hours ago (Telegram allows deletion only under 48 hours), otherwise, or if deletion fails, edit it to a one-line stub ("Menu moved below.") with no buttons.
   - "Message is not modified" counts as success. "Message to edit not found" sends a new screen.
   - A photo screen whose caption would exceed 1,024 is sent as a text screen instead.
7. **Interface kit (`bot/ui/`).**
   - **Callback factories** on aiogram `CallbackData`, one per prefix registered in `bot-framework.md`. Payloads carry identifiers (plant, occurrence, nudge, page, room, photo IDs), never positions in a list, and are at most 64 bytes.
   - **Length.** One function `rendered_length(html) -> int` measures text in UTF-16 code units after HTML parsing (tags count nothing, `&amp;` counts one, an emoji outside the Basic Multilingual Plane counts two). Limits: 4,096 per message, 1,024 per caption. Every send path checks it.
   - **Escape helper.** One `esc()` for every user-supplied or model-written string.
   - **Keyboard intents.** Builders take an intent: main, done, destructive, unavailable or neutral. With the `button_styles` capability flag on, main maps to `style="primary"`, done to `"success"`, destructive to `"danger"`, unavailable to the `disabled` field; neutral has no style. With the flag off no request carries `style` or `disabled`; an unavailable button is a plain button whose callback redraws with a one-line reason. Colour is never the only signal: destructive labels name the action ("Delete photo"), unavailable labels carry a lock mark from the theme.
   - **Bottom row.** Every screen ends with one inline row: Home, Today, Add plant. Add plant opens the screen registered as `add_plant`, or is unavailable until one is registered. No reply keyboard is ever sent.
   - **Paginator** for lists (eight per page) with stable page callbacks.
   - **Theme.** The emoji vocabulary for statuses (healthy, stressed, critical, new, calibrating, archived), light verdicts (too dark, low, good, very bright, scorch risk), task kinds and the lock mark; shared phrases; date and time formatting in the household time zone ("Tue 1 Dec", "07:55").
   - **Working state.** A helper that shows a "working" line on the screen and repeats a chat action (`typing` or `upload_photo`) every four seconds until the awaited call ends, for photo routes and chat.
8. **Registration and slots (`bot/registry.py`).** Each sub-package exports `register_bot(ext: BotExtensions)`. `BotExtensions` gives access to the container and these slots:

   | Slot | Filled by | What it adds |
   |---|---|---|
   | `routers` | every sub-package | aiogram routers, included after the core routers in registration order |
   | `screens` | every sub-package | named screens any package can navigate to by name and parameters (for example `add_plant`, `triage`, `soil_walk`, `settings`, `my_nudges`, `intake_question`, `action_sheet`, `health_report`, `stats`, `help`) |
   | `home_menu` | T22, T26, T50 | Home menu entries with label, screen name, order and an admin-only flag |
   | `home_checklist` | T22, T26, T50 | async providers returning lines for Home: setup still missing, "report ready" badge |
   | `card_actions` | T26, T44, T50 | plant card buttons: key, label, intent, order, a visibility test on (actor, plant), and the screen or callback it opens |
   | `room_actions` | T26, T50 | buttons on the room view (Soil walk, map) |
   | `today_annotations` | T40 | async providers returning a line per occurrence ID ("Anna is on it", "done by Sam") |
   | `today_actions` | T26, T40 | buttons at the foot of Today |
   | `task_sheet` | T40 | when filled, a Today item opens this screen for its occurrence; when empty it opens the plant card |
   | `care_message_lines` | T50 (read by T40) | async providers returning at most one extra line each for a member's next care message (the health-report line) |
| `start_payload` | T22 | handler for `/start <payload>` |
   | `start_screen` | T22 | resolver for which screen plain `/start` opens (onboarding while setup is missing); Home when empty |
   | `text_fallbacks`, `photo_fallbacks` | T44 (text), T26 and T44 (photos) | handlers for text and photos outside any flow, each with a priority number (lower runs first, whatever the registration order); each returns whether it handled the update. With none handling, text gets the Home screen and a photo gets a pointer to Add plant |

   Unknown screen names raise in tests and fall back to Home in production. The stub sub-packages register nothing.
9. **Core screens.** Data only through protocols; no business rule in a handler. Admin-only entries are hidden from helpers; the service layer still refuses them.
   - **Home.** Counts by status, how many items are due today, the `home_checklist` lines, the `home_menu` entries, Today, Plants, Rooms, and Open app (a `web_app` button) when the Mini App URL is set.
   - **Plants.** Eight per page; filters all, needs attention, by room. Each row: status mark, name, next expected action from Upcoming.
   - **Plant card.** Latest photo if any, name, species with confidence or "Species unknown", room and spot, status, the light verdict from the Light protocol ("Light: not available yet" without a city or result), the next action from `guarded_advice` with its evidence line, then the `card_actions` buttons visible to this actor.
   - **Rooms.** Room list, then a room view listing its plants and windows, the `room_actions` buttons and "Open in app" (`web_app` button to the room) when the Mini App URL is set.
   - **Today.** What is due now, grouped by room, each with its `today_annotations` line, then **Upcoming**: the next care day with its plant count, and each plant's next expected action, from the Engine protocol. Then the `today_actions` buttons.

## Acceptance criteria

All tests run against the recording Telegram transport and protocol fakes.

- Home → Plants → Plant card → Back → Home sends one message and then only edits it.
- After the user sends a text (or a pushed message arrives) below the screen, the next navigation sends a new screen and deletes the old one; with the clock moved 48 hours past the old screen's send time, the old one is edited to the stub with no keyboard instead, and no `deleteMessage` is sent.
- Text screen → photo screen is one `editMessageMedia`; photo screen → text screen sends a new screen and retires the old; either way exactly one live screen remains.
- "Message is not modified" produces no new message; "message to edit not found" produces exactly one new screen.
- A message from a group reaches no handler; a `my_chat_member` update adding the bot to a group sends exactly one notice and one `leaveChat`.
- A stranger gets one refusal, no handler runs and nothing is written to `fsm_state`; a second message from the same stranger that day gets nothing. A stranger's `/start inv_x` reaches the `start_payload` slot.
- A helper never sees admin-only Home entries or card actions; invoking an admin callback by hand is refused by the service fake and the screen shows the refusal.
- Every callback in every test is answered, and answered before the handler's first service call (asserted on the transport's call order), including when the handler raises.
- The error boundary's log records contain the update ID and exception type and none of the message text in the test update.
- Throttle: two callbacks in the same second run one handler and answer both; an album of six photos within 200 ms reaches the photo handlers six times; three texts within one second all reach the handler, one at a time, in order.
- Every payload each callback factory can produce is at most 64 bytes, tested property-style with the maximum ID lengths in `domain.md`; no factory accepts a list position.
- `rendered_length` returns 1 for `&amp;`, 0 for tags, 2 for "🌿", and a page of 2,048 such emoji measures 4,096.
- With `button_styles` off no request contains `style` or `disabled`; with it on, main, done, destructive and unavailable map as specified; unavailable buttons carry the lock mark in both modes.
- No request in any test contains a reply keyboard; every screen's last keyboard row is Home, Today, Add plant.
- Render queue: ten edits to one message within one second produce one `editMessageText` with the last state; a `TelegramRetryAfter(3)` delays that chat's queue by three seconds (fake clock) while another chat's send goes out at once.
- Flow state and the screen record written before a simulated restart are read after it; `clear_chat` removes them.
- A test sub-package that registers a router, a card action, a Home checklist line, a Today annotation and a `start_payload` handler has all five appear without any change to T13's files.
- A polling conflict ends the polling loop with an error; a successful `getUpdates` updates the heartbeat.
- Pagination is correct with 0, 1, 8, 9 and 30 plants. A plant named `<b>x</b>` renders literally.
- Today shows Upcoming with the next care day from the Engine fake, and a Today item opens the plant card while `task_sheet` is empty.
- `make check-scope PKG=bot` passes.

## Out of scope

Onboarding, invites, members, settings (T22); intake, readings, triage, care logging (T26); nudges and action sheets (T40); plant chat (T44); images, help, stats, health report (T50). Deciding anything about care: advice, guards and windows come from the Engine and CareAdvisor protocols.

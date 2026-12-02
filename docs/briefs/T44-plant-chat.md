# T44 — Plant chat in Telegram

Track: bot · Agent: dev-bot · Order: 3 (together with T40) · Needs merged: T22, T26 · Builds against fakes of: services, nudge store, chat, router, intelligence, engine

## Goal

Talking to a specific plant's assistant from each member's own private chat: entering and leaving a plant's chat, routing every message and reply to the right plant, streaming the answer while it is written, and never letting a chat answer contradict a watering or feeding hold. Prompt assembly, routing logic, the guard check and session memory live in `ai/` behind the Chat and Router protocols; this task is the Telegram side.

## You own

- `bot/chat/**` (you take over the stub `bot/chat/__init__.py` from T13 and fill its `register_bot(ext)`)
- `tests/bot/chat/**`

You do not edit T13's, T22's, T26's or T40's files.

## Read first

`CLAUDE.md`; `docs/contracts/ai-routes.md` (the Chat protocol: turns, streamed events, the finalised answer with any guard-check correction, refusal and outage results, proposed fact updates, session end; the Router protocol and its outcomes: resolved, pick, ask, general; `resolve_suggestion`), `services.md` (MessageMap, Notes, Inventory, Care, Health, Photos), `nudges.md` (NudgeStore page rows, to know which plants a care message showed), `engine.md` (`guarded_advice`), `bot-framework.md` (slots, callback prefixes), `config.md` (the `message_drafts` capability flag, session idle time). T13's `TelegramOut`, `rendered_length`, escape helper and working state. The Bot API page for `sendMessageDraft`: confirm its parameters there before coding (at the time of writing: `chat_id` of a private chat, a non-zero `draft_id`, `text` up to 4,096 characters, `parse_mode`; changes to the same `draft_id` are animated; the draft disappears when the bot sends a message; optional `can_stop` and `keep_on_stop` exist, and you do not use them).

## Build

Slots you fill: `routers`; `card_actions` (Ask, every member); `text_fallbacks` (priority 10); `photo_fallbacks` (priority 10, handles a photo only while the member has an active plant; otherwise it declines and T26's Add plant handles it).

1. **Entering and leaving.** "Ask" on a plant card sets that plant as this member's active plant (kept in the flow storage under your own key) and shows a header message: "Talking about the Monstera. Send a message or a photo." with a Leave button. Leave clears the active plant. Each member has their own active plant and sessions; another member's chat is never affected. A session ends after 30 minutes idle or when the Chat protocol says the turn was served by a fallback model; the next message starts a new one (the protocol decides; you just pass turns).
2. **Routing.** Every text outside a flow goes to the Router with: the member, the active plant (or none), and, if the message is a reply, the plant MessageMap holds for the replied-to chat ID and message ID. A reply to an unmapped message passes instead the plants that message showed, from the NudgeStore page rows for that chat and message ID (none for the navigation screen or any other unmapped message). Outcomes:
   - **Resolved** to a plant → answer about it. If it is not the active plant (a reply to a mapped message about another plant), the answer's first line is "About the fern:" and the active plant stays as it was.
   - **Pick** → a tap-to-pick list of the router's candidates (up to four; for a reply to a care message, the plants that message showed).
   - **Ask** → "Which plant is this about?" with a paged pick from the whole roster (eight per page, T13's paginator) and "Not about one plant", which sends the message to the general assistant.
   - **General** → the general assistant; the answer is not mapped to a plant.
3. **Working state and streaming.** Show T13's working state (`typing`) from the moment a turn starts.
   - With the `message_drafts` flag on, stream partial text with `sendMessageDraft` (one non-zero `draft_id` per answer, updates at most every 700 ms, each draft within 4,096 UTF-16 units; show the first 4,000 units and "…" if longer).
   - With the flag off, or if a draft call fails, keep the typing action until the answer is final.
   - **Finalise only when the Chat protocol says the answer is final.** When the plant has a hold on watering or feeding, the protocol runs the guard check after the text is complete and may append a correction line; the final message you send includes that line. Never send a partial answer as a final message.
   - The final answer is sent with `sendMessage`, split at paragraph boundaries into parts within 4,096 UTF-16 units each, every part valid HTML (open tags closed and reopened across a split).
4. **Refusals, fallbacks and outages.** When the Chat protocol reports that a fallback model took over mid-stream, keep the partial text and continue streaming from it with the same `draft_id`. A final refusal discards the partial draft: no message carries any of its text. Send one kind message instead ("I can't help with that one. Your care log and reminders still work."). An outage gets "I can't reach my plant knowledge right now. Logging care and readings still works." Neither is mapped to a plant.
5. **Recording.** Every part of an answer about exactly one plant is recorded in MessageMap (chat ID and message ID → that plant), so a later reply routes back to it. General answers, pick lists, the header and kind messages are never recorded.
6. **Around the answer.** Under a single-plant answer:
   - **Save to notes** saves the answer text through Notes to the plant the answer was about (the confirmed plant, not the active one).
   - **Proposed fact updates** from the session summary arrive through the Chat protocol; show each as "Update: pot has no drainage hole?" with Confirm and Dismiss. Confirm applies it as the member through the protocol that owns that fact (Inventory for pot, spot and flags; Care for a reported care entry; Health for a symptom or status), then calls `resolve_suggestion(id, accepted=True)`. Dismiss calls `resolve_suggestion(id, accepted=False)`, so a dismissed suggestion does not return.
7. **A photo in chat.** While a plant is active, a photo (or an album, collected by `media_group_id`) offers "Diagnose" (opens T26's `triage` screen for that plant with the photo attached) and "Ask about this photo" (attaches it through Photos and sends the next turn with that image; the caption, if any, is the question).
8. Every callback is answered first; every user or model string goes through the escape helper; logs carry identifiers only, never the question or the answer.

## Acceptance criteria

All against the recording Telegram transport and the Chat, Router and MessageMap fakes.

- Ask sets the active plant for that member only; a second member's active plant is unchanged; Leave clears it.
- With basil active, a reply to the fern's diagnosis card is routed with the fern as the mapped plant; the answer's first line is "About the fern:"; the active plant is still basil; Save to notes on that answer attaches to the fern only.
- The same numeric message ID in two members' chats maps to two different plants, and each reply routes to its own.
- A reply to an unmapped care message is passed to the Router fake with exactly the plants that message showed; a reply to the navigation screen is passed with none and never resolves silently to a plant.
- Router "ask" with a 20-plant roster shows a paged pick of eight per page; picking a plant on page 3 answers about it; "Not about one plant" goes to the general assistant.
- Router "pick" with four candidates shows four buttons; tapping one answers about that plant.
- With drafts on, the transport records `sendMessageDraft` calls with one non-zero `draft_id`, no two within 700 ms, then one `sendMessage`; with drafts off, no `sendMessageDraft` and repeated `typing` actions.
- With a watering hold and a Chat fake that returns a correction line, the final message ends with that line and no earlier `sendMessage` for that turn exists.
- A fallback reported after two drafts continues the same `draft_id` from the partial text and ends in one final message.
- A refusal after two drafts produces no `sendMessage` containing draft text and exactly one kind message; an outage produces the outage message; neither is in MessageMap.
- A 9,000-character answer with bold spans across paragraph boundaries is sent as parts each within 4,096 UTF-16 units and each parseable as HTML; every part is in MessageMap for the plant; a general answer is not.
- A proposed pot update is applied through the Inventory fake only after Confirm, attributed to the member, followed by `resolve_suggestion(id, True)`; Dismiss applies nothing and calls `resolve_suggestion(id, False)`.
- A photo while a plant is active offers Diagnose and Ask about this photo; with no active plant the photo goes to T26's Add plant handler (a test handler at priority 50 records it).
- A stranger's message reaches neither the Router nor the Chat fake.
- `make check-scope PKG=bot` passes.

## Out of scope

Prompt assembly, cache layout, the guard check's logic, routing stages, summaries and session timing (`ai/`); the diagnosis flow itself (T26); care messages (T40).

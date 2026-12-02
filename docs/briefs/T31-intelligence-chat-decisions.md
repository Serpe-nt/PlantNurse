# T31 — Chat: sessions, the conversation store and purge, guard check, router, summaries

Track: ai · Agent: dev-ai · Order: 4 (together with T36) · Needs merged: T25 · Builds against fakes of: services, engine

## Goal

Per-plant and general chat whose cached prefix never changes inside a session and whose answers cannot contradict the guards; the router that finds the right plant at the lowest cost; the conversation store with its purge rules; and session summaries that propose fact updates for the user to confirm. T36 runs at the same time in the same worktree on separate files.

## You own

- `ai/wiring/chat.py` (your `register(container)`)
- `ai/chat.py`, `ai/sessions.py`, `ai/conversations.py`, `ai/guard_check.py`, `ai/router.py`, `ai/summarise.py`, `ai/html.py`, `ai/schemas/chat.py`
- `ai/prompts/chat_v1.md`, `ai/prompts/general_chat_v1.md`, `ai/prompts/guard_check_v1.md`, `ai/prompts/router_v1.md`, `ai/prompts/summarise_v1.md`
- `tests/ai/chat/**` (including its own `conftest.py`, `__init__.py` if the project's test layout needs it, `snapshots/`, `test_conformance_chat.py` and `test_conformance_router.py`), `tests/ai/live/test_chat_live.py`

Source paths are relative to `src/plantnurse/`. Edit nothing else: not T12's, T21's or T25's files, and not T36's files (`ai/decision.py`, `ai/compare.py`, `ai/review.py`, `ai/schemas/decisions.py`, its prompts, `ai/wiring/decisions.py`, `tests/ai/decisions/**`). If a shared file needs a change, ask under "Requests" in your report. This task writes the ai tables `conversations` and `messages`. Plants, care, readings, photos, users and the message-to-plant map belong to services; guarded advice and the job registry to the engine. Reach them only through their protocols. A column you need that does not exist goes in `package_state` and into your report.

## Read first

- `CLAUDE.md`.
- `docs/contracts/ai-routes.md` (the `Chat` and `Router` protocols, route schemas), `domain.md` (the `conversations` and `messages` tables, enums), `services.md` (Inventory, Care, Photos including the stored copy for a given size, Users; the Actor rule), `engine.md` (`guarded_advice`, holds), `app.md` (the job registry on the container), `events.md` (member removed, purge requested, plant purged), `config.md`.
- T12's gateway, layout, fence, clamp, ledger (`record_router_stage`) and fake client; T21's `ai/images.py`; T25's `ai/dossier.py` and `ai/guard_context.py`.
- The fakes in `tests/fakes/` for services and engine.
- Load the `claude-api` skill and re-read streaming, mid-conversation system messages, prompt caching (automatic caching, TTL ordering) and the `refusal` stop reason, including what happens when a fallback takes over mid-stream.

## Build

### 1. Conversation store (`ai/conversations.py`)

- One conversation per member per plant, and exactly one general conversation per member (the database enforces it with a partial unique index; get-or-create returns the existing row).
- `messages` stores each turn: role, text, image references (photo hash and size), system messages, the model that served it, a refused flag, session ID, created-at in UTC.
- **Ending a member's sessions and purge.** `end_member_sessions(member, purge)` on the `Chat` protocol first closes every live session of that member and summarises it, then, when `purge` is true, deletes that member's conversations, messages, session snapshots, pending suggestions and summaries. The bot calls it directly when a member is removed; the subscriber to the purge-requested event calls the same operation. The two must be idempotent with each other: whichever runs second finds nothing left to summarise or delete and succeeds without error or duplicate summaries. On the plant-purged event, delete that plant's conversations for every member. Care history and other members' data stay.

### 2. Chat (routes `chat`, `general_chat`; `ai/chat.py`, `ai/sessions.py`)

- **Sessions.** Each member has their own active plant (the bot holds it and passes it in), sessions and summaries; dossiers and plant facts are shared. A session is live while idle under 30 minutes.
- **Session snapshot.** When a session starts, store on the conversation the exact text of A, R, B (dossier) and S (rolling summary), plus the G that opened it. Every later turn of that session reuses these bytes. Nothing earlier in a session is ever rewritten.
- **Request.** system: A + R with a 1-hour marker; first user message: fenced B + fenced S + the first message (+ image); G as a `role: "system"` message after it; then each earlier turn as the user text and the assistant reply **as text only**; then the new user message. Top-level automatic caching with a 1-hour TTL covers the growing tail.
- **Text-only replay.** Store and replay each assistant reply as its final sanitised text. Thinking blocks are never stored for replay.
- **Mid-session changes.** Before each turn, compare the dossier hash and the plant's care-state revision with the snapshot. If either changed (a watering, a reading, a diagnosis, a move, a status change), append a system message describing the change and the current guarded advice immediately after the new user message. The snapshot and earlier messages stay byte-identical.
- **Photos in chat.** A photo is attached to the user message as the stored 1568 px copy, byte for byte. This rewrites the cached tail once; that is accepted.
- **Streaming.** Text deltas stream to the caller. Replies aim at about 1,200 characters unless asked for more, in the Telegram HTML subset; `ai/html.py` sanitises the final text to that subset (strips unsupported tags, closes open ones).
- **Guard check (route `guard_check`).** When the plant currently has a hold on watering or feeding (from `guarded_advice`), the finished answer is checked before it is finalised: input is the hold with its evidence and the answer as fenced data; output says whether the answer advises against the hold. If it does, a fixed correction line written in code is appended (for example "Note: the soil check says not to water yet."). If the guard check is refused or fails, the line is appended anyway (the non-model path). No guard check runs when there is no hold.
- **Refusals.** A final refusal discards the partial draft: the caller is told to remove what it showed, the bot shows a kind message, and neither the user message nor the draft enters the replay history (both are stored, flagged, for audit). A fallback that takes over mid-stream keeps the partial text and continues; the stored reply is the full text.
- **Fallback-served turns.** If a turn was served by a fallback model, the session ends after that turn: the turn is stored, the session is summarised, and the next message starts a fresh session with a new snapshot.
- **Outage.** `AIUnavailable` or a truncated reply returns a typed result the bot shows as a kind message; nothing enters the replay history.

### 3. Router (`ai/router.py`, route `router`)

Implements `Router`. The caller (the bot) passes: the member, the chat, the text, the active plant if any, and the reply target, which is one of: the plant the message-to-plant map tied to the replied message (the bot looks this up in services); a reply to an unmapped message, with the plants that message showed (an empty list for the navigation screen); or no reply. The router never reads the map itself.

Outcomes are exactly four: **resolved** (a plant, with the stage and the reply-override flag), **needs pick** (a short list of candidate plants), **ask** (the caller offers a pick from the whole roster), and **general** (route to `general_chat`).

| Stage | Mechanism | Tokens |
|---|---|---|
| 1 | Reply to a mapped message: that plant, for this message only; flagged as a reply override when it differs from the active plant, so the caller names the plant and leaves the active plant unchanged | 0 |
| 2 | Active plant | 0 |
| 3 | Name, nickname, species or room matched in the text (exact, then fuzzy with rapidfuzz; thresholds are starting values, marked and reported) | 0 |
| 4 | Two to four candidates: a "needs pick" result | 0 |
| 5 | No lexical candidate: the `router` route with the roster only (name, species, room, spot per plant; no dossier text), returning a plant, "general" or "ask" | small |
| 6 | Not about a specific plant: `general_chat` | — |

A reply to an unmapped message (a care message, the navigation screen) is not a signal: if the text names no plant, the result is "needs pick" limited to the plants that message showed, or "ask" when it showed none (the navigation screen); it never falls through to the active plant silently. A refused or failed stage 5 returns "ask". Every resolution records its stage through the ledger's `record_router_stage`, which keeps the counts in `package_state`.

### 4. Summaries (route `summarise`)

When a session ends (idle 30 minutes, or after a fallback-served turn), fold it into the conversation's rolling summary (about 250 tokens) and extract proposed fact updates (for example a repot date or a new symptom) as typed suggestions. Suggestions are stored as pending on the conversation, each with an ID, and returned by the `Chat` protocol for the user to confirm. `resolve_suggestion(id, accepted)` marks one accepted or dismissed; a resolved suggestion is never returned again, and a later summary that proposes the same fact update does not bring back a dismissed one. This package never applies a suggestion: the bot applies an accepted one through the protocol that owns that fact. Register a job in the job registry on the container (defined in `app.md`) that closes idle sessions every 10 minutes (starting value); the next message also closes a stale session if the job has not. On failure the old summary stays and the session is retried at the next run.

### 5. Registration and live tests

`ai/wiring/chat.py` registers `Chat`, `Router`, the summary job and the event subscribers. Live tests (marked `live`; write, do not run): a three-turn chat session where turns 2 and 3 read the cache and turn 1 writes the 1-hour entry; one guard check; one router call. Expected cost about $0.08.

## Acceptance criteria

1. Session prefix: within a session, request N with cache markers stripped is a strict prefix of request N+1, compared on the serialised wire body; this holds when a watering is logged mid-session, which appears as a new system message after the newest user message while A, R, B, S, G and every earlier turn are byte-identical.
2. Text-only replay: replayed assistant turns contain only text blocks; a scripted reply with thinking blocks is replayed without them.
3. Cache markers on chat: a 1-hour system marker and 1-hour top-level automatic caching; no other markers.
4. The opening G for a plant with a wet reading today contains the guarded advice and its evidence line in a system message, never in a user block.
5. Guard check: with a watering hold and a scripted answer that advises watering, the final answer ends with the correction line; with a compliant answer it does not; with a failing guard check the line is appended; with no hold no `guard_check` call is made.
6. A final refusal mid-stream gives the caller a discard signal and keeps the user message and draft out of the next request's replay (both stored, flagged); a scripted fallback that takes over mid-stream keeps the partial text and stores the full reply.
7. A fallback-served turn ends the session: a summary is requested and the next message starts a new session with a new snapshot.
8. After expiry the next request contains the updated summary and none of the old turns.
9. Router: tests for every stage, including two plants sharing a species word ("the fern" → needs pick), a nickname typo resolved lexically with no API call, and a positional description reaching stage 5; stage counts land in `package_state` through the ledger.
10. Reply precedence: with basil active, a reply mapped to the fern resolves to the fern with the override flag and leaves the active plant unchanged; a reply to an unmapped care message whose text names no plant gives "needs pick" limited to that message's plants and never the active plant.
11. The roster sent to the router contains no dossier text and stays under 3,000 characters for 30 plants.
12. Conversations: a member's general conversation is get-or-create and never duplicated (a second create returns the first); `end_member_sessions(member, purge=True)` summarises live sessions, then removes that member's conversations, messages, snapshots and summaries and leaves other members' data and care history; with `purge=False` it only summarises; a plant purge removes its conversations.
13. Idempotence: a direct `end_member_sessions(member, purge=True)` followed by the purge-requested event for the same member, and the same two in the opposite order, each leave the same end state, raise nothing and produce exactly one summary per session.
14. Summaries: suggestions are stored as pending with IDs and returned for confirmation; after `resolve_suggestion(id, accepted=False)` that suggestion is not returned again, even when a later summary proposes the same update; the summariser writes nothing outside the ai tables.
15. Photos in chat: a photo sent in a chat turn goes out as the identical stored 1568 px bytes from the Photos fake, and on later turns of the session it is replayed as the same bytes; apart from the appended turns, the prefix is byte-identical to the earlier request.
16. Router outcomes are only resolved, needs pick, ask and general; a reply to the navigation screen (an unmapped message showing no plants) whose text names no plant gives "ask".
17. HTML sanitiser: unsupported tags stripped and open tags closed, tested with adversarial input.
18. Injection: user text containing instruction-like phrases stays inside its fence in a user message and does not change the system blocks, the route or the model (request assertion).
19. The `Chat` and `Router` conformance suites from `tests/contracts/` pass against the real implementations, wired from `tests/ai/chat/`.
20. Wire snapshots for `chat` (turns 1 and 2), `general_chat`, `guard_check`, `router` and `summarise` are stored and pass, and for each of those routes T12's schema-walk helper finds no length or range limits in the real schema and the cache markers on the wire match the route table.
21. Every starting value you chose is marked as one and listed in your report.
22. The live tests exist, are marked `live` and skipped by default, and your report lists them with the expected cost.
23. `make check-scope PKG=ai` passes.

## Out of scope

The decision advisor, photo comparison and weekly review (T36). Telegram handling, the pick list, the streamed display and the active-plant state (bot). Looking up the message-to-plant map (services, via the bot).

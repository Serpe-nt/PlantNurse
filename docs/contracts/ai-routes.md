# AI routes, wire rules and the AI protocols

Code: `plantnurse.domain.ai` (protocols, DTOs and the route output models of §9). Implementations live in `plantnurse.ai`: route table `plantnurse.ai.routes`, gateway, layout, fence, date guard, clamp, ledger and pricing (T12); the probe `plantnurse.ai.probe` (T12); the reference replay `plantnurse.ai.reference` (T51).

The single door to the Claude API, the rules every request follows, and the seven protocols other packages use: PlantIntelligence, SpeciesKnowledge, DecisionAdvisor, PhotoComparison, Chat, Router, LedgerQueries. Only `ai/` imports the `anthropic` SDK, except `scripts/doctor.py`, which calls `plantnurse.ai.probe.check_models` (§14).

## 1. API facts this contract relies on

Confirmed 2026-12-02 against the bundled `claude-api` skill (model table cached 2026-11-03) and the live pages `platform.claude.com/docs/en/about-claude/pricing` and `.../build-with-claude/token-counting`, both fetched 2026-12-02. A dev re-checks these against the skill before writing SDK code; where the skill then differs, the skill wins and the dev reports it.

- **Models.** `claude-sonnet-5-5` and `claude-opus-5-5`, exactly these strings, no date suffix. Both: 1M context, 128K max output, 512-token minimum cacheable prefix.
- **Thinking.** Adaptive only. `thinking: {"type": "disabled"}` and `budget_tokens` return 400 on both models; `temperature`, `top_p`, `top_k` return 400; an assistant prefill returns 400; forced `tool_choice` (`any`, `tool`) returns 400. Thinking text is omitted by default (`display` not sent).
- **Effort.** `output_config.effort` in `low`, `medium`, `high`, `xhigh`, `max`. Defaults differ (Opus 5.5 `medium`, Sonnet 5.5 `high`), so it is always sent explicitly.
- **Structured outputs.** `output_config.format = {"type": "json_schema", "schema": ...}`. Unsupported in the schema: `minimum`, `maximum`, `exclusiveMinimum`, `exclusiveMaximum`, `multipleOf`, `minLength`, `maxLength`, array-size constraints, recursive schemas; every object needs `additionalProperties: false`. Works with streaming, Batches, adaptive thinking and token counting. On `refusal` or `max_tokens` the output may not match the schema.
- **Stop reasons.** `end_turn`, `max_tokens`, `stop_sequence`, `tool_use`, `pause_turn`, `refusal`. `stop_details` is set only on `refusal`; its `category` (`cyber`, `bio`, `frontier_llm`, `reasoning_extraction`, `general_harms`, …) may be null. Branch on `stop_reason`, never on `stop_details`. A refusal can come before any output (empty content) or mid-stream (partial content, to be discarded).
- **Server-side fallbacks.** Beta header `server-side-fallback-2026-07-01` with `fallbacks: "default"`. Triggers on policy declines only (never on 429, 529 or 5xx). On Sonnet 5.5 the default retries `cyber` and `frontier_llm` on `claude-sonnet-5` and does not retry `bio`, `reasoning_extraction` or `general_harms`; on Opus 5.5 it routes by category (expected targets `claude-opus-5`, `claude-opus-4-8`) and does not retry `reasoning_extraction`. Rejected on the Batches API. Served-by signal: a `fallback_message` entry in `usage.iterations` together with `stop_reason != "refusal"`; top-level `model` names the producing model; `usage.iterations` is the per-attempt billing record. A mid-stream fallback continues on the same stream, keeps the partial text and marks the boundary with a `fallback` content block. Sticky routing to the fallback model lasts about an hour.
- **Risk.** `claude-sonnet-5` (the Sonnet 5.5 fallback target) does not accept mid-conversation `role: "system"` messages, which every G-carrying request uses (§3). A fallback there may fail; the route's non-model path covers it. Do not work around it.
- **Mid-conversation system messages.** Supported on both models, no beta. Must follow a `user` message; must be the last entry or be followed by an `assistant` turn; never `messages[0]`; text only.
- **Prompt caching.** `cache_control: {"type": "ephemeral"}` (5 min) or `{"type": "ephemeral", "ttl": "1h"}`. At most 4 breakpoints. Longer TTLs must come before shorter ones. Top-level automatic caching (`cache_control` on the request) places a moving breakpoint on the last cacheable block and uses one slot. `usage.cache_creation.ephemeral_5m_input_tokens` and `ephemeral_1h_input_tokens` split writes by TTL. Caches are scoped by model; changing effort or output format invalidates the messages tier.
- **Cache diagnostics.** Beta header `cache-diagnosis-2026-04-07` on every request of a series, with `diagnostics: {"previous_message_id": <previous response id or null>}`; the response's `diagnostics` object names where two requests diverged.
- **Batches.** `client.messages.batches.create / retrieve / results`. A batch request cannot set `stream`, `speed`, `fallbacks` or `max_tokens: 0`. Results arrive in any order and are keyed by `custom_id` (`^[a-zA-Z0-9_-]{1,64}$`); result types `succeeded`, `errored`, `canceled`, `expired`; most batches finish within 1 h, at most 24 h; results kept 29 days. Batch price is 50 % of every token price (cache multipliers stack with the discount).
- **Token counting.** `client.messages.count_tokens(model=..., system=..., messages=...)`; model-specific; free, with its own requests-per-minute limit; never uses the cache. Never a local tokenizer.
- **Models API.** `client.models.retrieve(id)` costs no tokens.
- **SDK client.** Python `timeout` in seconds; `max_retries` default 2 (retries 408, 409, 429, 5xx and connection errors); per-request `client.with_options(timeout=..., max_retries=...)`; typed exceptions.

## 2. Route table

`plantnurse.ai.routes.ROUTES: Mapping[Route, RouteSpec]`, one frozen entry per `Route` value, fixed for the process lifetime. `*` marks a starting value.

```python
class RouteSpec(BaseModel):
    route: Route
    model: str
    effort: Effort
    output: Literal["structured", "text"]
    streamed: bool
    max_tokens: int
    timeout_s: float                 # SDK timeout per request; starting values
    cache_policy: CachePolicy
    image_cap: PhotoSize | None      # which stored copy callers fetch; None: no images
    prompt_name: str                 # R file stem: prompts/<prompt_name>_v<N>.md
    output_models: tuple[str, ...]   # §9 output model names; () for text routes; rescue_plan has two, by input kind
```

| Route | Model | Effort | Output | Streamed | max_tokens | Timeout* | Cache policy | Image cap | R prompt | Output model | Non-model path (refused, truncated, invalid, failed) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `identify` | `claude-sonnet-5-5` | high | structured | no | 16,000 | 120 s | `system_5m` | `px1568` | `identify` | `IdentifyOutput` | `Identification` with outcome `unknown` and the reason |
| `species_profile` | `claude-sonnet-5-5` | high | structured | yes | 32,000 | 300 s | `system_5m` | — | `species` | `SpeciesProfileOutput` | the genus seed row as an unreviewed profile, else the generic profile; flagged |
| `diagnose` | `claude-sonnet-5-5` | high | structured | no | 16,000 | 120 s | `system_5m` | `px2576` | `diagnose` | `DiagnoseOutput` | `DiagnosisUnavailable`: no actions, ask for a soil check |
| `rescue_plan` | `claude-opus-5-5` | high | structured | yes | 32,000 | 300 s | `none` | `px2576` | `rescue` | `RescueOutput`; `SecondOpinionOutput` for the second-opinion input | `RescueUnavailable`; nothing stored; the caller keeps its check-first default |
| `daily_decision` | `claude-sonnet-5-5` | low (`DAILY_DECISION_EFFORT`, set by measurement) | structured | no | 16,000 | 90 s | `system_5m` | — | `decision` | `DecisionOutput` | `AdvisorFailure`; the engine uses its estimator |
| `chat` | `claude-sonnet-5-5` | low | text | yes | 16,000 | 180 s | `system_1h_tail_1h` | `px1568` | `chat` | — | `TurnRefused` or `TurnUnavailable`; the bot shows a kind message |
| `general_chat` | `claude-sonnet-5-5` | low | text | yes | 16,000 | 180 s | `system_1h_tail_1h` | `px1568` | `general_chat` | — | as `chat` |
| `guard_check` | `claude-sonnet-5-5` | low | structured | no | 16,000 | 60 s | `system_5m` | — | `guard_check` | `GuardCheckOutput` | the code-written correction line is appended |
| `router` | `claude-sonnet-5-5` | low | structured | no | 16,000 | 30 s | `none` | — | `router` | `RouterOutput` | `Ask` |
| `summarise` | `claude-sonnet-5-5` | low | structured | no | 16,000 | 60 s | `none` | — | `summarise` | `SummariseOutput` | keep the old summary; retry at the next idle-session job run |
| `photo_compare` | `claude-sonnet-5-5` | medium | structured | no | 16,000 | 120 s | `system_5m` | `px1568` | `compare` | `CompareOutput` | `inconclusive` |
| `weekly_review` | `claude-sonnet-5-5` | medium | structured | no (optional Batch mode) | 16,000 | 120 s | `system_5m` | — | `review` | `WeeklyReviewOutput` | skip this plant this week, logged |
| `translate` | `claude-haiku-5-5` | low | structured | no | 16,000 | 60 s | `none` | — | `translate` | `TranslateOutput` | the batch is rejected; its texts stay queued, at most 3 tries (`i18n.md` §5 rule 3) |

1. Exactly these thirteen entries (`translate`: `i18n.md` §5, 2026-12-16); a test asserts every cell.
2. `max_tokens` is `DEFAULTS.ai_max_tokens_long` (32,000) on `species_profile` and `rescue_plan` and `DEFAULTS.ai_max_tokens` (16,000) on every other route. Streamed routes use the SDK stream helper and read the final message.
3. The only cell meant to move is the `daily_decision` effort: the constant `DAILY_DECISION_EFFORT` in `ai/routes.py` (starting value `low`), changed by measurement (T51 replay), never at run time. Every change is a code change to `routes.py` plus its wire snapshot.
4. Each route is its own cache family. Nothing is designed around, tested for or reported as a cache hit across routes.
5. The image cap names the `PhotoSize` the route fetches with `Photos.stored(attachment_id, size)`. The ai package never resizes or re-encodes an image; it sends the stored bytes unchanged.
6. The non-model path is what the design relies on: server-side fallbacks cover few refusal categories plant topics trip (§1). Every route behaves well when the model gives no usable answer.
7. A process-wide semaphore limits concurrent API calls to `GATEWAY_CONCURRENCY` = 4* (`ai/routes.py`).
8. Prompt files are `src/plantnurse/ai/prompts/<name>_v<N>.md`. The prompt version string is the file stem (`shared_v1`, `diagnose_v1`). A prompt change creates a new file version; the old file stays.
9. The first line of every R file is exactly `# route: <route value>` (for `rescue_plan`: `# route: rescue_plan`). The fake Claude client matches requests on this line.

## 3. Request layout and wire rules

### 3.1 Layout

```
system:    [A] shared instructions + [R] this route's prompt        <- the one explicit breakpoint (when the policy has one)
messages:  user:    [B] plant dossier (fenced) + [S] rolling summary (fenced) + images + the input
           system:  [G] today's facts and the guarded advice          (operator channel)
           ...      chat only: earlier turns as text, then the new message,
                    with a system message after it when something changed
```

1. One function in `ai/layout.py` builds every request from named parts. No other code assembles `system` or `messages`.
2. `system` is a list of exactly two text blocks, A then R. A is `prompts/shared_vN.md` (at least 600 tokens, so A + R clears the 512-token minimum); R is the route's prompt file.
3. The first `user` message holds, in this order: B (when the route has one), S (when it has one), the image blocks (base64, `media_type` from the stored copy), then the input text block. Routes without B or S omit those blocks; they never send empty blocks.
4. G is a `{"role": "system", "content": "<text>"}` message placed immediately after a `user` message. The assembler raises on any other placement (first entry, after an assistant message, two in a row).
5. A, R and B contain nothing volatile: no ISO date, written date or clock time except allow-listed stable facts (§3.6), no IDs, no counters, no "days since". JSON anywhere in a request is `canonical_json` text (sorted keys).
6. Chat routes (§7.5) only append. The assembler has no operation that rewrites an earlier part of a live session.

Parts per route:

| Route | B | S | Images | Input text | G |
|---|---|---|---|---|---|
| `identify` | — | — | 1–3 chosen photos, `px1568` | caption fenced (cap 300), or the literal `No caption.` | — |
| `species_profile` | — | — | — | the name fenced (cap 120); on regeneration also the current profile JSON (fenced, model) and the admin's note (fenced, cap 500) | — |
| `diagnose` | yes | — | 0–3 photos of the plant, `px2576` | symptoms, the member's note (fenced, cap 500), latest reading, care entries and readings of the last 14 days, the open diagnosis if any (fenced, model) | yes |
| `rescue_plan`, rescue input | yes | — | the plant's 2 latest attachments, `px2576` | the label `INPUT KIND: rescue`, the latest diagnosis content (fenced, model) | yes |
| `rescue_plan`, second-opinion input | yes | — | — | the label `INPUT KIND: second_opinion`, the reason, the full history (diagnoses, plans, recorded comparisons, status changes, readings and care since the episode began; model-written text fenced), the plan that stalled | yes |
| `daily_decision` | yes | — | — | the `EvaluationState` as canonical JSON, without its guarded advice, every user-written value fenced | yes |
| `chat` | yes | yes | 0–1 photo, `px1568` | the member's message fenced (cap 4,000) | opening G at session start; change notes after later user messages |
| `general_chat` | — | yes | — | the member's message fenced (cap 4,000) | today's facts only (no plant) |
| `guard_check` | — | — | — | the holds with their evidence (each `Hold.reason` and `Evidence.summary` fenced whole, §3.6 rule 2) and the whole finished answer fenced (model, cap 200,000, so a chat answer is never cut; QA round 9) | — |
| `router` | — | — | — | the numbered roster, fenced once as a whole (Router rule 5), and the message fenced (cap 4,000) | — |
| `summarise` | — | the old summary (fenced, model) | — | the session's turns as fenced data, text only | — |
| `photo_compare` | yes | — | exactly 2, earlier then later, `px1568` | each photo's attached date and stored view type | — |
| `weekly_review` | yes | — | — | the last 7 days: status, readings, care, symptoms, recorded comparisons, latest plan (model text fenced) | yes |

**G (today's facts).** Plain text, in this order: the household-local date (ISO) and weekday; the plant's growth season (`rest` when the current month is in the profile's `dormancy_months`, else `growing`); heating season on, off or unknown (`Weather.heating_season().on`; unknown when it raises `NotAvailable`); the weather line from `Weather.summary(local_date)` (forecast, measured inference and readings kept apart and labelled), left out when it raises `NotAvailable`; then the guarded advice from `Engine.guarded_advice(plant_id)` (or, for `daily_decision`, the copy carried in the `EvaluationState`): the allowed action, amount and technique hint, each evidence line marked fact or estimate, the holds, and any alert. Each `Evidence.summary`, `Hold.reason` and `AdviceAlert.summary` in G is fenced whole (§3.6 rule 2); names inside them are not fenced again. `general_chat`'s G carries only the date, weekday, heating season and weather line.

### 3.2 Cache markers

| Policy | Explicit marker | Top-level `cache_control` |
|---|---|---|
| `none` | none anywhere | absent |
| `system_5m` | `{"type": "ephemeral"}` on the R block only | absent |
| `system_1h_tail_1h` | `{"type": "ephemeral", "ttl": "1h"}` on the R block only | `{"type": "ephemeral", "ttl": "1h"}` |

No `cache_control` appears on A, B, S, images, inputs, G or replayed turns. Batch requests carry the same markers as the direct request would.

### 3.3 Request body

1. Top-level keys allowed and no others: `model`, `max_tokens`, `system`, `messages`, `thinking`, `output_config`, `stream` (streamed routes), `cache_control` (chat routes), `fallbacks` (direct calls), `diagnostics` (chat routes).
2. `thinking` is always exactly `{"type": "adaptive"}`.
3. `output_config` always has `effort` (the route's), and on structured routes `format: {"type": "json_schema", "schema": <wire schema>}`.
4. Never sent: `temperature`, `top_p`, `top_k`, `budget_tokens`, `thinking.type` other than `adaptive`, `thinking.display`, `tools`, `tool_choice`, `stop_sequences`, `speed`, `inference_geo`, `metadata`. The last message is never `assistant` (no prefill).
5. Direct calls (everything except Batch items) go through the beta surface with header `anthropic-beta: server-side-fallback-2026-07-01` and `fallbacks: "default"`. Chat routes add `cache-diagnosis-2026-04-07` to the same header (order: fallback, then diagnosis) and send `diagnostics: {"previous_message_id": <previous response id of this session, or null on its first turn>}`.
6. Batch items (`weekly_review` in Batch mode) carry no `fallbacks`, no beta header, no `stream`.
7. SDK surfaces used, and the only ones the fake Claude client must provide: `client.beta.messages.create` (direct, not streamed), `client.beta.messages.stream` (streamed, read with `get_final_message()`), `client.messages.batches.create`, `.retrieve`, `.results`, `client.messages.count_tokens`, `client.models.retrieve`, and `client.with_options(timeout=..., max_retries=2)` per request with the route's timeout.

### 3.4 Wire schemas and the schema hash

1. Each structured route's output model (§9) is turned into its wire schema by one function, `ai.structured.wire_schema(model) -> dict`: pydantic's JSON schema with `additionalProperties: false` on every object, every property listed in `required`, optional values as `anyOf [T, {"type": "null"}]`, no defaults, enums from the domain `StrEnum`s.
2. A schema walk (`ai.structured.check_schema(schema)`) rejects any of: `minLength`, `maxLength`, `minimum`, `maximum`, `exclusiveMinimum`, `exclusiveMaximum`, `multipleOf`, `minItems`, `maxItems`, `uniqueItems`, `minProperties`, `maxProperties`, and any recursive reference. Every real route schema passes it (each feature task tests its own; T51 tests all).
3. Ranges and lengths are enforced in code after parsing (§10, clamps), each clamp counted on the ledger row by route and field.
4. `schema_hash = content_hash(wire_schema(model))` (domain §9).
5. The response's first `text` block is parsed with the output model's `model_validate_json`.

### 3.5 Outcomes, errors and streaming

Every API call ends in exactly one outcome, checked in this order before any content is read:

| Condition | Outcome |
|---|---|
| `stop_reason == "refusal"` | `refused`; `refusal_category = stop_details.category` if `stop_details` else `None`; content never parsed |
| `stop_reason == "max_tokens"` | `truncated` |
| `stop_reason == "end_turn"`, structured route, text parses and validates | `ok` |
| `stop_reason == "end_turn"`, structured route, parse or validation fails | `invalid_output` |
| `stop_reason == "end_turn"`, text route | `ok` with the concatenated `text` blocks (thinking and fallback blocks ignored) |
| any other `stop_reason` | `invalid_output` |

- `served_model = response.model`. `fallback_served = any(it.type == "fallback_message" for it in usage.iterations or ()) and stop_reason != "refusal"`.
- When `container.ai_client` is `None` (scripts, `app.md` §4), every gateway call raises `AIUnavailable` without a request.
- SDK exceptions after the SDK's own retries: connection error, timeout, 429, 500, 529 and any other 5xx → `AIUnavailable`; 400, 401, 403, 404, 409, 413, 422 and any other 4xx → `AIRequestRejected`, logged at error level. Both subclass `AIError` (domain §4). No other exception type leaves the gateway.
- **Mid-stream.** Text deltas pass through as they arrive. A `fallback` content block during a stream is reported as a fallback notice; the partial text stays and the stream continues. A `refusal` with no fallback taking over is final: the caller discards every delta it showed.
- A refused, truncated or invalid result is never parsed as a valid answer, never cached, and never applied.
- Every outcome, including exceptions, writes one ledger row (§8).

### 3.6 Fences and the date guard

1. `fence(label, source, text, cap) -> str` returns `<data label="LABEL" source="SOURCE">ESCAPED</data>` where `source` is `user` or `model`, `&`, `<`, `>` in the value are escaped as `&amp;`, `&lt;`, `&gt;`, and a value longer than `cap` characters is cut to `cap - 1` characters plus `…`. Each truncation increments `fence_truncations:<YYYY-MM>` (§12) by label.
2. Every value a person or a model wrote goes through `fence`, in B, S, the input and G: nicknames, room names, notes, captions, chat messages, symptom notes, member display names, admin notes, species names typed by a person, model-written digests, summaries, diagnoses and plans. Code-written facts (enum values, numbers) are not fenced. The engine-built texts `Evidence.summary`, `Hold.reason` and `AdviceAlert.summary` may hold member names, so each is fenced whole as `fence("evidence", "user", text, 200)`; names inside them are not fenced separately. The router roster is fenced once as a whole (Router rule 5). Exception: the `translate` input is one `<data label="items" source="model">` element holding JSON with `<`, `>` and `&` written as JSON escapes, never cut (`i18n.md` §5), because `fence` would escape and cut the very text to be translated.
3. Caps* (characters): nickname and room name 40 (the `domain.md` §6 limits); member display name 64; species name 120; note 2,000 (the `domain.md` §6 limit; 500 for each note in B, §6); symptom note 500; admin note 500; caption 300; chat message 4,000; model-written digest (standing instructions, health digest) 600; rolling summary 1,200; router roster 3,000; evidence text 200; any other user-written field 200.
4. The date guard scans A, R and B for an ISO date, a written date (a month name with a day or year) or a clock time (`\d{1,2}:\d{2}`). A match outside the caller's declared allow-list (for example `new to the home since November 2026`) raises the internal `DateGuardViolation`. Text inside a fence is not scanned: it is stored user or model text and does not change from day to day. It never strips. Protocol methods never let `DateGuardViolation` escape: they log it at error level and take the route's non-model path.
5. A and R are byte-identical whatever the fenced values contain.

### 3.7 Images and replay

1. Images are the exact bytes of `Photos.stored(attachment_id, route.image_cap)`, never re-encoded. `image_hashes` (§5) are the `StoredImage.sha256` of those copies, in the order sent.
2. Chat replays each earlier assistant turn as one `text` block holding the stored final text. Thinking blocks, fallback blocks and model-internal blocks are never stored for replay and never sent back.
3. A photo in a chat turn is resent on later turns of the same session as the same stored bytes.

## 4. Prices and cost

Default prices in `plantnurse.domain.ai.PRICES` (`Mapping[str, ModelPrice]`, `ModelPrice{input, output, cache_write_5m, cache_write_1h, cache_read}` as `Decimal`, USD per million tokens), from the live pricing page (2026-12-02). `ai/pricing.py` computes costs with it and the LedgerQueries fake uses the same table. A price change is a contract change.

| Model | Input | Output | Cache write 5 min | Cache write 1 h | Cache read |
|---|---|---|---|---|---|
| `claude-sonnet-5-5` | 2.00 | 10.00 | 2.50 | 4.00 | 0.10 |
| `claude-opus-5-5` | 4.00 | 20.00 | 5.00 | 8.00 | 0.20 |
| `claude-sonnet-5` (fallback) | 2.00 | 10.00 | 2.50 | 4.00 | 0.20 |
| `claude-opus-5` (fallback) | 5.00 | 25.00 | 6.25 | 10.00 | 0.50 |
| `claude-opus-4-8` (fallback) | 5.00 | 25.00 | 6.25 | 10.00 | 0.50 |
| `claude-haiku-5-5` (`translate`, `i18n.md` §5) | 0.10 | 0.50 | 0.125 | 0.20 | 0.01 |

The Haiku 5.5 input and output prices are from the `claude-api` skill (2026-12-16, prompts up to 100K tokens). Its cache prices are not published there; the row uses the usual multipliers (1.25×, 2×, 0.1×). The `translate` route uses no cache marker.

1. Cost is computed per attempt and summed: for each attempt, `Σ tokens_kind × price_kind` over the five kinds, in `Decimal`, which is the cost in micro-dollars directly (tokens × USD per million tokens). A Batch call multiplies every kind by 0.5. The sum is rounded half up to an integer once per call: `cost_micros`.
2. Attempts: each entry of `usage.iterations` when present (its own model and usage), else one attempt from the top-level `usage` and `response.model`.
3. Cache writes by TTL come from `usage.cache_creation.ephemeral_5m_input_tokens` and `ephemeral_1h_input_tokens`; when the split is absent, all of `cache_creation_input_tokens` count at the TTL of the route's explicit marker.
4. An attempt whose model is not in the table contributes 0 and sets `cost_unknown` on the row; the row is still written and counted.
5. Hand-checked examples (asserted in T12 and in the LedgerQueries suite): Sonnet 5.5 with 1,000 input, 2,000 cache-write 5 min, 3,000 cache-write 1 h, 4,000 cache-read and 500 output tokens costs 24,400 micro-dollars ($0.024400); Opus 5.5 with the same counts 48,800; the Sonnet example as a Batch call 12,200; a call whose two attempts are that Sonnet usage and then that Opus usage 73,200.

## 5. The analyses cache and late results

### 5.1 Cache key

```python
cache_key = content_hash({
    "route": route.value,
    "model": requested_model,
    "effort": effort.value,
    "prompt_shared": prompt_version_shared,      # e.g. "shared_v1"
    "prompt_route": prompt_version_route,        # e.g. "diagnose_v1"
    "schema_hash": schema_hash,
    "image_hashes": list(image_hashes),          # StoredImage.sha256 of each image sent, in the order sent
    "caption_hash": hashlib.sha256(caption.encode("utf-8")).hexdigest() if caption is not None else None,
    "extra": extra_key,                          # per route, below, or None
})
```

| Route | `extra_key` | Stamp (§5.3) |
|---|---|---|
| `identify` | `None` | none |
| `diagnose` | `{"plant_id", "plant_revision", "facts_hash"}` | revision |
| `rescue_plan`, rescue input | `{"kind": "rescue", "plant_id", "episode_id"}` | episode |
| `rescue_plan`, second-opinion input | `{"kind": "second_opinion", "plant_id", "plant_revision", "reason", "history_hash"}` | episode |
| `photo_compare` | `{"plant_id", "plant_revision"}` | revision |
| `weekly_review` | `{"plant_id", "plant_revision", "week"}` (ISO week of the household-local run date, `YYYY-Www`) | revision |

- `facts_hash = content_hash({"dossier": dossier inputs_hash computed without `open_issues` (recording a diagnosis adds its issue key there, so the full hash would make a repeat of the same request always miss), "symptoms": sorted symptom values, "note": the note or None, "readings": ids of non-voided readings in the 14-day window, "care": ids of non-voided care entries in the window, "advice": guarded action and holds})`. Dates are not part of it, so an unchanged plant hashes the same on another day; a new reading changes it.
- `history_hash = content_hash` of the second-opinion input text block.
- `species_profile`, `daily_decision`, the chat routes, `guard_check`, `router` and `summarise` do not use the analyses cache.

### 5.2 Cache rules

1. A request whose key has a row in `analyses` makes no API call and returns the stored result, with its stored `applied` and `superseded` flags and `from_cache = True`. A hit never applies a result a second time.
2. Only an `ok` outcome served by the requested model (`fallback_served = False`) is written to `analyses`. Refused, truncated, invalid and fallback-served results are never written; the next request calls again.
3. A fallback-served `ok` result is still used and applied (late rules permitting); records it produces carry `analysis_id = None`. If it is late it is dropped and logged.
4. Writes are insert-or-ignore on `cache_key`, so a result delivered twice is stored once.
5. `photo_deleted`: every row whose `image_hashes` intersects the event's `blob_hashes` (the original and every derived copy) is deleted. `plant_purged`: rows with that `plant_id` go by foreign-key cascade; rows with no `plant_id` whose `image_hashes` intersect the event's `blob_hashes` are deleted. Both handlers are idempotent.

### 5.3 Late results (PLAN 9.8)

Every request about a plant is stamped when it is built.

1. **Revision stamp** (`diagnose`, `photo_compare`, `weekly_review`): the plant's `revision`. When the result returns, the plant is re-loaded through Inventory; the result is applied only if the revision is unchanged and the plant is not archived.
2. **Episode stamp** (`rescue_plan`, both inputs): the result is applied only if the plant is not archived and its status is not `healthy` (the episode is still open).
3. **Applied** means its effects happen exactly once, through the owning protocols, as the system actor: `Health.record_diagnosis`, `Health.record_plan`, `Health.record_photo_comparison`, `Health.record_review`, and the `dossiers` columns `standing_instructions` and `health_digest`. The analyses row gets `applied = True`. A repair of a stored, unapplied weekly review does not record the review again when the plant's newest review entry has the same payload and was recorded at or after the analysis was stored; it only marks the row applied (QA round 8).
4. **Not applied** means the row is written with `superseded = True` (when rule 5.2.2 allows writing), nothing else changes (no Health record, no dossier change, no status change), and the protocol returns the result with `superseded = True` and no record ID.
5. `daily_decision` is stamped by the engine (`EvaluationState.plant_revision`, `care_state_revision`); the advisor echoes the stamps and the engine applies its own late rule (engine.md).

## 6. The dossier (B)

1. Deterministic text, built by `ai/dossier.py`, in this fixed order: identity and identification confidence; species digest (classes from the profile, never numbers; marked "unreviewed" when the profile is); room and the light verdict band (`Light.light_verdict(plant_id, light_class, sun_tolerance)` from the profile; "not available" on `NotAvailable`); pot and growing medium (with the pot's width and height in cm and the plant's own height in cm when entered, owner decision 2026-12-12); health history digest (status, open diagnosis issue keys, the stored `health_digest`); care pattern (the typical interval: the median of the gaps in days between consecutive cycle starts, the `CycleHistory.watering.happened_at` values from `Care.cycles(plant_id)`, rounded half up to whole days and omitted with fewer than 2 cycles; and the medium's check kind; never "days since"); standing instructions (the stored `standing_instructions`); the 3 newest notes (`Notes.list(plant_id)`, newest first, each fenced, cap 500).
2. Every user-written and model-written field is fenced (§3.6). It passes the date guard; the only dates it may hold are allow-listed stable facts (`new to the home since <Month YYYY>`).
3. At most 3,600 characters* (the proxy for about `DEFAULTS.ai_dossier_tokens`, 900 tokens); over that, the notes are dropped first (oldest first), then the health digest is cut from its end, then the standing instructions.
4. `inputs_hash = content_hash` of every input above (as data, not text). The dossier is rebuilt exactly when `inputs_hash` differs from the stored one, and only then; `text_hash = sha256` of the text. Two builds with the same inputs on different days give the same bytes. Logging a watering changes it only when the care pattern changes; a move or a new note changes it.
5. `standing_instructions` and `health_digest` are kept across rebuilds and change only when a rescue plan or a weekly review is applied (§5.3).

## 7. Protocols

Shared imports for the code blocks below (all DTOs are frozen pydantic models; tuples for lists). `EvaluationState`, `GuardedAdvice` and `ExtraTask` are defined in `engine.md`; `DiagnosisContent`, `StagedPlan`, `SecondOpinion` and `WeeklyReview` in `services.md`.

```python
from collections.abc import AsyncIterator, Mapping
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Final, Literal, Protocol

from pydantic import BaseModel

from plantnurse.domain.actor import Actor
from plantnurse.domain.engine import EvaluationState
from plantnurse.domain.enums import (
    CachePolicy, CareKind, ComparisonOutcome, DecisionAction, Drainage, Effort, GrowingMedium, GrowthSeason,
    HumidityNeed, IssueKey, LightClass, PestType, PhotoSize, PlantStatus, PotMaterial, PotSize, ProfileLevel,
    ProfileSource, Route, RouterStage, SecondOpinionReason, SuggestionKind, SuggestionState,
    SunTolerance, SymptomKind, TaskKind, ToxicityLevel, Urgency, ViewType, WateringSensitivity,
)
from plantnurse.domain.ids import (
    AiCallId, AttachmentId, ChatMessageId, ComparisonId, ConversationId, DiagnosisId, HealthLogId, MemberId,
    PlantId, ProfileId, ProtocolId, SpeciesKey, SuggestionId,
)
from plantnurse.domain.engine import ExtraTask
from plantnurse.domain.services import DiagnosisContent, SecondOpinion, StagedPlan, WeeklyReview

AiFailureKind = Literal["refused", "truncated", "invalid_output"]
```

The `Literal` sets of this file (`AiFailureKind`, `AiErrorKind`, `ProfileFlagCode`, `InconclusiveReason`, `Identification.unknown_reason`, `IdentificationCandidate.source`, `AdvisorFailure.reason`) are types in `plantnurse.domain.ai`, not domain enums. `ai_calls.error_kind` stores the `AiErrorKind` value as text.

`AsyncAnthropic` (§14) is imported only by `plantnurse.ai.probe` and `plantnurse.ai.reference`, never by `plantnurse.domain.ai`.

## Protocol: PlantIntelligence

Provided by ai (T21 identification, composed with T25's diagnose, rescue plan, second opinion and dossier in `ai/intelligence.py`). Consumed by the bot (T26: identify, diagnose, second opinion), the care package (T34: rescue plan, second opinion), T42, T52, T53.

```python
class PlantIntelligence(Protocol):
    async def identify(
        self, attachment_ids: tuple[AttachmentId, ...], actor: Actor, caption: str | None = None
    ) -> "Identification": ...
    async def diagnose(
        self, request: "DiagnosisRequest", actor: Actor
    ) -> "DiagnosisResult | DiagnosisUnavailable": ...
    async def rescue_plan(
        self, plant_id: PlantId, episode_id: ProtocolId, actor: Actor
    ) -> "RescuePlanResult | RescueUnavailable": ...
    async def second_opinion(
        self, plant_id: PlantId, reason: SecondOpinionReason, actor: Actor
    ) -> "SecondOpinionResult | RescueUnavailable": ...
    async def dossier_text(self, plant_id: PlantId) -> "Dossier": ...
```

```python
class PhotoView(BaseModel):
    attachment_id: AttachmentId
    view_type: ViewType

class IdentificationCandidate(BaseModel):
    species_key: SpeciesKey                # normalised scientific name after synonyms (SpeciesKnowledge.resolve)
    scientific_name: str
    genus: str
    common_name: str | None
    confidence: float                      # 0..1
    features_seen: tuple[str, ...]
    look_alikes: tuple[str, ...]
    source: Literal["claude", "plantnet", "both"]

class Identification(BaseModel):
    outcome: Literal["identified", "unknown"]
    candidates: tuple[IdentificationCandidate, ...]   # 1..3, Claude's by confidence non-increasing, then Pl@ntNet-only by their score (§ Identification rule 3); () when unknown
    unknown_reason: Literal["not_identifiable", "refused", "truncated", "invalid_output"] | None  # set iff unknown
    health_observations: tuple[str, ...]
    visible_problems: bool                 # the bot offers Triage at once when True
    pot_estimate: PotSize                  # unknown when not visible
    views: tuple[PhotoView, ...]           # one per attachment, input order; unknown on the non-model path
    photo_advice: str | None               # how to take a better photo, when confidence is low
    plantnet_consulted: bool
    from_cache: bool
    served_model: str | None               # None when no API call returned a result

class DiagnosisRequest(BaseModel):
    plant_id: PlantId
    attachment_ids: tuple[AttachmentId, ...] = ()     # 0..3 photos of this plant
    symptoms: tuple[SymptomKind, ...] = ()
    note: str | None = None                           # the member's words

class DiagnosisResult(BaseModel):
    kind: Literal["diagnosed"]
    plant_id: PlantId
    content: DiagnosisContent              # services.md; typed actions, issue key, follow-up, pest type, risks, staged plan
    confidence: float                      # 0..1, the model's stated confidence
    diagnosis_id: DiagnosisId | None       # None only when superseded
    superseded: bool
    from_cache: bool
    served_model: str

class DiagnosisUnavailable(BaseModel):
    kind: Literal["could_not_diagnose"]
    plant_id: PlantId
    reason: AiFailureKind
    ask_soil_check: bool                   # always True

class RescuePlanResult(BaseModel):
    kind: Literal["rescue_plan"]
    plant_id: PlantId
    episode_id: ProtocolId
    summary: str
    plan: StagedPlan                       # services.md; standing_instructions is the dossier digest
    health_log_id: HealthLogId | None      # None only when superseded
    superseded: bool
    from_cache: bool
    served_model: str

class SecondOpinionResult(BaseModel):
    kind: Literal["second_opinion"]
    plant_id: PlantId
    reason: SecondOpinionReason
    opinion: SecondOpinion                 # services.md: diagnosis_holds, revised_cause, revised_plan, notes
    health_log_id: HealthLogId | None      # None only when superseded
    superseded: bool
    from_cache: bool
    served_model: str

class RescueUnavailable(BaseModel):
    kind: Literal["unavailable"]
    plant_id: PlantId
    reason: AiFailureKind

class Dossier(BaseModel):
    plant_id: PlantId
    text: str
    text_hash: str
    inputs_hash: str
    built_at: datetime
```

Rules:

1. **Errors, all methods.** Outage (`AIUnavailable`) and configuration faults (`AIRequestRejected`) propagate to the caller; refusal, truncation and invalid output never raise and return the typed non-model result. `NotFound` for an unknown plant or attachment; `PermissionDenied` for `STRANGER`.
2. **identify.** 1 to 3 attachment IDs, distinct, else `ValidationFailed("attachment_ids", ...)`. Any member or the system actor. Sends the `px1568` copies in the given order with the fenced caption. `identified` with no candidate after clamping becomes `unknown` with `not_identifiable`. Refused, truncated and invalid give `unknown` with that reason, `views` all `unknown`, `visible_problems = False`, `pot_estimate = unknown`. Cached by §5 (same ordered images and caption: one API call; another order, caption, effort or prompt version: a new call). After an `ok` result, each attachment whose stored view type is `unknown` gets the model's view type through `Photos.set_view_type` (system actor, no event; `services.md`). The attachments may not be linked to a plant yet: intake adds them with `Photos.add(..., plant_id=None)` and links them with `Photos.link` once the member confirms; `identify` never creates a plant.
3. **Pl@ntNet.** Consulted only when `Settings.has_plantnet_key` is true (`PLANTNET_API_KEY` set, `config.md`) and `Household.settings().plantnet_on` is true, both read at the moment of dispatch; otherwise no photo leaves the server for it and `plantnet_consulted = False`. Its answer is merged into `candidates` by genus (`source` `both` on agreement, `plantnet` for a genus only it names), still at most 3, best first. Pl@ntNet answers are not cached. A Pl@ntNet failure is logged and ignored. A Claude candidate becomes `both` only when the Pl@ntNet hit of its genus scores at least `MIN_SCORE`, the floor already used for Pl@ntNet-only candidates; Pl@ntNet-only candidates come after every Claude candidate, ordered by their own score, and are never ranked against Claude confidences. The whole Pl@ntNet call, from waiting for a free slot to the last byte, is bounded at 20 s (owner decision 2026-12-13, final QA round); past it, it counts as a failure (owner decision 2026-12-13, QA round).
4. **diagnose.** Any member or the system actor. 0 to 3 attachments, each of this plant, else `ValidationFailed`. Sends `px2576` copies, B, the input and G (§3.1). The prompt tells the model to look for causes before adjusting watering. On `ok` and applied (§5.3), it records through `Health.record_diagnosis(SYSTEM, plant_id, content, analysis_id=<the analyses row, or None when fallback-served>)` and returns the `diagnosis_id`; this package creates no task (the engine creates the follow-up from `diagnosis_recorded`). A cache hit returns the `diagnosis_id` already recorded for that analysis (looked up with `Health.diagnoses(plant_id)` by `analysis_id`) and records nothing. Non-model path: `DiagnosisUnavailable`, nothing recorded.
5. **Typed actions.** `content.actions` carry `DiagnosisAction` values so callers pass watering and feeding through `guarded_advice` without parsing prose. `content.issue_key` is from the closed `IssueKey` set; `content.follow_up` has `due_in_days` (1–30) and an `ObservationKind`; `content.pest_type` is set when a cause is `pests`; `content.staged_plan` is present for a plant that is or would become stressed.
6. **rescue_plan.** Admin or system actor, else `PermissionDenied`. Opus route, no cache marker, one-shot: never a continuation of another conversation, never carrying earlier assistant content. Cached by `(plant_id, episode_id)`: a second call for the same episode makes no API call and returns the stored result (with its `health_log_id`). Applied (§5.3 episode stamp) means `Health.record_plan(SYSTEM, plant_id, PlanKind.rescue, plan, diagnosis_id=<open diagnosis or None>, protocol_id=episode_id)` and the dossier's `standing_instructions` set to `plan.standing_instructions` (fenced, cap 600 when it enters B). Non-model path: `RescueUnavailable`, nothing stored; a later call for the same episode calls again.
7. **second_opinion.** Admin or system actor, else `PermissionDenied`. Same route and R as the rescue plan with the second-opinion input (open diagnosis, the latest plan from `Health.latest_plan`, the full history). The episode and its start come from `CareAdvisor.recovery_episode(plant_id)` (`episode_id`, `started_at`): the history runs from `started_at` to now (plans from `Health.plans(plant_id, since=started_at)`); with no active episode it covers the last 28 days* (`ai/intelligence.py`). `opinion.diagnosis_holds = False` requires `revised_cause`, else the output is `invalid_output`. Applied (episode stamp with that `episode_id`, or the revision stamp when there is no active episode) means `Health.record_plan(SYSTEM, plant_id, PlanKind.second_opinion, opinion, diagnosis_id=<open diagnosis or None>, protocol_id=<that episode_id or None>)`; when `opinion.revised_plan` is set it also replaces the dossier's `standing_instructions`. Cached by §5 like the rescue plan.
8. **dossier_text.** Returns the current dossier (§6), rebuilding it first when its inputs hash changed. Read-only for callers; no API call. When the date guard refuses the rebuild, it logs at error level (identifiers only) and returns the stored dossier, or raises `NotAvailable` when none is stored; `DateGuardViolation` never escapes.
9. Every result about a plant reflects §5.3: `superseded = True` means nothing was recorded and the record ID is `None`.

Conformance (`PlantIntelligenceConformance`; arrange: §13):

1. A scripted `identified` answer with candidates of confidence 0.4, 0.9 and 0.6 returns `outcome == "identified"` with three candidates ordered 0.9, 0.6, 0.4.
2. A scripted `unknown` answer returns `outcome == "unknown"`, no candidates, reason `not_identifiable`.
3. A scripted refusal, `max_tokens` and invalid output each return `unknown` with reason `refused`, `truncated`, `invalid_output`; none raises.
4. With the client unavailable, `identify` and `diagnose` raise `AIUnavailable`.
5. The same attachments and caption twice make one `identify` API call; the second result has `from_cache = True`. The same attachments in reverse order make a second call.
6. `identify` with no attachment or four raises `ValidationFailed`; a stranger gets `PermissionDenied`.
7. A scripted diagnosis returns `DiagnosisResult` with a `diagnosis_id`, its `content.issue_key` and `content.actions` equal to the scripted ones, and exactly one diagnosis recorded for the plant.
8. `diagnose` twice with unchanged facts makes one API call and records one diagnosis; after a new reading on the plant, a third call makes a second API call.
9. A refused diagnosis returns `DiagnosisUnavailable` with `ask_soil_check = True` and records nothing.
10. `rescue_plan` by the system actor returns a plan with the scripted stages and records one rescue plan; a second call for the same episode makes no API call and returns the same `health_log_id`; a helper gets `PermissionDenied`; a refusal returns `RescueUnavailable` and records nothing.
11. `second_opinion` is refused for a helper and allowed for the admin and the system actor.
12. `dossier_text` twice with nothing changed returns identical `text` and `text_hash`; for an unknown plant it raises `NotFound`.

## Protocol: SpeciesKnowledge

Provided by ai (T21, `ai/species.py`). Consumed by the engine (T30: class, sensitivity, feeding months, misting, dormancy for the evaluation state), care (T34: classes, sun tolerance, crown-rot and water-quality marks, dormancy, `min_temperature_c` for outdoor alerts; the generic profile for plants without species), the bot (T13, T26, T50: card, intake, "This profile looks wrong"), the web package (T33: `light_class`, `sun_tolerance`, `reviewed`, `source`; thresholds are estimates when not reviewed or generic), render (via callers), T42, T52, T53.

```python
class SpeciesKnowledge(Protocol):
    async def resolve(self, name: str) -> SpeciesKey | None: ...
    async def get(self, species_key: SpeciesKey) -> "SpeciesProfile | None": ...
    async def get_or_create(self, name: str) -> "SpeciesProfile": ...
    async def regenerate_with_note(self, name: str, note: str, actor: Actor) -> "SpeciesProfile": ...
    def generic_profile(self) -> "SpeciesProfile": ...
```

```python
ProfileFlagCode = Literal[
    "out_of_bounds",            # a numeric field outside its bound; replaced by the seed or generic value
    "seed_watering_differs",    # watering sensitivity differs from the genus seed row
    "seed_light_differs",       # light class more than one class away from the seed row
    "toxicity_raised_to_seed",  # the model's toxicity was milder than the seed's; the seed's is stored
    "generation_refused",       # the model refused; this is the seed or generic fallback
    "generation_failed",        # truncated, invalid or unavailable; this is the seed or generic fallback
    "not_recognised",           # the model did not recognise the name; generic values stored under the key
]

class ProfileFlag(BaseModel):
    code: ProfileFlagCode
    field: str | None                      # the SpeciesProfile field concerned, when one

class SeasonalInterval(BaseModel):
    season: GrowthSeason
    days: int

class Toxicity(BaseModel):
    cats: ToxicityLevel
    dogs: ToxicityLevel
    children: ToxicityLevel
    note: str | None

class CommonProblem(BaseModel):
    symptom: SymptomKind
    likely_causes: tuple[IssueKey, ...]

class SpeciesProfile(BaseModel):
    species_key: SpeciesKey                # the profile's own key: the genus alone at genus level
    profile_id: ProfileId | None           # None for the built-in generic and for unstored fallbacks
    version: int                           # 1, 2, ... per key; 0 for the built-in generic
    level: ProfileLevel
    source: ProfileSource
    reviewed: bool                         # False: callers label thresholds from it as estimates
    flags: tuple[ProfileFlag, ...]
    scientific_name: str | None
    common_name: str | None
    light_class: LightClass
    sun_tolerance: SunTolerance
    watering_sensitivity: WateringSensitivity
    base_intervals: tuple[SeasonalInterval, ...]   # exactly two: growing, then rest
    watering_method: str
    amount_guidance: str                   # by pot size, as text
    water_quality_sensitive: bool
    water_quality_note: str | None
    humidity_need: HumidityNeed
    misting_helps: bool
    min_temperature_c: float
    max_temperature_c: float
    frost_tender: bool
    feeding_months: tuple[int, ...]        # 1..12, ascending, distinct
    feeding_interval_days: int | None
    repot_interval_months: int | None
    dormancy_months: tuple[int, ...]       # 1..12, ascending, distinct
    dormancy_signs: str | None
    pests: tuple[PestType, ...]
    toxicity: Toxicity
    crown_rot_prone: bool                  # care's technique: bottom watering
    common_problems: tuple[CommonProblem, ...]
    recovery_signs: tuple[str, ...]
    created_at: datetime | None            # None for the built-in generic
```

Rules:

1. **Keys.** `normalise(name)` (pure, in `ai/species.py`): Latin letters lose their accents (NFKD), letters of other scripts are kept (QA round 5, 2026-12-16), lower case, quoted cultivar names and the hybrid sign removed, words after the species epithet dropped (`var.`, `subsp.`, cultivars), single spaces; the result is genus or genus plus epithet. `resolve(name)` returns `normalise(name)` after the synonym map (`species_synonyms`), or `None` when nothing is left. `sansevieria trifasciata` and `dracaena trifasciata` resolve to `dracaena trifasciata`. Callers store the resolved key on the plant (`Inventory.set_species`).
2. **Profile key.** A resolved key maps to its profile key: the genus alone, unless the genus seed row says care differs by species, then genus plus epithet. `get(key)` and `get_or_create(name)` apply this mapping, so two species of a genus whose seed row says care does not differ share one profile.
3. **get** is read-only: the current version for the profile key, or `None` when none is stored. It never calls the API. Callers with `None` (or a plant without species) use `generic_profile()`.
4. **get_or_create** returns the current version, or generates one (route `species_profile`, streamed) and stores it as version 1 with `source = generated`. Concurrent calls for the same profile key make one API call. An empty name after normalisation raises `ValidationFailed("name", "empty")`.
5. **Bounds** (code, starting values in `ai/species_bounds.py`): base interval 2–60 days, `min_temperature_c` −20 to 20, `max_temperature_c` 15 to 45, feeding interval 7–120 days, repot interval 6–60 months, months 1–12. A value outside its bound is rejected (not clamped), replaced by the seed or generic value, and flagged `out_of_bounds` with the field.
6. **Seed check.** The genus seed table (`ai/data/genus_seed.csv`: genus, light class, sun tolerance, watering sensitivity, toxicity to cats, dogs and children, care differs by species, source, reviewed) is compared with every generated profile: watering sensitivity differs → `seed_watering_differs`; light class more than one class away (in `LightClass` order) → `seed_light_differs`; any toxicity milder than the seed's (`non_toxic < mild < toxic`; `unknown` counts as toxic) → the seed's value is stored and `toxicity_raised_to_seed`.
7. **reviewed** is True only when the genus seed row exists with `reviewed = true` and the profile has no flags. The generic profile is never reviewed.
8. **Non-model path.** A refusal stores the fallback (the seed row's classes and toxicity over the generic values, `source = seed`; or the generic values with `source = generic` when there is no seed row) as the current version, flagged `generation_refused`. Truncated or invalid output does the same with `generation_failed`. `AIUnavailable` returns that fallback flagged `generation_failed` with `profile_id = None` and stores nothing, so the next call tries again. `get_or_create` never raises an `AIError`. The model answering `recognised = false` stores the generic values under the key, flagged `not_recognised`.
9. **Light.** The model never supplies light numbers. `light_class` and `sun_tolerance` are plain typed fields on every profile, including the generic and fallbacks; light queries take them as arguments.
10. **generic_profile()** (sync, no I/O) returns the built-in conservative profile: `species_key = "unknown houseplant"`, version 0, `level = genus`, `source = generic`, `reviewed = False`, no flags, `light_class = bright_indirect`, `sun_tolerance = low`, `watering_sensitivity = average`, base intervals growing 8 and rest 12, `watering_method = "Check the soil first; water when the top third is dry, then let it drain."`, `humidity_need = medium`, `misting_helps = False`, temperatures 10 to 30 °C, `frost_tender = True`, feeding months 4–9 every 30 days, repot every 24 months, no dormancy, no pests, toxicity `unknown` for cats, dogs and children, `crown_rot_prone = False`, `water_quality_sensitive = False`. All values are starting values.
11. **regenerate_with_note** is the only regeneration entry point. Admin only, else `PermissionDenied`. `note` empty or over 500 characters → `ValidationFailed("note", ...)`. It sends the current profile and the note, both fenced, and stores the answer as the next version (the old one stays as history with `superseded_at` set). A refusal or failure raises `Refused("regeneration_failed", detail=<reason>)` and changes nothing; `AIUnavailable` propagates.
12. **Events.** Every newly stored current version emits `species_profile_changed {species_key, version, reason}` in the same transaction (§12): `reason` is `generated` for a model-generated profile, `seed_loaded` for a stored seed or generic fallback (rule 8), `regenerated` for `regenerate_with_note`.
13. **Synonyms** load idempotently from `ai/data/synonyms.csv` into `species_synonyms` before the first protocol call is served.

Conformance (`SpeciesKnowledgeConformance`):

1. `get` for a key never created returns `None` and makes no API call.
2. `get_or_create("Monstera deliciosa")` with a scripted profile returns a profile with typed `light_class`, `sun_tolerance` and `watering_sensitivity` equal to the scripted ones; `get` on `resolve("Monstera deliciosa")` then returns the same `version` with no further API call.
3. `get_or_create("Sansevieria trifasciata")` then `get_or_create("Dracaena trifasciata")` return the same `species_key` and make one API call.
4. `generic_profile()` matches rule 10 field by field.
5. A scripted refusal returns a profile with `reviewed = False`, `source` in (`seed`, `generic`) and a `generation_refused` flag; no exception.
6. `regenerate_with_note` by a helper raises `PermissionDenied`; with a 501-character note `ValidationFailed`; by the admin it returns `version` one higher, `get` returns that version, and one `species_profile_changed` event with `reason = "regenerated"` exists.
7. `resolve("  ")` returns `None`; `get_or_create("  ")` raises `ValidationFailed`.

## Protocol: DecisionAdvisor

Provided by ai (T36, `ai/decision.py`). Consumed by the engine's morning evaluation and re-evaluations (T30), T42.

```python
class DecisionProposal(BaseModel):
    kind: Literal["proposal"]
    plant_id: PlantId                  # echoed from the state
    local_date: date                   # echoed
    plant_revision: int                # echoed
    care_state_revision: int           # echoed
    action: DecisionAction             # before guards; the engine guards it
    due_in_days: int                   # 0 is today
    urgency: Urgency
    amount_ml: int | None
    technique_hint: str | None
    reason: str                        # one line
    confidence: float
    review_in_days: int
    extra_tasks: tuple[ExtraTask, ...] # engine.md ExtraTask; chore kinds only
    status_suggestion: PlantStatus | None
    question: str | None
    clamped_fields: tuple[str, ...]    # fields clamped by the advisor, in clamp order
    served_model: str
    fallback_served: bool
    ai_call_id: AiCallId

class AdvisorFailure(BaseModel):
    kind: Literal["failure"]
    plant_id: PlantId
    local_date: date
    reason: Literal["refused", "truncated", "invalid_output", "unavailable", "rejected"]
    refusal_category: str | None
    ai_call_id: AiCallId | None        # None only if no ledger row could be written

class DecisionAdvisor(Protocol):
    async def advise(self, state: EvaluationState) -> DecisionProposal | AdvisorFailure: ...
```

Rules:

1. One call to `advise` makes exactly one `daily_decision` API call; there is no advisor-side cache (the engine skips unchanged plants by input hash).
2. Request: A + R with one 5-minute marker; user: the dossier B (`dossier_text(state.plant_id)`) and the state as canonical JSON (every user-written value, `notes` included, fenced; `guards` and `humidity_need` left out (owner decision 2026-12-15, QA round 3 choices)); G: today's facts and `state.guards` with its evidence and estimates. `advise` never calls the Engine. Two requests for the same plant on different days are byte-identical through B.
3. The prompt states the settled care rules (only the latest reading in the current cycle counts; stressed, critical, new and calibrating plants are checked before watering; a wet reading in the last 24 hours blocks watering; never water within 12 hours of a watering) and asks for the day care is needed, not "soon".
4. **Clamps** (code, each counted on the ledger row and listed in `clamped_fields`; starting values): `reason` to 140 characters, cut at a word with `…`; `question` to 200, same way; `due_in_days` 0–30; `review_in_days` 1–14; `amount_ml` 0–5,000; `confidence` 0–1; `technique_hint` and each `extra_tasks` entry's `note` to 300 characters, cut at a word with `…` (QA round 8); `extra_tasks`: entries whose kind is not in `CHORE_KINDS` (`plantnurse.domain.enums`, `domain.md` §2: `rotate`, `clean_leaves`, `feed`, `mist`, `humidity_care`, `pest_check`, `repot_check`) dropped, then at most 3 kept, each `due_in_days` 0–30; each kept entry becomes an `ExtraTask` (`engine.md`, whose validator accepts chore kinds only, so the output model `DecisionOutput` uses `ExtraTaskOut`). Field names in `clamped_fields`: `reason`, `question`, `due_in_days`, `review_in_days`, `amount_ml`, `confidence`, `technique_hint`, `extra_tasks`, `extra_tasks.kind`, `extra_tasks.due_in_days`, `extra_tasks.note`. The engine applies its guards, status caps and its own clamps afterwards and adds its clamps to the stored decision.
5. `advise` never raises an `AIError`: refused, truncated, invalid output, `AIUnavailable` (reason `unavailable`) and `AIRequestRejected` (reason `rejected`, logged at error level) return `AdvisorFailure`. Other exceptions (bugs) propagate; the engine gives that plant its failure default.
6. A fallback-served answer is a normal proposal with `fallback_served = True`.
7. Concurrency and order (one call first, then four at a time) are the engine's; the gateway semaphore (§2.7) also applies.

Conformance (`DecisionAdvisorConformance`):

1. A scripted in-range decision returns a `DecisionProposal` whose decision fields equal the scripted values and whose `plant_id`, `local_date`, `plant_revision` and `care_state_revision` equal the state's; `clamped_fields == ()`.
2. Scripted refusal, `max_tokens` and invalid output return `AdvisorFailure` with reason `refused`, `truncated`, `invalid_output`; with the client unavailable, reason `unavailable`. None raises.
3. Two calls with the same state make two API calls.

## Protocol: PhotoComparison

Provided by ai (T36, `ai/compare.py`). Consumed by the bot's photo-request sheet (T40), T52, T53. The care package reads outcomes from Health, never from here.

```python
InconclusiveReason = Literal[
    "views_differ", "symptom_hidden", "other",          # the model's reasons
    "no_earlier_photo",                                 # nothing to compare with; no API call
    "refused", "truncated", "invalid_output", "unavailable",
]

class ComparisonResult(BaseModel):
    plant_id: PlantId
    earlier_attachment_id: AttachmentId | None          # None only with no_earlier_photo
    later_attachment_id: AttachmentId
    outcome: ComparisonOutcome
    evidence: str                                       # visible evidence; "" on a non-model inconclusive
    inconclusive_reason: InconclusiveReason | None      # set iff outcome is inconclusive
    retake_hint: str | None                             # the model's retake advice when it answered inconclusive, else None
    comparison_id: ComparisonId | None                  # set iff recorded through Health
    superseded: bool
    from_cache: bool

class PhotoComparison(Protocol):
    async def compare(
        self,
        plant_id: PlantId,
        later_attachment_id: AttachmentId,
        earlier_attachment_id: AttachmentId | None = None,
    ) -> ComparisonResult: ...
```

Rules:

1. Both attachments must belong to `plant_id`, else `ValidationFailed("attachment_id", "other_plant")`; the earlier must be attached before the later, else `ValidationFailed("earlier_attachment_id", "not_earlier")`. `NotFound` for an unknown plant or attachment.
2. With `earlier_attachment_id = None` the ai picks the latest attachment of the plant attached before the later one with the same stored view type; when the later one's view type is `unknown` or none matches, the latest earlier attachment of any view type. With no earlier attachment: `inconclusive`, `no_earlier_photo`, no API call.
3. Sends the two `px1568` copies, earlier then later. Cached by §5 with the ordered pair as the image key; a repeat makes no API call and records nothing new.
4. "Same" claims stability and needs comparable views; when views cannot be compared (whole plant against a single-leaf close-up, lighting that hides the symptom) the model answers `inconclusive` with a reason and the retake to ask for.
5. `better`, `same` and `worse`, when applied (§5.3 revision stamp), are recorded once through `Health.record_photo_comparison(SYSTEM, plant_id, earlier_id, later_id, outcome, evidence, analysis_id=<the analyses row, or None when fallback-served>)`, which returns the `comparison_id`. `inconclusive` is returned and recorded nowhere, changes nothing and carries no status suggestion; both photos stay on the timeline.
6. After an `ok` answer, either attachment whose stored view type is `unknown` gets the model's view type through `Photos.set_view_type` (system actor).
7. `compare` never raises an `AIError`: refused, truncated, invalid output and `AIUnavailable` give `inconclusive` with that reason and `retake_hint = None` (the bot offers Retake for every inconclusive), nothing recorded.

Conformance (`PhotoComparisonConformance`):

1. A scripted `better` returns `outcome == better`, a `comparison_id`, and exactly one comparison recorded for the plant.
2. A scripted `inconclusive` returns `comparison_id = None`, an `inconclusive_reason`, and records nothing.
3. A scripted refusal and an unavailable client each return `inconclusive` with reason `refused` and `unavailable`, record nothing and raise nothing.
4. Comparing the same pair twice makes one API call and records one comparison.
5. A plant with one photo, compared with `earlier_attachment_id = None`, returns `no_earlier_photo` with no API call.
6. With `earlier_attachment_id = None` and earlier photos of view types `whole_plant` (older) and `close_up` (newer), a `whole_plant` later photo is compared with the older `whole_plant` one.
7. An attachment of another plant raises `ValidationFailed`.

## Protocol: Chat

Provided by ai (T31, `ai/chat.py`, `ai/sessions.py`, `ai/conversations.py`, `ai/guard_check.py`, `ai/summarise.py`). Consumed by the bot (T44: turns, suggestions; T22 may call `end_member_sessions` directly), T53. The ai package also calls `end_member_sessions` from its own `member_removed` and `purge_requested` subscribers (§12).

```python
class ChatTurnRequest(BaseModel):
    plant_id: PlantId | None               # None: the general assistant (route general_chat)
    text: str                              # the member's message (for a photo turn: the caption, or "")
    attachment_id: AttachmentId | None = None   # a photo of plant_id already attached through Photos

class TextDelta(BaseModel):
    kind: Literal["delta"]
    text: str                              # raw model text as generated; may hold partial HTML

class FallbackNotice(BaseModel):
    kind: Literal["fallback"]
    served_model: str                      # a fallback took over mid-stream; earlier deltas stay

class PlantFactPayload(BaseModel):         # exactly one field is set
    pot_size: PotSize | None = None
    pot_diameter_cm: float | None = None
    pot_material: PotMaterial | None = None
    drainage: Drainage | None = None
    saucer: bool | None = None
    medium: GrowingMedium | None = None
    near_radiator: bool | None = None
    rain_exposed: bool | None = None
    canopy_width_m: float | None = None

class CareEntryPayload(BaseModel):         # a care entry the member reported in chat
    care_kind: CareKind
    happened_on: date | None               # household-local; None when no day was given (then no Confirm, Chat rule 17)
    note: str | None

class SymptomPayload(BaseModel):
    symptom: SymptomKind
    note: str | None

class StatusPayload(BaseModel):
    status: PlantStatus
    reason: str

class Suggestion(BaseModel):
    suggestion_id: SuggestionId
    member_id: MemberId
    plant_id: PlantId                      # suggestions come only from plant conversations
    kind: SuggestionKind                   # plant_fact, care_entry, symptom, status: matches the payload type
    payload: PlantFactPayload | CareEntryPayload | SymptomPayload | StatusPayload
    state: SuggestionState
    created_at: datetime
    resolved_at: datetime | None

class TurnFinal(BaseModel):
    kind: Literal["final"]
    conversation_id: ConversationId
    message_id: ChatMessageId              # the stored answer (chat_messages row); answer_text reads it
    plant_id: PlantId | None
    text: str                              # sanitised Telegram HTML, including any correction line
    correction_appended: bool
    served_model: str
    fallback_served: bool
    session_ended: bool                    # True after a fallback-served turn: the next message starts a new session
    suggestions: tuple[Suggestion, ...]    # pending suggestions of this conversation created since the previous turn

class TurnRefused(BaseModel):
    kind: Literal["refused"]
    refusal_category: str | None           # discard every delta shown for this turn

class TurnUnavailable(BaseModel):
    kind: Literal["unavailable"]
    reason: Literal["unavailable", "truncated"]

ChatEvent = TextDelta | FallbackNotice | TurnFinal | TurnRefused | TurnUnavailable

class EndSessionsResult(BaseModel):
    sessions_summarised: int
    conversations_deleted: int

class Chat(Protocol):
    def turn(self, request: ChatTurnRequest, actor: Actor) -> AsyncIterator[ChatEvent]: ...   # async generator
    async def end_member_sessions(self, member_id: MemberId, purge: bool) -> EndSessionsResult: ...
    async def pending_suggestions(self, member_id: MemberId) -> tuple[Suggestion, ...]: ...
    async def resolve_suggestion(self, suggestion_id: SuggestionId, accepted: bool, actor: Actor) -> Suggestion: ...
    async def answer_text(self, message_id: ChatMessageId, actor: Actor) -> str: ...
```

Rules:

1. **turn** yields zero or more `TextDelta` and `FallbackNotice` events, then exactly one terminal event (`TurnFinal`, `TurnRefused` or `TurnUnavailable`), last. `PermissionDenied` (stranger or system actor), `NotFound` (plant or attachment) and `ValidationFailed` (attachment of another plant; photo with `plant_id = None`; empty text without a photo) are raised before the first event. Turns of one conversation are serialised.
2. **Conversations.** One per member per plant and exactly one general conversation per member; get-or-create never duplicates (partial unique indexes, domain §7). Each member has their own sessions and summaries; dossiers and plant facts are shared.
3. **Sessions.** A session is live while its last activity is less than `DEFAULTS.ai_session_idle` (30 min) old. The first turn after that starts a new session; a stale session not yet summarised is summarised first. At session start the exact text of A, R, B and S and the opening G are stored on the conversation (`conversations.session` with the dossier hash, the plant's `care_state_revision` and the start time) and reused byte for byte for every turn of the session, even if a prompt file version changes meanwhile. A session whose first turn is refused or unavailable (rules 8 and 10) ends at once without a summary; the member's next message starts a new session with a fresh snapshot.
4. **Request** (route `chat`, or `general_chat` without a plant): system A + R with the 1-hour marker; first user message: B, S, the first message (+ image); the opening G; then each earlier turn of the session as the user text (+ its image) and the assistant reply as one text block; then the new user message; then, when the dossier hash or the plant's care-state revision differs from the snapshot's latest known values, a system message describing the change and the current guarded advice. Top-level automatic caching with a 1-hour TTL. Within a session, request N with cache markers stripped is a byte prefix of request N+1, except that a refused or unavailable turn is left out of later requests. The cache watch (`chat_invariant`) checks turn 2 only for a cache read of the system entry plus the write-share limit, because the turn-1 answer is replayed without its thinking blocks and the server misses that tail once (`messages_changed`, measured in the live runs of 2026-12-04); from turn 3 every turn must read at least the previous turn's cached prefix.
5. **Text-only replay.** Each assistant reply is stored and replayed as its final sanitised text (`chat_messages`, `replay = True`). Thinking blocks are never stored for replay.
6. **Streaming.** Deltas are yielded as they arrive. Replies aim at about 1,200 characters unless the member asks for more. The final text is sanitised to the Telegram HTML subset (`b`, `i`, `u`, `s`, `code`, `pre`, `a href`, `blockquote`; other tags stripped, open tags closed) by `ai/html.py`.
7. **Guard check.** When `Engine.guarded_advice(plant_id)` at finalisation holds watering or feeding, the finished answer is checked with route `guard_check` before `TurnFinal`. If it advises against a hold, or the guard check is refused or fails, the code-written correction line for each such hold is appended on its own line: water `Note: the soil check says not to water yet.`, feed `Note: feeding is on hold for this plant right now.` (starting wording, constants in `ai/guard_check.py`), and `correction_appended = True`. No `guard_check` call is made when there is no hold or for `general_chat`.
8. **Refusal.** A final refusal (no fallback took over) yields `TurnRefused`; the caller removes every delta it showed. The user message and the partial draft are stored with `refused = True` and `replay = False` and never enter a later request.
9. **Fallback.** A fallback that takes over mid-stream yields `FallbackNotice` and the stream continues; the stored reply is the full text. A turn served by a fallback model ends the session after that turn (`session_ended = True`, the session is summarised); the next message starts a new session with a new snapshot.
10. **Outage.** `AIUnavailable` or a truncated reply yields `TurnUnavailable`; nothing enters the replay history (stored with `replay = False`). `AIRequestRejected` also yields `TurnUnavailable("unavailable")` and is logged at error level. `turn` never raises an `AIError`.
11. **Photos.** The photo goes out as the stored `px1568` copy and is resent as the same bytes on later turns of the session. Deleting a photo that a live session references ends that session (summarised; subscriber `ai.chat_photo_deleted`, §12); the next message starts fresh.
12. **Summaries** (route `summarise`). When a session ends (idle, fallback-served turn, member sessions ended, referenced photo deleted), its turns are folded into the conversation's rolling summary (about `DEFAULTS.ai_summary_tokens` (250) tokens; cut at 1,200 characters) and proposed fact updates are extracted (at most 5 per summary; plant conversations only). On failure the old summary stays and the session is retried at the next run of `ai.close_idle_sessions`.
13. **Suggestions.** Stored as `pending` with a fingerprint `content_hash({"plant_id", "kind", "payload"})`. A proposal whose fingerprint already exists for that member and plant, in any state, is not stored again, so a dismissed suggestion never returns. `pending_suggestions(member_id)` returns that member's pending suggestions ordered by `created_at`, then `suggestion_id`. `TurnFinal.suggestions` holds the pending suggestions of that conversation created after the previous `TurnFinal` of that conversation.
14. **resolve_suggestion** marks it `accepted` or `dismissed` once and returns it. A second call returns it unchanged, whatever `accepted` says. Only the suggestion's member or the admin, else `PermissionDenied`; unknown ID `NotFound`. The ai package never applies a suggestion: the bot applies an accepted payload through the owning protocol as the member (rule 17), then calls `resolve_suggestion`.
15. **end_member_sessions(member_id, purge)** first ends and summarises every live session of the member, then, with `purge = True`, deletes that member's conversations with their messages, snapshots, summaries and suggestions (`ai_calls.conversation_id` goes null). Care history and other members' data stay. It is idempotent with itself and with the `member_removed` and `purge_requested` subscribers (§12) in any order: the second run finds nothing to summarise or delete, raises nothing and produces no second summary. Unknown member: `NotFound`.
16. **Plant purge.** That plant's conversations go for every member (foreign-key cascade).
17. **Confirming a suggestion (bot).** The bot offers Confirm only when the member may make that write: `plant_fact` when the member is the admin or `Inventory.can_edit_facts(actor, plant_id)` is true; `status` for the admin only; `care_entry` only when `happened_on` is set; `symptom` always. Without Confirm, a `plant_fact` or `status` the member may not write shows "Only the admin can change this." with Dismiss, and a `care_entry` without a date shows its text with Dismiss. Confirm writes, as the member: `plant_fact` through `Inventory.update_facts` with that one field, or for `canopy_width_m` through `Inventory.set_height` with the current placement's `height_preset` (its `canopy_height_m` as `exact_m` when the preset is `exact`) and `canopy_width_m=<value>`; `care_entry` through `Care.log_care` with `CareInput(kind=care_kind, happened_at=<12:00 household-local on happened_on, or now if that instant is still in the future>, approximate=True)`, and a non-empty `note` through `Notes.add(actor, plant_id, note, source="chat")`; `symptom` through `Health.record_symptom`; `status` through `Health.set_status`.
18. **answer_text(message_id, actor)** returns the stored text of that assistant answer as plain text (the sanitised HTML with its tags removed and entities unescaped). Only the member who asked or the admin, else `PermissionDenied`; an unknown ID, or one that is not an assistant answer, `NotFound`. The bot's "Save to notes" (plant conversations only) stores it with `Notes.add(actor, plant_id, text, source="chat")`, cut to the note limit (2,000 characters, `domain.md` §6) at a word with `…`.

Conformance (`ChatConformance`):

1. A scripted plain-text answer without markup yields deltas whose concatenation equals `TurnFinal.text`; the terminal event is last and appears once.
2. With a water hold and a scripted guard check saying the answer contradicts it, `TurnFinal.text` ends with the water correction line and `correction_appended = True`; with no hold, `correction_appended = False` and no `guard_check` call is made.
3. A scripted mid-stream refusal yields `TurnRefused` as the terminal event.
4. With the client unavailable, the terminal event is `TurnUnavailable("unavailable")`; no exception.
5. A scripted fallback-served answer gives `TurnFinal.session_ended = True`.
6. A stranger's turn raises `PermissionDenied` before any event.
7. After a session with a scripted summary proposing one pot fact ends, `pending_suggestions(member)` returns it; `resolve_suggestion(id, False, member)` returns it `dismissed`; a second call returns the same; it is no longer pending; another member gets `PermissionDenied`; a later summary proposing the same fact adds nothing.
8. `end_member_sessions(a, purge=True)` leaves member `a` no conversation and no pending suggestion while member `b`'s stay; a second call raises nothing and summarises nothing.
9. `end_member_sessions(a, purge=False)` summarises `a`'s live session and deletes nothing.
10. `answer_text(final.message_id, member)` returns the answer of a scripted plain-text turn; another helper gets `PermissionDenied`.

## Protocol: Router

Provided by ai (T31, `ai/router.py`). Consumed by the bot's text fallback (T44; `bot-framework.md` imports it as `PlantRouter` to avoid aiogram's `Router`), T53.

```python
class MappedReply(BaseModel):
    kind: Literal["mapped"]
    plant_id: PlantId                      # the plant MessageMap holds for the replied-to message

class UnmappedReply(BaseModel):
    kind: Literal["unmapped"]
    shown_plant_ids: tuple[PlantId, ...]   # the plants that message showed (NudgeStore page rows); () for the navigation screen

class RouteRequest(BaseModel):
    member_id: MemberId
    text: str
    active_plant_id: PlantId | None
    reply: MappedReply | UnmappedReply | None

class Resolved(BaseModel):
    kind: Literal["resolved"]
    plant_id: PlantId
    stage: RouterStage                     # reply_mapped, active_plant, lexical or model
    reply_override: bool                   # True iff stage is reply_mapped and plant_id != active_plant_id

class Pick(BaseModel):
    kind: Literal["pick"]
    candidates: tuple[PlantId, ...]
    reason: Literal["lexical", "shown"]

class Ask(BaseModel):
    kind: Literal["ask"]                   # no candidates; the bot offers the whole roster

class General(BaseModel):
    kind: Literal["general"]               # route to general_chat; not mapped to a plant

RouterOutcome = Resolved | Pick | Ask | General

class Router(Protocol):
    async def route(self, request: RouteRequest) -> RouterOutcome: ...
```

Rules, applied in this order (the roster is the household's non-archived plants):

1. **Mapped reply** to a non-archived plant: `Resolved(plant, reply_mapped)`, for this message only; the router never changes the active plant. A mapped reply naming an archived or unknown plant is treated as no reply.
2. **Active plant** (no reply, or the mapped plant was dropped by rule 1): `Resolved(active, active_plant)`, `reply_override = False`. Skipped when the reply is unmapped.
3. **Lexical**: name, nickname, species (scientific and common) or room name in the text; exact token match first, then fuzzy (rapidfuzz; thresholds are starting values in `ai/router.py`). One plant: `Resolved(plant, lexical)`. Two or more: `Pick(up to 4 best first, ties by plant ID, "lexical")`. No API call.
4. **Unmapped reply** whose text names no plant: `Pick(all shown plants in the given order, "shown")` (the bot pages them), or `Ask` when none were shown. It never falls through to the active plant or to the model.
5. **Model** (no reply, no active plant, no lexical candidate): route `router` with the roster only, one line per plant numbered from 1: nickname, species, room, spot words; no dossier text; at most 3,000 characters for 30 plants. The roster is fenced once as a whole (`fence("roster", "user", text, 3000)`); values inside it are not fenced again. The answer is a plant number, `general` or `ask`. A number naming a roster plant gives `Resolved(plant, model)`; `general` gives `General`; `ask`, an unknown number, a refusal, any failure or `AIUnavailable` give `Ask`. `route` never raises an `AIError`.
6. An empty roster gives `General` with no API call.
7. **Stage counts.** Every `route` call adds exactly one count, through the ledger's `record_router_stage`, to `router_stages:<YYYY-MM>` (household-local month at write time): `Resolved` at its stage; `Pick` at `pick` (4); `General` at `general` (6); `Ask` at `model` (5) when rule 5 ran, else at `pick` (4).
8. `NotFound` for an unknown member; `PermissionDenied` for a removed member.

Conformance (`RouterConformance`):

1. With basil active, a `MappedReply(fern)` returns `Resolved(fern, reply_mapped, reply_override=True)`; with the fern active, `reply_override = False`.
2. With basil active and no reply, any text returns `Resolved(basil, active_plant)`.
3. With no active plant, a one-letter typo of a unique nickname returns `Resolved(..., lexical)` with no API call.
4. Two ferns and "the fern" return `Pick` with both, reason `lexical`, no API call.
5. An `UnmappedReply((a, b))` whose text names no plant returns `Pick((a, b), "shown")`, even with an active plant; `UnmappedReply(())` returns `Ask`.
6. With no lexical candidate, a scripted model answer naming roster plant 2 returns `Resolved(<plant 2>, model)`; a scripted refusal returns `Ask`.
7. After the routings of rules 1 to 6 of this list, the stage counts for the month equal the stages those outcomes name by rule 7.

## Protocol: LedgerQueries

Provided by ai (T12, `ai/ledger_queries.py`). Consumed by the bot's Stats screen (T50), `scripts/ai_report.py` and the cache and spend checks (T51), T53.

```python
class MonthRef(BaseModel):
    year: int
    month: int                             # 1..12
    time_zone: str                         # IANA; the household zone the caller read from Household.time_zone()

class LocalDateRange(BaseModel):
    start: date
    end: date                              # inclusive
    time_zone: str

class TokenTotals(BaseModel):
    calls: int
    input_tokens: int
    output_tokens: int
    cache_write_5m_tokens: int
    cache_write_1h_tokens: int
    cache_read_tokens: int
    cost_micros: int                       # integer micro-dollars
    cost_unknown_calls: int

class RouteModelSpend(BaseModel):
    route: Route
    served_model: str                      # the requested model when nothing was served
    totals: TokenTotals

class MonthTotal(BaseModel):
    year: int
    month: int
    totals: TokenTotals

class RouteCacheReads(BaseModel):
    route: Route
    calls: int
    cache_read_tokens: int
    prompt_tokens: int                     # input + both writes + reads
    read_ratio: float                      # cache_read_tokens / prompt_tokens; 0.0 when prompt_tokens is 0
    cache_write_5m_tokens: int
    cache_write_1h_tokens: int

class StageCount(BaseModel):
    stage: RouterStage
    count: int

class ClampCount(BaseModel):
    route: Route
    field: str
    count: int

class RefusalCount(BaseModel):
    route: Route
    category: str | None
    refused: int                           # calls whose final stop_reason was refusal
    fallback_served: int                   # calls served by a fallback model

class PlantCost(BaseModel):
    plant_id: PlantId
    calls: int
    cost_micros: int

class MonthSpend(BaseModel):
    year: int
    month: int
    cost_micros: int
    cost_unknown_calls: int

class CallSummary(BaseModel):
    ai_call_id: AiCallId
    route: Route
    served_model: str
    started_at: datetime
    plant_id: PlantId | None
    input_tokens: int
    output_tokens: int
    cost_micros: int

class CacheWarning(BaseModel):
    route: Route
    calls: int
    measured_ratio: float
    expected_min: float
    flagged: bool

class LedgerQueries(Protocol):
    async def spend_by_route_model(self, month: MonthRef) -> tuple[RouteModelSpend, ...]: ...
    async def monthly_totals(self, first: MonthRef, last: MonthRef) -> tuple[MonthTotal, ...]: ...
    async def cache_reads(self, month: MonthRef) -> tuple[RouteCacheReads, ...]: ...
    async def router_stage_counts(self, month: MonthRef) -> tuple[StageCount, ...]: ...
    async def clamp_counts(self, month: MonthRef) -> tuple[ClampCount, ...]: ...
    async def refusals(self, month: MonthRef) -> tuple[RefusalCount, ...]: ...
    async def cost_per_plant(self, month: MonthRef) -> tuple[PlantCost, ...]: ...
    async def month_to_date_spend(self, time_zone: str) -> MonthSpend: ...
    async def most_expensive_calls(self, period: LocalDateRange, limit: int = 10) -> tuple[CallSummary, ...]: ...
    async def cache_warnings(self, month: MonthRef) -> tuple[CacheWarning, ...]: ...
```

Rules:

1. A call belongs to the household-local month (or date) of its `started_at` converted to `time_zone`. Storage stays UTC. Router stage counts are bucketed at write time (§7, Router rule 7) and ignore `time_zone`.
2. Orders, ties broken as stated; "route order" is the `Route` enum's declaration order:
   - `spend_by_route_model`: route order, then `served_model` ascending; only pairs with calls.
   - `monthly_totals`: months ascending from `first` to `last` inclusive, months without calls included with zeros. `last` before `first`, different zones, or more than 36 months → `ValidationFailed`.
   - `cache_reads`: route order; only routes with calls.
   - `router_stage_counts`: all six stages in stage order, zeros included.
   - `clamp_counts`: route order, then field ascending. Each field named in a row's `clamped_fields` counts once for that row.
   - `refusals`: grouped by route and the row's `refusal_category`; route order, then category ascending with `None` first; only groups with a non-zero count. A fallback-served call has no final refusal, so it counts in `fallback_served` under `None`.
   - `cost_per_plant`: `cost_micros` descending, then `plant_id` ascending; calls without a plant excluded.
   - `most_expensive_calls`: `cost_micros` descending, then `started_at` ascending, then `ai_call_id` ascending; at most `limit` (1–100, else `ValidationFailed`).
   - `cache_warnings`: one row per route that has an expected minimum, in route order, whatever its call count.
3. Expected minimum read ratios* (constants in `ai/ledger_queries.py`): `chat` and `general_chat` 0.6, `daily_decision` 0.3, `weekly_review` and `photo_compare` 0.2. Routes without one are never returned by `cache_warnings`. `flagged` is True iff `calls >= 20` and `measured_ratio < expected_min`.
4. `month_to_date_spend(time_zone)` covers the current household-local month up to the injected clock's now.
5. An invalid month (outside 1–12) or an unknown time zone raises `ValidationFailed`.
6. Ledger rows are never dropped: a call with an unknown model counts in `calls` and `cost_unknown_calls` with the cost of its known attempts.

Conformance (`LedgerQueriesConformance`; arrange records rows with `AiCallRecord`, §8):

1. The §4.5 examples, recorded as four calls in one month, give `spend_by_route_model` costs 24,400, 48,800, 12,200 and 73,200 micro-dollars on their rows.
2. A call at 2026-03-31T23:30Z belongs to April in `Europe/Berlin` and to March in `UTC`.
3. `monthly_totals` from January to March with calls only in February returns three rows, January and March with zero totals.
4. `chat` with 25 calls at read ratio 0.3 is flagged; the same with 10 calls is not; `router` never appears in `cache_warnings`.
5. `router_stage_counts` returns six rows in stage order after recording stages 1, 1 and 5: counts 2, 0, 0, 0, 1, 0.
6. `cost_per_plant` with two plants of equal cost orders them by plant ID; `most_expensive_calls` respects `limit`.
7. A call with an unknown served model is counted in `cost_unknown_calls`.
8. `clamp_counts` after two rows clamping `reason` and one clamping `confidence` on `daily_decision` returns `confidence: 1` then `reason: 2`.

## 8. The ledger (recording side, internal)

The recording side is internal to ai: only `ai/gateway.py` (and, for stage counts, `ai/router.py`) write `ai_calls` and the stage counters. No other package records. The DTO below is in `plantnurse.domain.ai` because the LedgerQueries suite arranges rows with it.

```python
class AttemptUsage(BaseModel):
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_5m_tokens: int = 0
    cache_write_1h_tokens: int = 0
    cache_read_tokens: int = 0

AiErrorKind = Literal[
    "refused", "truncated", "invalid_output", "unavailable", "rejected", "date_guard",
    "transport",             # the connection dropped mid-request or mid-stream (reported as AIUnavailable)
    "malformed_response",    # a 2xx whose body is not valid JSON or SSE (reported as AIUnavailable)
]

class AiCallRecord(BaseModel):
    route: Route
    requested_model: str
    served_model: str | None
    fallback_served: bool = False
    effort: Effort
    is_batch: bool = False
    batch_custom_id: str | None = None
    prompt_version_shared: str
    prompt_version_route: str
    schema_hash: str | None = None
    attempts: tuple[AttemptUsage, ...] = ()        # usage.iterations, or one attempt from usage
    latency_ms: int | None = None
    ttft_ms: int | None = None                     # streamed routes
    stop_reason: str | None = None
    refusal_category: str | None = None
    error_kind: AiErrorKind | None = None          # None on ok
    response_id: str | None = None
    clamped_fields: tuple[str, ...] = ()           # "<field>" per clamp, in clamp order, repeats allowed
    diagnostics: Mapping[str, Any] | None = None   # chat routes: the response's diagnostics object
    plant_id: PlantId | None = None
    member_id: MemberId | None = None
    conversation_id: ConversationId | None = None
    session_id: str | None = None
    started_at: datetime
```

1. `ai.ledger.record_call(record: AiCallRecord) -> AiCallId` writes one `ai_calls` row: token columns are the sums over `attempts`, `cost_micros` and `cost_unknown` follow §4. Exactly one row per API call, whatever its outcome, including `AIUnavailable` (no attempts, `error_kind = "unavailable"`), `AIRequestRejected` and `DateGuardViolation` (no API call made; still one row with `error_kind = "date_guard"`). A cache hit writes no row. Each Batch item writes its own row (`is_batch = True`, its `custom_id`).
2. The row is written in its own transaction after the call ends, so it survives a later failure of the caller's work.
3. `ai.ledger.record_router_stage(stage: RouterStage, at: datetime) -> None` adds one to the stage's count in `router_stages:<YYYY-MM>`, the month of `at` in the household zone.
4. Logs carry identifiers and types only: route, model, IDs, token counts, stop reason, error kind. Never prompt text, member text, model text, captions or image data.
5. **Post-processing.** The gateway call (`ai/gateway.py`) takes `postprocess: Callable[[BaseModel], tuple[BaseModel, tuple[str, ...]]] | None = None`. It is applied to a structured answer after parsing and validation and before the ledger row is written; it returns the output to use and the names of the fields it clamped, in clamp order, which are that row's `clamped_fields`. Feature modules (T21, T36 and every other route with §10 clamps) clamp through it, never after the call.

## 9. Route output models

In `plantnurse.domain.ai`, so fakes and suites can script answers. Wire schemas come from these by §3.4; ranges in comments are enforced by §10, never in the schema. Every field is required on the wire.

```python
class IdentifyCandidateOut(BaseModel):
    scientific_name: str
    genus: str
    common_name: str | None
    confidence: float                         # 0..1
    features_seen: tuple[str, ...]
    look_alikes: tuple[str, ...]

class IdentifyOutput(BaseModel):
    identifiable: bool
    candidates: tuple[IdentifyCandidateOut, ...]      # at most 3, best first
    health_observations: tuple[str, ...]
    visible_problems: bool
    pot_estimate: PotSize
    view_types: tuple[ViewType, ...]                  # one per photo, in the order sent
    photo_advice: str | None

class SpeciesProfileOutput(BaseModel):
    recognised: bool
    scientific_name: str | None
    common_name: str | None
    light_class: LightClass
    sun_tolerance: SunTolerance
    watering_sensitivity: WateringSensitivity
    growing_interval_days: int
    rest_interval_days: int
    watering_method: str
    amount_guidance: str
    water_quality_sensitive: bool
    water_quality_note: str | None
    humidity_need: HumidityNeed
    misting_helps: bool
    min_temperature_c: float
    max_temperature_c: float
    frost_tender: bool
    feeding_months: tuple[int, ...]
    feeding_interval_days: int | None
    repot_interval_months: int | None
    dormancy_months: tuple[int, ...]
    dormancy_signs: str | None
    pests: tuple[PestType, ...]
    toxicity: Toxicity
    crown_rot_prone: bool
    common_problems: tuple[CommonProblem, ...]
    recovery_signs: tuple[str, ...]

class DiagnoseOutput(BaseModel):
    content: DiagnosisContent
    confidence: float                         # 0..1

class RescueOutput(BaseModel):
    summary: str
    plan: StagedPlan

class SecondOpinionOutput(BaseModel):
    opinion: SecondOpinion

class DecisionOutput(BaseModel):
    action: DecisionAction
    due_in_days: int
    urgency: Urgency
    amount_ml: int | None
    technique_hint: str | None
    reason: str
    confidence: float
    review_in_days: int
    extra_tasks: tuple[ExtraTaskOut, ...]
    status_suggestion: PlantStatus | None
    question: str | None

class ExtraTaskOut(BaseModel):                # any TaskKind on the wire; DecisionAdvisor rule 4 keeps chore kinds only
    kind: TaskKind
    due_in_days: int
    note: str

class GuardCheckOutput(BaseModel):
    contradicts_water_hold: bool
    contradicts_feed_hold: bool

class RouterOutput(BaseModel):
    choice: Literal["plant", "general", "ask"]
    plant_number: int | None                  # 1-based roster line when choice is "plant"

class SuggestedUpdate(BaseModel):             # exactly the field matching kind is set
    kind: SuggestionKind
    plant_fact: PlantFactPayload | None
    care_entry: CareEntryPayload | None
    symptom: SymptomPayload | None
    status: StatusPayload | None

class SummariseOutput(BaseModel):
    summary: str
    suggestions: tuple[SuggestedUpdate, ...]

class CompareOutput(BaseModel):
    outcome: ComparisonOutcome
    evidence: str
    inconclusive_reason: Literal["views_differ", "symptom_hidden", "other"] | None
    retake_hint: str | None
    earlier_view: ViewType
    later_view: ViewType

class WeeklyReviewOutput(BaseModel):
    review: WeeklyReview                      # services.md
    health_digest: str                        # replaces dossiers.health_digest when applied

class TranslateItem(BaseModel):
    id: int                                   # echoes the input item's id
    text: str

class TranslateOutput(BaseModel):            # i18n.md §5
    items: tuple[TranslateItem, ...]
```

A `SuggestedUpdate` whose set fields do not match `kind`, or whose `PlantFactPayload` sets other than exactly one field, is dropped and counted as a clamp (`suggestions`). A `SecondOpinionOutput` with `diagnosis_holds = False` and no `revised_cause` is `invalid_output`.

## 10. Clamps

Code-side limits applied after a valid parse through the gateway call's `postprocess` (§8 rule 5), each recorded in the ledger row's `clamped_fields` (counted by `LedgerQueries.clamp_counts`). All starting values, constants in `ai/clamp.py` unless named elsewhere.

| Route | Field | Rule |
|---|---|---|
| `identify` | `candidates` | sorted by confidence descending (stable), at most 3 kept |
| `identify` | `confidence` | 0–1 |
| `identify` | `view_types` | cut or padded with `unknown` to the number of photos |
| `species_profile` | numeric fields | out of bounds: rejected and replaced, flagged (SpeciesKnowledge rule 5), also counted here |
| `species_profile` | month lists | values outside 1–12 dropped; sorted, de-duplicated |
| `diagnose` | `causes` | at most 5, model order kept |
| `diagnose` | `follow_up.due_in_days` | 1–30 |
| `diagnose`, `rescue_plan` | `stages` | at most 8, then `day_offset` 0–60, sorted by `day_offset` (stable) |
| `diagnose` | `confidence` | 0–1 |
| `diagnose` | `pest_type` | set to `None` unless a cause or the issue key is `pests` |
| `daily_decision` | see DecisionAdvisor rule 4 | |
| `summarise` | `summary` | 1,200 characters, cut at a word with `…` |
| `summarise` | `suggestions` | invalid entries dropped; at most 5 kept |
| `weekly_review` | `health_digest` | 600 characters, cut at a word with `…` |
| `photo_compare` | `evidence`, `retake_hint` | 600 characters each, cut at a word with `…` (QA round 7) |
| `photo_compare` | `inconclusive_reason` | `other` when the outcome is `inconclusive` and none is given; `None` otherwise |

## 11. Weekly review

Provided by ai (T36, `ai/review.py`). No protocol: a job and its results.

1. The job `ai.weekly_review` (§12) runs one `weekly_review` request for each non-archived plant whose status is `stressed` or `critical`: input the last 7 household-local days (status and changes, readings, care, open symptoms, recorded comparisons, the latest plan's stages), B and G.
2. Mode is the constant `WEEKLY_REVIEW_MODE` in `ai/review.py`: `direct` (starting value) or `batch`.
3. **Direct**: one call per plant through the gateway with fallbacks.
4. **Batch**: one `messages.batches.create` for all plants; `custom_id = "wr-<plant_id>-<YYYYWww>"`; no `fallbacks`, no `stream`. The batch ID and each item's plant ID and stamp are kept in `weekly_review_batch` (§12). `ai.weekly_review_collect` polls with `retrieve`; when `processing_status == "ended"` it reads `results` and matches each by `custom_id`, never by order. `succeeded` goes through §3.5; a refused item, and an `errored`, `expired` or `canceled` item, is retried once as a direct call; a failure after that skips the plant for the week, logged. A batch still not ended 24 hours after creation is cancelled and its items retried directly once.
5. **Applied** (§5.3 revision stamp, using the stamp taken when the request was built): `Health.record_review(SYSTEM, plant_id, review)` and `dossiers.health_digest` replaced. `review.status_suggestion` is stored with the review and shown only; ai never changes a status.
6. Cached by §5 per plant, revision and ISO week: a re-run in the same week for an unchanged plant makes no API call and records nothing new.
7. A failure for one plant never stops the others.

## 12. Jobs, events and package state

**Jobs** (registered by `ai/wiring/*`; schedules are household-local; all starting values):

| Name | Schedule | Does |
|---|---|---|
| `ai.close_idle_sessions` | `Interval(600)` | ends sessions idle for `DEFAULTS.ai_session_idle` and summarises them; retries failed summaries |
| `ai.weekly_review` | `Weekly(weekday=1, at=time(5, 0))` | §11 |
| `ai.weekly_review_collect` | `Interval(600)` | §11 rule 4; returns at once with no open batch |
| `ai.spend_check` | `Interval(3600)` | when `Household.settings().spend_soft_threshold_usd` is set and month-to-date spend reaches it and `spend_notice:<YYYY-MM>` is absent: writes the key and emits `spend_threshold_crossed` in one transaction |
| `ai.translate` | `Interval(120)`* | sends queued translations in batches (`i18n.md` §5); no call when nothing is queued; an outage ends the run without counting a try, except a timeout, which counts one try for each item in the batch (a batch too slow to answer must not block the queue) |
| `ai.retry_profiles` | `Interval(3600)`* | for each distinct `species_key` of `Inventory.plants()` that has no stored profile and is not the generic key, `SpeciesKnowledge.get_or_create`; stops at the first call that stores nothing (the API is still down), so an outage costs one call per run. This is the "next call" of SpeciesKnowledge rule 8 (QA round 8) |
| `ai.cache_watch` | `Daily(at=time(4, 0))` | `LedgerQueries.cache_warnings` for the current month; one warning log per flagged route per month (marker `cache_warning:<YYYY-MM>:<route>`) |

**Startup hook**: load `ai/data/synonyms.csv` into `species_synonyms` (insert-or-ignore).

**Events emitted** (payloads in `events.md`):

| Event | When | Task |
|---|---|---|
| `species_profile_changed` | a new current profile version is stored (SpeciesKnowledge rule 12) | T21 |
| `spend_threshold_crossed` | at most once per household-local month (`ai.spend_check`) | T51 |

Diagnoses, plans, reviews and comparisons are recorded through Health, which emits their events. ai emits nothing else.

**Subscribers** (each idempotent; events.md rule 3):

| Subscriber | Events | Does | Task |
|---|---|---|---|
| `ai.dossier.<event_type>` (one subscriber per event) | `plant_created`, `plant_facts_changed`, `species_set`, `placement_changed`, `status_changed`, `diagnosis_recorded`, `plan_recorded`, `note_added`, `care_logged`, `species_profile_changed` (every plant of that key) | rebuilds the dossier when its inputs hash changed (§6) | T25 |
| `ai.pregenerate_profile` | `species_set` with a non-null key | `SpeciesKnowledge.get_or_create` for the key; an outage stores nothing, and `ai.retry_profiles` tries again later | T21 |
| `ai.discard_photo` | `photo_deleted` | deletes analyses on those hashes (§5.2) | T25 |
| `ai.chat_photo_deleted` | `photo_deleted` | ends (and summarises) the live sessions that sent that attachment (Chat rule 11) | T31 |
| `ai.purge_plant` | `plant_purged` | deletes plant-less analyses on those hashes | T25 |
| `ai.review_purge_plant` | `plant_purged` | drops the plant's items from `weekly_review_batch` | T36 |
| `ai.member_removed` | `member_removed` | `end_member_sessions(member_id, purge=purge_conversations)` | T31 |
| `ai.purge_conversations` | `purge_requested` | `end_member_sessions(member_id, purge=True)` | T31 |
| `ai.spend_notice` | `spend_threshold_crossed` | `AdminNotices.notice("spend_threshold:<month>", AdminNoticeKind.spend_threshold, SpendThresholdPayload(month, threshold_usd, spend_usd))` | T51 |
| `ai.spend_settings` | `settings_changed` naming `spend_soft_threshold_usd` | runs the `ai.spend_check` logic at once | T51 |

ai does not subscribe to `photo_added`: the bot (T40) calls `PhotoComparison.compare` when a photo answers a request.

**package_state keys** (package `ai`):

| Key | Value | Task |
|---|---|---|
| `router_stages:<YYYY-MM>` | `{"1": n, ..., "6": n}` | T31 writes, T12 reads |
| `spend_notice:<YYYY-MM>` | `{"emitted_at", "threshold_usd", "spend_usd"}` | T51 |
| `cache_warning:<YYYY-MM>:<route>` | `{"calls", "ratio", "at"}` | T51 |
| `chat_invariant:<YYYY-MM>` | `{"checked": n, "violations": n}` (the per-turn prefix check of Chat rule 4) | T51 |
| `fence_truncations:<YYYY-MM>` | `{"<label>": n}` | T12 |
| `weekly_review_batch` | `{"batch_id", "week", "created_at", "items": {"<custom_id>": {"plant_id", "plant_revision", "retried"}}}`; absent with no open batch | T36 |

## 13. Fakes, fake client and suites

1. Fakes `FakePlantIntelligence`, `FakeSpeciesKnowledge`, `FakeDecisionAdvisor`, `FakePhotoComparison`, `FakeChat`, `FakeRouter`, `FakeLedgerQueries` in `tests/fakes/ai_routes.py` (T04) answer from scripts and pass the suites. `FakeLedgerQueries` computes costs with `plantnurse.domain.ai.PRICES` (§4), the same table the real pricing module uses. `FakeSpeciesKnowledge` also offers `put(profile: SpeciesProfile) -> None`, which stores the profile as the current one for its `species_key`, so `get` returns it with no generation; the household loader uses it (`services.md`).
2. `FakeClaudeClient` in `tests/fakes/claude_client.py` (T04) provides exactly the SDK surfaces of §3.3 rule 7, records every request as its body plus its betas (the `anthropic-beta` values, in order), and answers by the route named on the R block's first line. Scripted answers: `ok(output_model_instance | text, usage=..., diagnostics=None)` (`diagnostics`: the response's cache-diagnostics object, for chat routes), `refusal(category=None, partial_text="")`, `max_tokens(partial_text)`, `invalid(text)`, `unavailable()` (raises the SDK's connection error), `rejected(status)`, `fallback(served_model, answer, mid_stream_after=None)`, and batch results by `custom_id`, returned in scripted order unless `finish_batch(batch_id, order=...)` names the `custom_id` order (batches answer in any order, §1). Controls: `script(route, answer, *, repeat: bool = False, match: Callable[[dict], bool] | None = None)` queues an answer for the route, used once unless `repeat`, and only for a request whose body `match` accepts when given; `set_available(on: bool)`: while off, every call raises the SDK's `APIConnectionError`, so the gateway reports `AIUnavailable`; `hold(route) -> Gate`: calls to that route block until `gate.release()`. Unscripted calls raise `AssertionError`.
3. Suites `<Name>Conformance` in `tests/contracts/ai_routes.py` (T04) get `Subject(impl, clock, arrange)` with a `ManualClock` in Europe/Berlin and the canonical household. They test through the protocol and `arrange` only and never touch the network.
4. `arrange` provides: actors (admin, helper, stranger, system); `plant(nickname, species_key=None, room=None) -> PlantId`; `photo(plant_id, view_type=ViewType.unknown) -> AttachmentId` (attached at the clock's now); `reading(plant_id, meaning)`; `hold(plant_id, kind)` (a water or feed hold in guarded advice); `status(plant_id, status)`; `script(route, answer, *, repeat=False, match=None)` (rule 2); `unavailable(on=True)`; `api_calls(route) -> int`; `diagnoses(plant_id)`, `plans(plant_id)`, `comparisons(plant_id)` (what Health recorded); `events(event_type)`; `end_session(member_id, plant_id)` (advance past the idle time and run `ai.close_idle_sessions`); `record_call(AiCallRecord)` and `record_router_stage(stage, at)`; `evaluation_state(plant_id) -> EvaluationState`.
5. The real implementation is wired for the suites with `FakeClaudeClient` and the services, engine, light and weather fakes.

## 14. Probe and reference replay

```python
# plantnurse.ai.probe (T12)
class ModelCheck(BaseModel):
    model: str
    ok: bool
    detail: str                               # "found", or the SDK error type name; never a key or a body

async def check_models(
    client: AsyncAnthropic, models: tuple[str, ...] = ("claude-sonnet-5-5", "claude-opus-5-5")
) -> tuple[ModelCheck, ...]: ...

# plantnurse.ai.reference (T51)
DEFAULT_SET_DIR: Final[Path] = Path("tests/ai/reference/set")

class ReferenceCount(BaseModel):
    route: Route
    check: str                                # e.g. "identify_top1", "diagnose_issue_key", "decision_action"
    passed: int
    total: int

class ReferenceReport(BaseModel):
    mode: Literal["replay", "live"]
    before_guards: tuple[ReferenceCount, ...]
    after_guards: tuple[ReferenceCount, ...]
    cost_micros: int                          # 0 in replay mode

async def replay_reference_set(
    set_dir: Path, *, mode: Literal["replay", "live"] = "replay", client: AsyncAnthropic | None = None
) -> ReferenceReport: ...
```

1. `check_models` calls only `client.models.retrieve(id)` (no tokens), once per model, in the given order; an SDK error gives `ok = False` for that model and is never raised. It is the only SDK use outside ai's routes; `scripts/doctor.py` imports it and reports "skipped" when `plantnurse.ai.probe` cannot be imported.
2. `replay_reference_set` in `replay` mode uses the recorded responses in `set_dir` through `FakeClaudeClient`-compatible replay and makes no network call; `live` mode needs `client` and is used only by `scripts/run_live_eval.py --approved` and tests marked `live`. Counts are "passed out of total" per route and check, before and after the guards (`guard_action(proposed, advice)` from `plantnurse.domain.engine` applied to the proposed action, `engine.md`).
3. **Usage and cost reports** (`scripts/ai_report.py`, the bot's Stats screen) are per household month: each figure comes from a `LedgerQueries` call with a `MonthRef`. A report asked for a date range lists every household month the range touches, oldest first, each as its own month; `most_expensive_calls` is the one query that takes the range itself (`LocalDateRange`). Replay runs read `DEFAULT_SET_DIR` unless given another directory.

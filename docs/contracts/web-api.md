# Web API: Mini App endpoints, authentication, headers

Code: the web package `plantnurse.web` (T23 base, T24 rooms, T33 screens). Request and response models live in the route modules, in `web/models.py` (T23, §9), `web/geometry_models.py` (T24) and `web/screen_models.py` (T33); constants in `web/constants.py` (T23, §15). T23 owns `web/constants.py` and `web/models.py` (this contract wins over the T23 brief's file list); T24 and T33 import from them and never edit them. No `plantnurse.domain` module: the web package provides no protocol, so this file has no `## Protocol:` section, no fake and no conformance suite.

Purpose: the HTTP surface of the Mini App. Every rule here is enforced by the web package and checked by its tests; the frontend (`webapp/`) codes against the JSON shapes below.

## 1. Scope and ownership

1. The web package owns no tables and reaches everything through protocols resolved with `container.get(Protocol)`: Users, Household, Inventory, Care, Health, Tasks, Photos (`services.md`); Engine, DecisionStore (`engine.md`); NudgeStore (`nudges.md`); CareAdvisor (`care-advisor.md`); Weather, Light (`light-weather.md`); SpeciesKnowledge (`ai-routes.md`). It also uses the pure helpers `validate_room_geometry` and `validate_position` (`plantnurse.domain.light_weather`) and `obstruction_profile` (`plantnurse.domain.presets`). It never imports another package's internals.
2. It computes no care, guard, window, snooze, light or suitability rule. Where a value depends on such a rule, it comes from the protocol or shared helper named at the endpoint. The web package only composes responses, resolves names, rounds lengths (§8.3) and maps errors.
3. Roles are enforced by the services through the `Actor`. Route handlers pass the `Actor` on and add no role checks of their own (§12).
4. `GET /healthz` and the development fault hook belong to the foundation (`app.md`, T01). The web package must not register either. Its header middleware (§5) still applies to their responses because it is installed on the whole FastAPI application. Shapes in §14.
5. Providers: T23 (§2–§9, §10.1–§10.4), T24 (§10.6–§10.10), T33 (§10.5, §10.11–§10.23, §11). Consumers: the bot (deep links, §2.3), T41 (headers, paths), T42/T52/T53 (the harness drives these endpoints with signed `initData`).

### 1.1 Registration and router discovery (T23 provides, T24 and T33 use)

1. `plantnurse.web.register(container)` follows `app.md`. It installs, on the container's FastAPI application: the header middleware (§5), the error handlers (§7), the `/api/` routers, and the `/app/` serving (§2). It never starts a server.
2. `plantnurse.web.api` imports every module in its package that defines a module-level `router: fastapi.APIRouter` and includes them in sorted module-name order. A module without `router` is skipped. Each router declares full paths starting with `/api/`; no two modules declare the same method and path.
3. Dependencies in `plantnurse.web.deps` (T23), used by every route:

```python
async def current_actor(request: Request) -> Actor: ...        # §3 and §4; also applies the per-member limits of §6
def provide(protocol: type[P]) -> Callable[[], P]: ...           # Depends(provide(Inventory)) -> container.get(Inventory)
def clock() -> Clock: ...                                        # the injected Clock from the container
async def local_today() -> date: ...                             # clock.now() in Household.time_zone(), as a date
```

4. Handlers raise domain errors (`domain.md` §4) or let them propagate; only `web/errors.py` turns them into responses (§7).

## 2. Paths, static serving, deep links

### 2.1 Path table

| Path | Owner | Auth | Cache-Control |
|---|---|---|---|
| `/api/...` | web | `tma` header (§3) | `no-store` |
| `/app` | web | none | `no-store`; 308 redirect to `/app/` |
| `/app/`, `/app/index.html`, any SPA fallback path | web | none | `no-store` |
| `/app/assets/<name>` (file exists in the retained set) | web | none | `public, max-age=31536000, immutable` |
| `/app/assets/<name>` (missing) | web | none | `no-store`; 404 |
| any other file at the root of the built frontend (e.g. `/app/favicon.svg`) | web | none | `no-store` |
| `/healthz` | foundation | none | `no-store` |
| `/__dev/fault/{loop}` | foundation, `ENV=dev` only | none | `no-store` |
| anything else | — | none | `no-store`; 404 |

### 2.2 SPA fallback

1. A `GET` under `/app/` that names neither an existing file at the root of `WEBAPP_DIST_DIR` nor a path under `/app/assets/` returns `WEBAPP_DIST_DIR/index.html`, status 200, `Content-Type: text/html; charset=utf-8`, `Cache-Control: no-store`. Query strings and fragments are ignored.
2. A path under `/app/assets/` never falls back to `index.html`: a missing asset is 404, so a stale page gets a load error instead of HTML parsed as script.
3. Methods other than `GET` and `HEAD` under `/app/` get 405.
4. If `WEBAPP_DIST_DIR/index.html` does not exist when `register` runs (tests, a dev checkout without a build), `register` logs one warning, skips asset retention, and every `/app/` path answers 404 `{"error": "not_found", "entity": "webapp", "id": null}`. `/api/` works normally.
5. Content types by extension: `.html` `text/html; charset=utf-8`; `.js` and `.mjs` `text/javascript; charset=utf-8`; `.css` `text/css; charset=utf-8`; `.svg` `image/svg+xml`; `.png` `image/png`; `.webp` `image/webp`; `.woff2` `font/woff2`; `.json` `application/json`; anything else `application/octet-stream`.
6. An asset name must match `^[A-Za-z0-9._-]+$` and contain no `..`; anything else is 404 (no path traversal, no subdirectories).

### 2.3 Deep links (bot and frontend)

1. The bot's `web_app` buttons open `MINIAPP_URL + "plants/<plant_id>"` from a plant card and `MINIAPP_URL + "rooms/<room_id>"` from a room view (`MINIAPP_URL` defaults to `PUBLIC_BASE_URL + "/app/"`, `config.md`). Home, Today, care messages and the quiet-week note open `MINIAPP_URL` itself.
2. A `startapp` link carries `start_param`: `plant_<id>` opens the in-app route `/plants/<id>`, `room_<id>` opens `/rooms/<id>`. Any other value, or an id that is not a positive integer, opens Home.
3. These two in-app routes are fixed by this contract: `/app/plants/<id>` is the plant detail screen and `/app/rooms/<id>` is the room screen (editor for the admin, read-only view for helpers). Other in-app routes are the frontend's own.
4. The frontend router ignores Telegram's launch parameters (any `tgWebApp…` key in the fragment or query).

### 2.4 Asset retention (T23)

1. Source: `WEBAPP_DIST_DIR/assets/` (the image's build). Target: `DATA_DIR/webapp/assets/`. Manifests: `DATA_DIR/webapp/manifests/<release_id>.json`. State: `DATA_DIR/webapp/releases.json`.
2. `release_id = content_hash(sorted asset file names)[:16]` (`domain.md` §9).
3. Manifest file content: `canonical_json({"files": [sorted names], "release_id": release_id})`. State file content: `canonical_json({"current": id, "previous": id | None})`. Both are byte-for-byte deterministic.
4. On `register`:
   - If `release_id` equals `current`, copy any missing files and change nothing else (a restart of the same image keeps the previous release).
   - Otherwise copy every source asset that is not already present (names are content-hashed, so an existing name is the same file), write the manifest, then write the state with `previous = old current`, `current = release_id` (write to a temporary file and rename).
   - Then delete every file in `DATA_DIR/webapp/assets/` named in neither the current nor the previous manifest, and every manifest that is neither.
5. `/app/assets/<name>` is served from `DATA_DIR/webapp/assets/`, never from the image. So after release 2 replaces release 1, a release-1 asset still serves; after release 3 it is gone.
6. `index.html` is always the current image's `WEBAPP_DIST_DIR/index.html`.

## 3. Authentication

1. Every `/api/` route depends on `current_actor`. There is no session, no cookie and no cache of a validated `initData`: validation runs on every request.
2. **Only source.** The credential is accepted only from the header `Authorization: tma <initData>`. The scheme `tma` is compared case-insensitively and followed by exactly one space; the rest of the value is the raw `initData` string. `initData` in a query parameter, cookie, form field or JSON body is ignored, so such a request is 401 `missing`. The server never sets a cookie.
3. **Parse.** `urllib.parse.parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)`. A parse error, or a key that occurs twice, is 401 `malformed`.
4. **HMAC.**
   - `data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(pairs) if k != "hash")` — every received field except `hash` (this includes `signature` when present), sorted by key, values URL-decoded.
   - `secret_key = hmac.new(b"WebAppData", bot_token.encode(), sha256).digest()`, where `bot_token` is `TELEGRAM_BOT_TOKEN`.
   - `expected = hmac.new(secret_key, data_check_string.encode(), sha256).hexdigest()`.
   - Compare with `hmac.compare_digest(expected, received_hash)`. A missing `hash` is 401 `missing_hash`; a mismatch is 401 `bad_hash`.
5. **Freshness** by the injected `Clock`, never `datetime.now()`. `auth_date` is an integer of Unix seconds; missing or not an integer is 401 `malformed`. With `now` the clock's instant:
   - `now - auth_date > DEFAULTS.initdata_max_age` (24 h) is 401 `expired`. Exactly 24 h old is accepted; 24 h + 1 s is refused.
   - `auth_date - now > DEFAULTS.initdata_future_skew` (5 min) is 401 `future`. 5 min ahead is accepted; 6 min ahead is refused.
6. **User.** The `user` field is JSON with an integer `id`; missing or unparsable is 401 `malformed`. That `id` is the `telegram_user_id`.
7. **Membership, every request.** `Users.resolve(telegram_user_id) -> Actor`, which returns `STRANGER` for unknown and removed users. An actor of kind `none` (a stranger, or a member removed since the app was opened) is 403 `not_a_member`. A member removed between two requests is refused on the second.
8. The check order is: header present → parse → hash → `auth_date` → `user` → membership → per-member rate limits (§6) → handler.
9. A 401 carries `WWW-Authenticate: tma`.
10. **Logging.** Never log `initData`, any field of it, its hash, or the `Authorization` header. Authentication logs carry only the outcome code (§7), the route template and, once known, the `telegram_user_id` and `member_id`.

## 4. Development bypass

1. Setting `WEB_DEV_BYPASS` (env, default `0`, `config.md`).
2. With `WEB_DEV_BYPASS=1` and `ENV` other than `dev`, `plantnurse.web.register` raises `RuntimeError("WEB_DEV_BYPASS requires ENV=dev")`, so `build_app` fails and the application does not start. The check lives only there; the foundation does not check it.
3. A request is admitted by the bypass only when all hold: `ENV=dev`; `WEB_DEV_BYPASS=1`; the ASGI peer `scope["client"][0]` is `127.0.0.1` or `::1`; the raw request headers contain none of `X-Forwarded-For`, `X-Real-IP`, `Forwarded`, `CF-Connecting-IP` (checked case-insensitively on `scope["headers"]`, because proxy-header middleware can rewrite the peer); and the request has no `Authorization` header.
4. An admitted request acts as the admin: `Users.admin()` turned into an `Actor` with `member_actor(member.id, Role.admin)`. With no admin yet, the request is 403 `not_a_member`.
5. A request with an `Authorization` header is always validated as §3, bypass or not. A request that fails any bypass condition is handled as §3 (so with no header it is 401 `missing`).
6. Bypassed requests pass the per-member limits of §6 like any other.

## 5. Headers

Installed by `register` as one middleware on the whole application; it sets these on every response, including errors, 404s, `/healthz` and the fault hook, overriding any value a handler set.

1. `Content-Security-Policy: default-src 'self'; script-src 'self' https://telegram.org; style-src 'self'; img-src 'self' blob: data:; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors https://web.telegram.org` — this exact string (`CSP` in `web/constants.py`).
2. `X-Content-Type-Options: nosniff`.
3. `Referrer-Policy: no-referrer`.
4. **Never** `X-Frame-Options`: the middleware removes it if anything set it.
5. `Cache-Control` by path, exactly as §2.1.
6. No `Set-Cookie` on any response. No CORS headers (the app is same-origin).

## 6. Rate limits

Clock source: the injected `Clock` (its UTC instant). In-process state; a restart resets it.

1. **Per member** (after authentication, keyed by `member_id`, bypass included):
   - Requests: at most `DEFAULTS.miniapp_requests_per_10s` (30) accepted requests in any 10 s sliding window (`RATE_WINDOW`, §15).
   - Writes (`POST`, `PUT`, `PATCH`, `DELETE`): at most `DEFAULTS.miniapp_writes_per_10s` (5) accepted writes in the same window. A write counts against both limits.
   - A request is refused when the limit is already reached inside `(now - window, now]`. Refused requests are not counted. Another member is unaffected.
2. **Failed authentication** (global, all callers): at most `DEFAULTS.miniapp_failed_auth_per_min` (30) 401 outcomes in any 60 s sliding window (`FAILED_AUTH_WINDOW`, §15). When 30 are already in the window, a request whose authentication fails gets 429 instead of 401 and is not counted. A request that authenticates is never refused by this limit.
3. Over a limit: 429, header `Retry-After: <seconds>` = `ceil(oldest counted instant + window - now)`, at least 1, and body `{"error": "rate_limited", "retry_after_s": <same number>}`.
4. All `/api/` requests count, including photo fetches. The frontend loads thumbnails lazily (only those in view).

## 7. Errors

Every error response from `/api/` is JSON with an `error` code. Domain errors map as follows (`web/errors.py`, T23):

| Source | Status | Body |
|---|---|---|
| no or unusable credential | 401 | `{"error": "unauthenticated", "reason": "missing" \| "malformed" \| "missing_hash" \| "bad_hash" \| "expired" \| "future"}` |
| not a member (§3.7) | 403 | `{"error": "not_a_member"}` |
| `PermissionDenied(operation, actor_kind)` | 403 | `{"error": "permission_denied", "operation": "<operation>"}` |
| `NotFound(entity, id)` | 404 | `{"error": "not_found", "entity": "<entity>", "id": <id>}` |
| unknown `/api/` path | 404 | `{"error": "not_found", "entity": "route", "id": null}` (no authentication runs) |
| wrong method | 405 | `{"error": "method_not_allowed"}` |
| `Conflict(reason, current)` | 409 | `{"error": "conflict", "reason": "<reason>", "current": <current state as the endpoint's response model>}` |
| `Refused(code, detail)` | 409 | `{"error": "<code>", "detail": <detail or null>}` — e.g. `{"error": "undo_expired", "detail": null}` |
| `ValidationFailed(field, reason)` | 422 | `{"error": "validation_failed", "field": "<field>", "reason": "<reason>"}` |
| request validation (pydantic) | 422 | same shape, for the first error in pydantic's order (rule 2) |
| rate limit | 429 | `{"error": "rate_limited", "retry_after_s": <int>}` + `Retry-After` |
| `NotAvailable(reason)` not handled by the endpoint | 503 | `{"error": "not_available", "reason": "<UnavailableReason>"}` |
| anything else | 500 | `{"error": "internal"}` |

1. A `Refused` code is never `conflict`, `validation_failed` or another code in this table.
2. Request-validation field names: the error location without its first element (`body`, `query`, `path`), joined with `.`, list indices as numbers: `room.windows.1.offset_m`. `reason` is the pydantic error `type` (`missing`, `greater_than`, `extra_forbidden`, `literal_error`, …), the reason a service raised (for example `not_for_kind` from `Tasks.complete`), or one of the named reasons of §10 (`outside_floor`, `exceeds_ceiling`, `not_for_kind`, `not_offered`, `kind_changed`, `outdoor_fields_required`, `outdoor_fields_forbidden`, `exact_height_required`). A `ValidationFailed` from the geometry fit rule (`light-weather.md` §2.11) keeps its reason, one of the fixed codes listed there, and gets its field in the same form, under the request's prefix: `windows[1].offset_m` becomes `room.windows.1.offset_m`.
3. A 409 `conflict` body's `current` is what the client shows instead of its stale copy (for a room: `RoomOut`; for an outdoor spot: `OutdoorSpotOut`).
4. A 500 is logged with the exception type, route template and `member_id`; never the request body, headers or query.
5. Every integer id and revision in a path, query or body (plant, room, photo, occurrence, alert, undo target, `seen_care_revision`, `expected_revision`, `expected_room_revision`, `plant_id` query) is bounded in the request model, ids `1 <= value <= 2**63 - 1` and revisions `0 <= value <= 2**63 - 1` (a care-state revision starts at 0), so a value SQLite cannot hold is 422 `greater_than_equal` / `less_than_equal` and never reaches the database (2026-12-06, QA).

## 8. JSON conventions

1. Field names snake_case. Enums by value (`domain.md` §2). IDs are JSON numbers. Every key is always present; absent values are `null`.
2. Instants: ISO 8601 in UTC with a `Z` suffix. Household-local dates: `YYYY-MM-DD`. The frontend converts instants to the household zone (`time_zone` from `/api/me`) for display.
3. Lengths in metres; the web package rounds every length in a request to the millimetre (`round(v, 3)`) before validating and saving, so what is saved is what is returned. Angles in degrees, not rounded. Light in mol/m²/day; sun in hours per day.
4. Request models are frozen pydantic models with `extra="forbid"` and `allow_inf_nan=False`; response models are frozen pydantic models. Lists are tuples.
5. Responses carry photo IDs (`AttachmentId`), never URLs. The client builds `/api/photos/<id>/thumbnail` and `/api/photos/<id>/1568` itself and fetches them with the header.
6. Every write is idempotent where the protocol is: care, readings, growth and completions carry a client-generated `operation_id` (`OperationId`, an annotated `str` in `plantnurse.domain.ids`, `domain.md` §1; the client uses `"web:" + crypto.randomUUID()`, one per user tap, reused only when retrying that tap).
7. All successful writes return 200.

## 9. Shared response models

`MemberRef` and `PlantRef` live in `web/models.py` (T23) and are imported by T24 and T33. The others live in `web/screen_models.py` (T33).

```python
class MemberRef(BaseModel):            # from Users.member: Member.id, Member.display_name
    member_id: MemberId
    display_name: str                  # a removed member keeps their name

class PlantRef(BaseModel):
    plant_id: PlantId
    nickname: str
    status: PlantStatus

class ClaimView(BaseModel):
    claimant: MemberRef
    state: ClaimState                  # active -> "<name> is on it"; expired_unconfirmed -> "claimed, not confirmed"
    expires_at: datetime

class ResponseOption(BaseModel):
    response: TaskResponse
    label: str                         # display wording (§11)
    check_kind: CheckKind | None = None       # set iff response == reading
    level: ReadingLevel | None = None         # set iff response == reading
    observation: ObservationKind | None = None  # set iff response == observed

class OccurrenceItem(BaseModel):
    occurrence_id: OccurrenceId
    plant: PlantRef
    room_id: RoomId | None
    room_name: str | None
    kind: TaskKind
    origin: TaskOrigin
    state: TaskState                   # open or snoozed
    due_on: date
    earliest_on: date
    latest_on: date
    must_do: bool                      # today >= latest_on
    overdue: bool                      # today > latest_on
    care_state_revision: int           # the plant's, at read time; sent back as seen_care_revision
    responses: tuple[ResponseOption, ...]
    snooze_to: date | None             # tomorrow when snooze is offered (§11.3), else null
    can_claim: bool
    can_release_claim: bool
    claim: ClaimView | None            # from Occurrence.claim
    hint: Literal["send_in_chat", "answer_in_chat"] | None

class RecordRef(BaseModel):
    kind: Literal["care", "reading", "growth"]
    id: int                            # CareEntryId, ReadingId or GrowthEntryId
    recorded_at: datetime              # the record's recorded_at; for a completion, Completed.occurrence.resolved_at (same transaction)
    undo_until: datetime | None        # recorded_at + DEFAULTS.undo_window when this actor may undo it (the member who recorded it, or the admin); else null. Display only: Care.undo decides.

class PlantStateOut(BaseModel):        # returned by every care write; care_state_revision from Plant
    plant_id: PlantId
    care_state_revision: int
    items: tuple[OccurrenceItem, ...]  # Tasks.open_for_plant(plant_id), ordered as §10.11 rule 2
```

## 10. Endpoints

Every endpoint below requires §3 authentication and passes §6 limits. "Read: any member" means admin and helper alike.

### 10.1 `GET /api/me` (T23, `web/api/me.py`)

```python
class MeOut(BaseModel):
    member: MemberRef
    role: Role
    is_admin: bool
    time_zone: str                     # Household.time_zone()
    today: date                        # household-local date by the injected clock
    language: Language                 # the member's language; the Mini App follows it (i18n.md §6)
```
Calls: `Users.member(actor.member_id)`, `Household.time_zone()`. 200; 401; 403.

### 10.2 `GET /api/household` (T23, `web/api/household.py`)

```python
class StatusCounts(BaseModel):
    total: int
    healthy: int
    stressed: int
    critical: int

class HouseholdOut(BaseModel):
    plants: StatusCounts               # non-archived plants
    rooms: int
    due_today: int                     # len(Tasks.due_on(today))
    # next_care_day below: the first care day after today, never today itself, as /api/dashboard (QA round 5, 2026-12-16)
    must_do_today: int                 # of those, latest_on <= today
    attention: int                     # len(Engine.attention())
    next_care_day: date | None
    next_care_day_plant_count: int
    missing_facts: int                 # Inventory.missing_fact_count()
    location_set: bool                 # Household.location() is not None
    report_unseen: bool                # CareAdvisor.report_unseen(actor.member_id)
```
Calls: `Inventory.plants()`, `Inventory.rooms()`, `Tasks.due_on(today)`, `Engine.attention()`, `Engine.upcoming(today, 14)`, `Inventory.missing_fact_count()`, `Household.location()`, `CareAdvisor.report_unseen(member_id)`. 200; 401; 403.

### 10.3 `GET /api/attributions` (T23, `web/api/household.py`)

```python
class AttributionsOut(BaseModel):
    weather: str                       # "Weather data by Open-Meteo.com"
    climate: str                       # "Generated using Copernicus Climate Change Service information"
```
Values: `ATTRIBUTION_OPEN_METEO` and `ATTRIBUTION_COPERNICUS` of `plantnurse.domain.light_weather` (equal to `Weather.attributions()`). The dashboard shows `weather` beside the weather line; the sun chart and heatmap screens show `climate` in small text. 200; 401; 403.

### 10.4 Photos (T23, `web/api/photos.py`)

`GET /api/photos/{attachment_id}/thumbnail` and `GET /api/photos/{attachment_id}/1568`.

1. Calls `Photos.stored(attachment_id, PhotoSize.thumbnail)` or `Photos.stored(attachment_id, PhotoSize.px1568)`; the service regenerates a missing derived copy.
2. 200 with the exact `StoredImage.data` bytes, `Content-Type: <StoredImage.media_type>`, `Content-Length`, `Cache-Control: no-store`. Read: any member.
3. Any other size segment (including `original` and `2576`) is 404 `route`. Unknown or deleted attachment: 404 `{"entity": "attachment"}`. 401; 403; 429.
4. No endpoint returns a URL that carries a credential; the frontend loads images with `fetch` plus the header and shows them as `blob:` URLs, revoked when the image leaves the screen.

### 10.5 `GET /api/plants` (T33, `web/api/plant_detail.py`)

```python
class PlantListItem(BaseModel):
    plant: PlantRef
    species_name: str | None
    room_id: RoomId | None
    room_name: str | None
    outdoor: bool

class PlantsOut(BaseModel):
    plants: tuple[PlantListItem, ...]  # non-archived, ordered by nickname (casefold), then plant_id
```
Calls: `Inventory.plants()`, `Inventory.rooms()`. Used by the heatmap's plant selector. 200; 401; 403.

### 10.6 `GET /api/rooms` (T24, `web/api/rooms.py`)

```python
class RoomListItem(BaseModel):
    room_id: RoomId
    name: str
    kind: RoomKind
    rotation_deg: float
    revision: int
    plant_count: int
    plants: tuple[PlantRef, ...]       # current placements in this room, by nickname then id

class RoomsOut(BaseModel):
    rooms: tuple[RoomListItem, ...]    # by name (casefold), then room_id; the frontend lists kind == outdoor separately, each plant opening the outdoor form
```
Calls: `Inventory.rooms()`, `Inventory.plants(room_id=room_id)` per room. Read: any member. 200; 401; 403.

### 10.7 `GET /api/rooms/{room_id}` (T24, `web/api/rooms.py`)

```python
class ObstructionOut(BaseModel):
    elevations: tuple[float, ...]      # Window.obstruction.elevations_deg: 24 sectors, absolute compass, domain.md §5
    preset: ObstructionPreset | None   # the preset whose obstruction_profile(preset, rotation_deg, wall) equals elevations, else null ("custom")

class WindowOut(BaseModel):
    window_id: WindowId
    wall: Wall
    offset_m: float
    width_m: float
    height_m: float
    sill_m: float
    reveal_depth_m: float
    glazing: GlazingPreset
    glazed_fraction: float
    opens_for_airing: bool
    obstruction: ObstructionOut
    overhang_depth_m: float | None     # Window.overhang
    overhang_height_m: float | None

class PlacedPlant(BaseModel):
    plant: PlantRef
    x_m: float | None                  # null: room known, position not
    y_m: float | None
    canopy_height_m: float
    height_preset: HeightPreset
    height_source: HeightSource
    height_is_estimate: bool           # height_source == default
    canopy_width_m: float | None
    width_is_estimate: bool            # canopy_width_m was null; 0.3 m shown (domain.md §5)
    window_id: WindowId | None
    effective_from: datetime

class RoomOut(BaseModel):
    room_id: RoomId
    revision: int
    name: str
    kind: RoomKind
    width_m: float
    depth_m: float
    height_m: float
    rotation_deg: float
    wall_reflectance: WallReflectance
    slab_above: bool | None            # the six outdoor fields come from Room.outdoor; null for indoor rooms
    slab_height_m: float | None
    slab_depth_m: float | None
    railing: Railing | None
    railing_height_m: float | None
    railing_distance_m: float | None
    windows: tuple[WindowOut, ...]     # by wall (A, B, C, D), then offset_m, then window_id
    plants: tuple[PlacedPlant, ...]    # by nickname, then plant_id
```
Calls: `Inventory.room(room_id)`, `Inventory.plants(room_id=room_id)` (each `Plant` carries its current placement). Read: any member. 200; 404 `room`; 401; 403.

The room frame and window-offset convention are `light-weather.md`'s. The frontend converts coordinates only in `webapp/src/geometry/frame.ts` (T24) and tests it against `docs/contracts/fixtures/room_frame_east_west.json`, never a copy.

### 10.8 `PUT /api/rooms/{room_id}` — save geometry with revision (T24, `web/api/rooms.py`, `web/geometry_models.py`)

```python
class ObstructionIn(BaseModel):
    preset: ObstructionPreset | None = None
    elevations: tuple[float, ...] | None = None   # exactly one of preset / elevations; 24 values, each 0..90

class WindowIn(BaseModel):
    window_id: WindowId | None         # null: a new window; an existing id keeps its identity
    wall: Wall
    offset_m: float                    # >= 0
    width_m: float                     # > 0
    height_m: float                    # > 0
    sill_m: float                      # >= 0
    reveal_depth_m: float = 0.2        # 0..1
    glazing: GlazingPreset = GlazingPreset.double
    glazed_fraction: float = 0.75      # > 0 and <= 1
    opens_for_airing: bool = False
    obstruction: ObstructionIn = ObstructionIn(preset=ObstructionPreset.open_sky)
    overhang_depth_m: float | None = None   # both or neither; each > 0
    overhang_height_m: float | None = None

class RoomGeometryIn(BaseModel):
    name: str                          # 1..40 characters (domain.md §6)
    kind: RoomKind                     # must equal the stored kind
    width_m: float                     # > 0
    depth_m: float                     # > 0
    height_m: float                    # > 0
    rotation_deg: float                # 0 <= r < 360
    wall_reflectance: WallReflectance
    slab_above: bool | None = None
    slab_height_m: float | None = None
    slab_depth_m: float | None = None
    railing: Railing | None = None
    railing_height_m: float | None = None
    railing_distance_m: float | None = None
    windows: tuple[WindowIn, ...]

class RoomSaveIn(BaseModel):
    expected_revision: int
    room: RoomGeometryIn
```

Rules:
1. Validation in the web package first (422, field paths under `room.`):
   - every number in its range above (request models);
   - `kind` differs from the stored room: `room.kind`, `kind_changed`;
   - the window fit rule: `validate_room_geometry` (`light-weather.md` §2.11) on the requested room and windows (offset and width within the wall, sill + height within the ceiling, no two windows on one wall overlapping, touching allowed); its `ValidationFailed` is returned with the field mapped as §7 rule 2 (`room.windows.<i>.offset_m`) and its reason;
   - outdoor room: `slab_above` and `railing` required; `slab_height_m`, `slab_depth_m` required and > 0 when `slab_above`; `railing_height_m`, `railing_distance_m` required and > 0 when `railing != none`; else that field, `outdoor_fields_required`. Indoor room: all six null, else that field, `outdoor_fields_forbidden`;
   - every current placement in the room must stay inside the new room, by the bounds and reasons of `validate_position`: `0 <= x <= width` and `0 <= y <= depth`, else `room.width_m` or `room.depth_m`, `outside_floor`; `canopy_height_m <= height`, else `room.height_m`, `exceeds_ceiling`.
2. An `ObstructionIn.preset` is expanded to 24 elevations with `obstruction_profile(preset, rotation_deg, wall)` (`plantnurse.domain.presets`, `domain.md` §5) for the new rotation. The frontend sends `preset` whenever the window shows a preset, so a rotation change re-expands it.
3. Calls `Inventory.save_room(actor, room_id, expected_revision, RoomGeometry)`: each `WindowIn` becomes a `WindowInput` (`id` = `window_id`, `obstruction` = `ObstructionProfile(elevations_deg)`, `overhang` = `Overhang` when both overhang fields are set) and the six outdoor fields an `OutdoorSetup` (`services.md`; a null slab or railing measurement, allowed only when `slab_above` is false or `railing` is `none`, takes the `OutdoorSetup` default). Windows whose `window_id` is absent from the list are deleted; placements that named them keep their position with `window_id` null.
4. 200 `RoomOut` (the new revision). 409 `conflict` with `current: RoomOut` on a stale `expected_revision` (`Conflict("room_revision", current=<Room>)` from Inventory). 422. 403 `permission_denied` for a helper (raised by Inventory; the router does not pre-empt it). 404 `room`. 401; 429.
5. Round trip: after a save, `GET` returns every saved field equal to the millimetre (after rounding, §8.3), including reveal depth, glazing, glazed fraction, opens for airing, overhang, rotation.

### 10.9 `PUT /api/rooms/{room_id}/placements` — place plants (T24, `web/api/placements.py`)

```python
class PlacementIn(BaseModel):
    plant_id: PlantId
    x_m: float
    y_m: float
    height_preset: HeightPreset | None = None   # None keeps the plant's current height and its source (an estimate stays an estimate)
    canopy_height_m: float | None = None   # required iff height_preset == exact; > 0
    canopy_width_m: float | None = None    # > 0 when given

class PlacementsIn(BaseModel):
    placements: tuple[PlacementIn, ...]    # 1..100 entries, each plant at most once
```

Rules:
1. One request places any number of plants into this room (one write for the rate limit, so saving an edited room is two writes).
2. Validation first (422), with the bounds of `validate_position` (`light-weather.md` §2.11): `0 <= x_m <= width`, `0 <= y_m <= depth` of this room (`placements.<i>.x_m` / `.y_m`, `outside_floor`); exact height `<= height_m(room)` (`placements.<i>.canopy_height_m`, `exceeds_ceiling`); missing exact value (`exact_height_required`).
3. An entry equal to the plant's current placement (same room, x, y, preset, height, width after rounding) is skipped, so a retried request writes nothing new.
4. Each other entry calls `Inventory.place(actor, plant_id, PlacementInput)` in list order; each call appends a dated placement and the earlier one stays in history. Two plants may share x and y at different heights. If a call raises, processing stops, the error is returned (§7), and earlier entries stay applied; the client then reloads the room.
5. 200 `RoomOut`. 403 `permission_denied` for a helper (from Inventory). 404 `room` or `plant`. 422. 401; 429.

### 10.10 Outdoor spot (T24, `web/api/outdoor.py`)

An outdoor spot is an outdoor room (shared answers: facing, slab, railing) plus the plant's placement in it (x along the facade, y = distance from the facade, canopy height), as `services.md` defines. There is no per-plant outdoor table.

`GET /api/plants/{plant_id}/outdoor`, `PUT /api/plants/{plant_id}/outdoor`

```python
class OutdoorSpotOut(BaseModel):
    plant_id: PlantId
    room_id: RoomId
    room_name: str
    room_revision: int
    facing_deg: float                  # the room's rotation_deg: outward normal of the building wall
    distance_m: float                  # the placement's y_m (preset 0.8 when null)
    canopy_height_m: float
    height_is_estimate: bool
    slab_above: bool
    slab_height_m: float | None
    slab_depth_m: float | None
    railing: Railing                   # the form shows the type, never a transmittance
    railing_height_m: float | None
    railing_distance_m: float | None
    shared_with: tuple[PlantRef, ...] # other plants in this outdoor room: facing, slab and railing apply to them too

class OutdoorSpotIn(BaseModel):
    expected_room_revision: int
    facing_deg: float                  # 0 <= f < 360
    distance_m: float                  # > 0
    canopy_height_m: float | None = None   # > 0 when given; None keeps the current height and its source
    slab_above: bool
    slab_height_m: float | None = None
    slab_depth_m: float | None = None
    railing: Railing
    railing_height_m: float | None = None
    railing_distance_m: float | None = None
```

Rules:
1. The plant's current placement must be in a room of kind `outdoor`; otherwise 404 `{"entity": "outdoor_spot", "id": <plant_id>}`.
2. PUT validates everything first: the outdoor field rules of §10.8, then `validate_position(room frame with the new geometry, x, distance_m, h)` with x = the current x or `width_m / 2` and h = `canopy_height_m`, or the current canopy height when it is None. Its `ValidationFailed` is reported against the request fields: on `y_m` as 422 `distance_m`, `outside_floor`; on canopy height as 422 `canopy_height_m`, `exceeds_ceiling`. The same mapping applies when `Inventory.place` raises it. Then:
   - if facing, slab or railing fields differ from the room: `Inventory.save_room(actor, room_id, expected_room_revision, RoomGeometry)` with `rotation_deg = facing_deg`, `outdoor` (`OutdoorSetup`) replaced and everything else unchanged; a stale revision is 409 `conflict` with `current: OutdoorSpotOut`;
   - if `distance_m` or `canopy_height_m` differ from the placement: `Inventory.place(actor, plant_id, PlacementInput(room_id, x_m = current x or width_m / 2, y_m = distance_m, height_preset = exact, canopy_height_m, canopy_width_m = current))`;
   - when nothing differs, nothing is written and the revision is not checked.
3. GET: read any member; 200, 404, 401, 403. PUT: 200 `OutdoorSpotOut`; 403 `permission_denied` for a helper (from Inventory); 404; 409; 422; 401; 429.

### 10.11 `GET /api/dashboard` (T33, `web/api/dashboard.py`)

```python
class UpcomingPlantOut(BaseModel):     # from engine.md's PlantUpcoming
    plant: PlantRef
    next_kind: TaskKind | None
    next_on: date | None
    is_estimate: bool

class UpcomingOut(BaseModel):
    next_care_day: date | None
    next_care_day_plant_count: int
    per_plant: tuple[UpcomingPlantOut, ...]   # Upcoming.plants, by next_on (null last), then nickname, then plant_id
    days: tuple[UpcomingDay, ...]             # engine.md's UpcomingDay, as is

class WeatherLineOut(BaseModel):
    state: Literal["ready", "not_available"]
    summary: WeatherSummary | None            # Weather.summary's DTO (light-weather.md), as is
    reason: UnavailableReason | None

class AlertOut(BaseModel):              # from an urgent_alert Nudge (nudges.md)
    nudge_id: NudgeId                  # Nudge.id
    kind: UrgentAlertKind              # content.payload.kind
    plant: PlantRef | None             # Nudge.plant_id
    raised_at: datetime                # content.raised_at
    acknowledged_at: datetime | None
    acknowledged_by: MemberRef | None

class AttentionOut(BaseModel):          # from engine.md's AttentionItem
    plant: PlantRef
    rank: int                                 # 1 = most severe
    reasons: tuple[AttentionReason, ...]      # domain.md §2 enum values, as is

class DashboardOut(BaseModel):
    today: date
    due: tuple[OccurrenceItem, ...]
    upcoming: UpcomingOut
    weather: WeatherLineOut
    attention: tuple[AttentionOut, ...]       # Engine.attention() order kept
    alerts: tuple[AlertOut, ...]              # open urgent alerts, newest first
```
Rules:
1. `due` = `Tasks.due_on(today)` (open and snoozed occurrences whose window includes today), without those for which `Occurrence.on_today_list(today)` is false (owner decision 2026-12-15, combined care days), each composed as §11. The next care day shown with it is the first care day after today, never today itself, as in the bot's `today` screen (QA round 5, 2026-12-16). The next care day is the first care day after today with at least one plant that is not in `due`; its plant count counts only those plants (QA round 5, 2026-12-16).
2. Order of `due` (and of every `items` list): `must_do` first, then plant nickname (casefold), then `kind` value, then `occurrence_id`.
3. Calls: `Tasks.due_on(today)`, `Engine.upcoming(today, 14)`, `Weather.summary(today)` (`NotAvailable` gives `state = not_available` with its reason), `Engine.attention()`, `NudgeStore.open_alerts(today)`, plus §11's calls per item, and `Inventory.plants` / `Inventory.rooms` / `Users.member` for names.
4. With nothing due, the frontend shows "Nothing to do today. Next care day: <weekday> (<n> plants)." from `upcoming`; with no next care day, "Nothing to do today."
5. Read: any member. 200; 401; 403.

### 10.12 `GET /api/plants/{plant_id}` — plant detail (T33, `web/api/plant_detail.py`)

```python
class PlantFactsOut(BaseModel):
    plant: PlantRef
    species_key: SpeciesKey | None
    species_name: str | None
    species_confidence: float | None
    species_confirmed: bool
    medium: GrowingMedium
    pot_size: PotSize
    pot_diameter_cm: float | None
    pot_height_cm: float | None        # (owner decision 2026-12-12)
    pot_material: PotMaterial
    drainage: Drainage
    saucer: bool | None
    plant_height_cm: float | None      # (owner decision 2026-12-12)
    near_radiator: bool
    outdoor: bool
    rain_exposed: bool
    new_to_home_on: date | None
    added_by: MemberRef
    added_at: datetime
    archived: bool
    revision: int
    care_state_revision: int
    latest_photo_id: AttachmentId | None

class PlacementOut(BaseModel):
    room_id: RoomId
    room_name: str
    room_kind: RoomKind
    x_m: float | None
    y_m: float | None
    canopy_height_m: float
    height_preset: HeightPreset
    height_source: HeightSource
    height_is_estimate: bool
    canopy_width_m: float | None
    window_id: WindowId | None
    spot_distance: SpotDistance | None
    spot_side: SpotSide | None
    effective_from: datetime

class Thresholds(BaseModel):           # from light-weather.md's ClassThresholds
    survival: float                    # survival_min, mol/m²/day, level plane
    good_growth: float                 # good_growth_min

class LightVerdictOut(BaseModel):
    state: Literal["ready", "species_unknown", "not_available"]
    reason: UnavailableReason | None
    band: LightBand | None
    scorch: bool | None                # LightVerdict.scorch_risk: a separate flag, never a band
    basis_dli: float | None            # LightVerdict.growing_season_dli: mean of the six brightest months
    light_class: LightClass | None
    sun_tolerance: SunTolerance | None
    thresholds: Thresholds | None
    thresholds_are_estimate: bool      # SpeciesProfile.reviewed is false, or its source is generic
    height_is_estimate: bool           # LightVerdict.height_source == default

class AdviceOut(BaseModel):
    advice: GuardedAdvice              # engine.md's DTO, as is
    members: tuple[MemberRef, ...]     # every member named in advice.evidence and advice.estimates

class CareEntryOut(BaseModel):
    record: RecordRef
    kind: CareKind
    happened_at: datetime
    approximate: bool
    origin: CareOrigin
    member: MemberRef                  # who acted
    recorded_by: MemberRef             # who entered it
    occurrence_id: OccurrenceId | None
    amount_ml: int | None
    strength: FeedStrength | None
    check_result: CheckResult | None

class ReadingOut(BaseModel):
    record: RecordRef
    check_kind: CheckKind
    level: ReadingLevel
    meaning: ReadingMeaning
    happened_at: datetime
    member: MemberRef
    recorded_by: MemberRef

class DecisionOut(BaseModel):
    decision: Decision                 # engine.md's DTO, as is (action, reason, extra_tasks, question, status_suggestion, ...)
    is_current: bool                   # false when it was made for an earlier date

class PlantDetailOut(BaseModel):
    facts: PlantFactsOut
    placement: PlacementOut | None
    light: LightVerdictOut
    standing_risks: tuple[StandingRisk, ...]         # care-advisor.md's DTO, as is, in its words
    best_spot: BestSpotAdvice                        # care-advisor.md's DTO, as is
    advice: AdviceOut | None                         # null for an archived plant (Engine.guarded_advice raises NotFound for it)
    items: tuple[OccurrenceItem, ...]                # Tasks.open_for_plant, §11, ordered as §10.11 rule 2
    recent_care: tuple[CareEntryOut, ...]            # last 20 non-voided, newest first
    recent_readings: tuple[ReadingOut, ...]          # last 20 non-voided, newest first
    decision: DecisionOut | None
    check: CheckWording | None                       # care-advisor.md's DTO, as is; null for water culture
    quick_care: tuple[CareKind, ...]                 # (water, feed, mist, rotate, clean_leaves)
    alerts: tuple[AlertOut, ...]                     # this plant's open urgent alerts
```
Calls: `Inventory.plant`, `Inventory.room`, `Photos.attachments(plant_id, limit=1)`, `SpeciesKnowledge.get(species_key)` (null key or null profile gives `light.state = species_unknown`), `Light.light_verdict(plant_id, light_class, sun_tolerance)` (`NotAvailable` gives `not_available`; thresholds from `LightVerdict.thresholds`), `CareAdvisor.standing_risks(plant_id)`, `CareAdvisor.best_spot(plant_id)`, `CareAdvisor.check_wording(plant_id)`, `Engine.guarded_advice` (active plants only; `advice` is null for an archived plant), `Tasks.open_for_plant`, `Care.entries(plant_id, limit=RECENT_LIMIT)`, `Care.readings(plant_id, limit=RECENT_LIMIT)`, `DecisionStore.current(plant_id, today)` (else `DecisionStore.history(plant_id, limit=1)` with `is_current = false`), `NudgeStore.open_alerts(today, plant_id)`, `Users.member`. Read: any member, archived plants included. 200; 404 `plant`; 401; 403.

The frontend shows the verdict in words (Too dark, Low, Good, Very bright; Scorch risk as a separate flag) with the numbers behind it, and the note that low light is judged on the mean of the six brightest months, so winter alone never makes a plant "too dark". For an outdoor plant `best_spot` has outcome `not_available` with `unavailable_reason = outdoor`, and the frontend shows its `text` ("Spot comparison is for indoor plants.").

### 10.13 `GET /api/plants/{plant_id}/light/monthly` — sun chart (T33, `web/api/light.py`)

```python
class MonthLightOut(BaseModel):
    month: int                         # 1..12
    dli_level: float                   # level plane at canopy height
    dli_tilted: float                  # extra information
    sun_hours: float                   # direct-sun hours: beam reaches the plant and DNI >= 120 W/m²

class MonthlyLightOut(BaseModel):
    state: Literal["ready", "not_available"]
    reason: UnavailableReason | None
    current_month: int                 # household-local
    months: tuple[MonthLightOut, ...]  # 12 entries, January first; empty when not_available
    light_class: LightClass | None
    thresholds: Thresholds | None      # null when the species is unknown
    thresholds_are_estimate: bool
    height_is_estimate: bool
```
Calls: `Light.monthly_profile(plant_id)` (`NotAvailable` gives `state = not_available`; `height_is_estimate` from its `height_source`), `SpeciesKnowledge.get`, `Light.thresholds(light_class)`, `Inventory.plant`. The frontend draws monthly bars against two labelled horizontal lines (survival minimum, good-growth minimum), marks the current month and labels estimates. 200; 404 `plant`; 401; 403.

### 10.14 `GET /api/rooms/{room_id}/heatmap[?plant_id=<id>]` (T33, `web/api/heatmap.py`)

```python
class LegendBin(BaseModel):
    index: int
    min_dli: float
    max_dli: float | None              # null for the top bin
    label: str
    reaches: LightClass | None         # brightest class whose good-growth minimum <= min_dli

class HeatmapSpotOut(BaseModel):
    spot_id: str                       # the spot's index in HeatmapResult.spots, as text; stable within one result
    kind: HeatmapSpotKind
    x_m: float
    y_m: float
    height_m: float                    # sill spots: sill + 0.2 m; others one of heights_m
    window_id: WindowId | None         # the spot's window (light-weather.md §3.7)
    plant_id: PlantId | None           # plant-position spots
    dli_level: tuple[float, ...]       # 12 values of HeatmapSpot.months, January first
    sun_hours: tuple[float, ...]       # 12 values
    bins: tuple[int, ...]              # 12 legend indices, computed by the server
    suitable: bool | None              # set only when a plant is selected and its class is known

class SpotPosition(BaseModel):
    x_m: float
    y_m: float
    height_m: float

class HeatmapOut(BaseModel):
    state: Literal["ready"]
    stale: bool                        # true: a newer result is being computed
    room_id: RoomId
    computed_at: datetime
    heights_m: tuple[float, ...]       # (0.3, 0.8, 1.2)
    spots: tuple[HeatmapSpotOut, ...]
    legend: tuple[LegendBin, ...]
    selected_plant_id: PlantId | None
    selection: Literal["none", "ready", "species_unknown"]
    selected_plant_position: SpotPosition | None   # when the selected plant stands in this room

class HeatmapPendingOut(BaseModel):
    state: Literal["preparing", "not_available"]
    reason: UnavailableReason | None   # set for not_available
```
Rules:
1. Reads only: `Light.heatmap(room_id) -> HeatmapView`. The endpoint never computes light.
   - `ready(result)`: 200 `HeatmapOut`, `stale = false`.
   - `computing(previous)` with a previous result: 200 `HeatmapOut` from it, `stale = true`; no request is made.
   - `computing(None)`, or `not_available` with reason `not_computed` or `computing`: call `Light.request_heatmap(room_id)` once, then 202 `{"state": "preparing", "reason": null}`.
   - `not_available` with any other reason (`no_location`, `no_placement`, `service_unavailable`): 200 `{"state": "not_available", "reason": ...}`, no request.
2. `request_heatmap` is itself idempotent (`light-weather.md`): two requests while preparing call it once each and one job is queued.
3. Legend: the five classes' good-growth minimums from `Light.thresholds(light_class)`, sorted, are the bin edges, giving six bins from 0. Labels: bin 0 `"Under <e1> mol/m²/day · too dark for most plants"`; bin i `"<e_i>–<e_i+1> · <class phrase>"`; top bin `"<e_5>+ · full sun"`, numbers in shortest form (1.5, 3, 15). Class phrases: low_light "low-light plants", medium "medium-light plants", bright_indirect "bright indirect light", some_direct_sun "some direct sun", full_sun "full sun". A value v is in bin i when `min_dli <= v < max_dli`.
4. With `plant_id`: the class from `SpeciesKnowledge.get(plant.species_key)`; if known, `Light.suitable_spots(room_id, light_class)` decides `suitable` for every spot (`RatedSpot.suits`, matched to the result's spots by kind, position and height; `selection = ready`); if unknown, `selection = species_unknown` and every `suitable` is null. Unknown plant: 404 `plant`.
5. Read: any member. 200; 202; 404 `room`/`plant`; 422 `room_id` for an outdoor room (`ValidationFailed` from Light); 401; 403.
6. Frontend: canvas drawn through `frame.ts`; month slider over the 12 values; height selector (0.3, 0.8, 1.2 m) filters `wall_band` and `plant` spots only; sill spots always shown, labelled "on the sill"; bins carry text labels or patterns, never colour alone; selected-plant highlighting uses `suitable` only. While `preparing` it shows "Light map is being prepared" and polls after 2 s, then 5 s, then every 15 s, stopping after 5 minutes with a retry button.

### 10.15 `GET /api/plants/{plant_id}/timeline` (T33, `web/api/timeline.py`)

```python
class TimelinePhoto(BaseModel):
    type: Literal["photo"]
    happened_at: datetime              # attached_at
    attachment_id: AttachmentId
    source: PhotoSource
    view_type: ViewType
    uploader: MemberRef

class TimelineStatus(BaseModel):
    type: Literal["status"]
    happened_at: datetime
    old_status: PlantStatus | None
    new_status: PlantStatus
    source: StatusSource | None
    reason: str | None
    member: MemberRef | None           # null for the system

class TimelineCare(BaseModel):
    type: Literal["care"]
    happened_at: datetime
    entry: CareEntryOut

class TimelineOut(BaseModel):
    plant_id: PlantId
    items: tuple[TimelinePhoto | TimelineStatus | TimelineCare, ...]
    truncated: bool
```
Rules:
1. Calls `Photos.attachments(plant_id, limit=TIMELINE_LIMIT)`, `Health.status_history(plant_id, since=None)`, `Care.entries(plant_id)` (non-voided).
2. Items ordered by `happened_at` ascending; ties by type (`status`, `care`, `photo`), then id. At most `TIMELINE_LIMIT` (1000) items: the newest kept, `truncated = true` when cut.
3. Photos are IDs; the strip and the two-photo compare slider load them with `loadImage`.
4. Read: any member. 200; 404 `plant`; 401; 403.

### 10.16 `POST /api/occurrences/{occurrence_id}/complete` (T33, `web/api/care.py`)

```python
class CompleteIn(BaseModel):
    seen_care_revision: int            # OccurrenceItem.care_state_revision the screen showed
    response: TaskResponse
    check_kind: CheckKind | None = None   # set iff response == reading; must match the offered option
    level: ReadingLevel | None = None
    observation: ObservationKind | None = None
    operation_id: OperationId
    override_stale: bool = False       # "I already watered it"

class CompleteOut(BaseModel):
    outcome: Literal["completed", "already_resolved", "advice_changed"]
    occurrence_id: OccurrenceId
    record: RecordRef | None           # completed: the record Completed.record_ref names when it is a care entry, a reading or a growth entry; else null
    hint: Literal["send_photo_in_chat"] | None   # completed with found_something
    resolved_by: MemberRef | None      # already_resolved: AlreadyResolved.by (null when the system resolved it)
    resolved_at: datetime | None       # already_resolved: AlreadyResolved.at
    can_water_too: bool                # already_resolved and kind == water: "I watered it too"
    advice: AdviceOut | None           # advice_changed: the current position
    evidence: tuple[Evidence, ...]     # advice_changed: services.md's Evidence, as is
    can_override: bool                 # advice_changed and kind water or refill: "I already watered it"
    state: PlantStateOut
```
Rules:
1. The web package first checks the request against the occurrence's offered options (§11): a `response` not in `TASK_RESPONSES[kind]` is 422 `response`, `not_for_kind` (the field and reason `Tasks.complete` raises); a response the Mini App does not offer (for example `photo_sent`), or a `response`/`check_kind`/`level`/`observation` combination not among the offered options, is 422 `response`, `not_offered`.
2. Then one call: `Tasks.complete(actor, occurrence_id, seen_care_revision, CompletionInput(response=response, check_kind=check_kind, level=level, observation=observation), operation_id=operation_id, override_stale=override_stale)`. For a `feed` task the request carries no strength, so `CompletionInput.strength` is `None` and `Tasks.complete` records the strength `Engine.guarded_advice(plant_id).feed` gives (half when half, otherwise full; `services.md` Tasks). The web package does not call `Engine.can_complete` itself; `Tasks.complete` runs the guard check (`CareGuard.can_complete`) inside its transaction and returns `Completed`, `AlreadyResolved` or `AdviceChanged` (`services.md` §2).
3. All three outcomes are 200. `completed` writes exactly one record linked to the occurrence (a not-ready reading on a watering re-dates the task through the engine instead of resolving it). A ready reading that opens a must-do watering for today shows up in `state.items`, so the screen then offers Watered.
4. **Already resolved:** the client offers "I watered it too" when `can_water_too`; it sends `POST /api/plants/{plant_id}/care` with `kind = water` (§10.19), which logs a second real watering.
5. **Advice changed:** nothing is written. `advice` comes from `Engine.guarded_advice(plant_id)` called after the outcome. The client shows `advice` and `evidence` and, for `water` and `refill`, offers the override; choosing it resends this request with `override_stale = true` and a new `operation_id`, which records the watering as it happened. Real care is never refused: any other care can still be logged with §10.19.
6. **Replay:** a request whose `operation_id` was already used writes nothing and returns the first call's outcome.
7. A stale `seen_care_revision` only matters where the engine says so: a rotation on a stale screen still completes.
8. Helpers may complete. 200; 404 `occurrence`; 422; 401; 403; 429.

### 10.17 Claim (T33, `web/api/care.py`)

`POST /api/occurrences/{occurrence_id}/claim` calls `Tasks.claim(actor, occurrence_id)`. `DELETE /api/occurrences/{occurrence_id}/claim` calls `Tasks.release_claim(actor, occurrence_id)`. No body. Response 200 `PlantStateOut`; every screen then shows "<name> is on it" from `ClaimView`. A claim never records care. 404; 409 (`Refused` codes of `Tasks.claim`: `not_claimable`, `already_claimed`); 401; 403 (releasing another member's claim as a helper); 429.

### 10.18 Snooze (T33, `web/api/care.py`)

`POST /api/occurrences/{occurrence_id}/snooze`, no body. Snoozes to tomorrow (household-local): `Tasks.snooze(actor, occurrence_id, today + 1 day)`. 200 `PlantStateOut`. 409 `{"error": "not_allowed"}` or `{"error": "past_limit"}` (`Refused`). 404; 401; 403; 429.

### 10.19 `POST /api/plants/{plant_id}/care` — direct care log (T33, `web/api/care.py`)

```python
class CareIn(BaseModel):
    kind: CareKind
    operation_id: OperationId
    amount_ml: int | None = None       # > 0 and <= 100_000 (100 litres; QA 2026-12-06)
    strength: FeedStrength | None = None
    check_result: CheckResult | None = None

class CareOut(BaseModel):
    record: RecordRef
    resolved_occurrence_ids: tuple[OccurrenceId, ...]
    state: PlantStateOut
```
Calls `Care.log_care(actor, plant_id, CareInput(kind=kind, happened_at=clock.now(), amount_ml=amount_ml, strength=strength, check_result=check_result), operation_id=operation_id)`; `record` from `CareLogged.entry`. The service resolves a matching open task, and a logged watering also resolves an open check for that plant; a logged watering starts a new care cycle, so the plant has no current reading afterwards. Always accepted from a member (guards limit advice, never records). Replay by `operation_id` returns the original record. 200; 404 `plant`; 422; 401; 403; 429.

### 10.20 `POST /api/plants/{plant_id}/readings` (T33, `web/api/care.py`)

```python
class ReadingIn(BaseModel):
    check_kind: CheckKind
    level: ReadingLevel
    operation_id: OperationId

class ReadingOutcomeOut(BaseModel):
    record: RecordRef
    meaning: ReadingMeaning
    opened_watering_id: OccurrenceId | None   # a ready reading opened a must-do watering for today
    released_claim_ids: tuple[OccurrenceId, ...]
    state: PlantStateOut
```
Calls `Care.record_reading(actor, plant_id, ReadingInput(check_kind=check_kind, level=level, happened_at=clock.now()), operation_id=operation_id)` → `ReadingRecorded` (`record` from its `reading`, `meaning` from `reading.meaning`). A level that does not belong to the check kind (`care-rules.md` §1) is 422 from the service. Meter numbers are not accepted here. 200; 404; 422; 401; 403; 429.

### 10.21 `POST /api/plants/{plant_id}/growth` — new growth (T33, `web/api/care.py`)

```python
class GrowthIn(BaseModel):
    note: str | None = None            # at most 2,000 characters (the note limit, domain.md §6)
    operation_id: OperationId

class GrowthOut(BaseModel):
    record: RecordRef                  # kind growth
```
Calls `Health.record_growth(actor, plant_id, note=note, happened_at=clock.now(), operation_id=operation_id)`. Replay by `operation_id` returns the original entry. 200; 404; 422; 401; 403; 429.

### 10.22 `POST /api/undo` (T33, `web/api/care.py`)

```python
class UndoIn(BaseModel):
    kind: Literal["care", "reading", "growth"]
    id: int

class UndoOut(BaseModel):
    result: Literal["undone", "already_undone"]
    state: PlantStateOut | None        # undone: the record's plant (UndoResult.plant_ids, one for these kinds); null for already_undone (plant_ids is empty), the client reloads
```
Calls `Care.undo(actor, UndoTarget(kind=kind, id=id))`. Within `DEFAULTS.undo_window` (10 min, injected clock) by the member who recorded it or the admin it voids the record, reopens the occurrence with its original window and cancels any successor. A second undo does nothing: `UndoResult.undone` is false and the result is `already_undone`. After the window: 409 `{"error": "undo_expired", "detail": null}`. Another helper: 403 `permission_denied`. 404; 422; 401; 429.

### 10.23 `POST /api/alerts/{nudge_id}/acknowledge` (T33, `web/api/care.py`)

Calls `NudgeStore.acknowledge(nudge_id, actor)`; every copy in the chats then shows who acknowledged. No body. 200 `AlertOut`. A second acknowledgement keeps the first one's member and time. 404 `nudge`; 409 `not_an_alert` (`Refused`) for a nudge that is not an urgent alert, 409 `cancelled` (`Refused`) for a cancelled alert; 401; 403; 429.

## 11. Response options per task kind (T33)

### 11.1 Composition

For each occurrence the web package composes `OccurrenceItem.responses`, `snooze_to`, `can_claim`, `can_release_claim` and `hint` from shared truths only:

1. `TASK_RESPONSES[kind]` (`plantnurse.domain.services`, the `care-rules.md` §8 table in code) gives the responses for the kind. `photo_sent` is never offered in the Mini App, and neither is an intake answer: photos and fact answers arrive through the chat (an intake answer goes through the method that owns the fact, `care-rules.md` §8).
2. `reading` expands to options from `CareAdvisor.check_wording(plant_id)` (`check_kind` from the wording): for `check` and `reservoir_check`, one per answer, labelled with its `label`; for `water` and `refill`, one per answer whose `not_yet_label` is set, labelled with it. No wording (water culture): no reading options.
3. `observed` expands to one option per `ObservationKind` in enum order: Same, Better, Worse, New growth, Symptom gone.
4. Labels for the others: watered "Watered"; done "Done"; nothing_found "Nothing found"; found_something "Found something"; not_now "Not now"; acknowledged "Acknowledge".
5. `snooze_to` = tomorrow when `Engine.snooze_limit(occurrence_id)` is not null and tomorrow ≤ that limit; else null. The engine's null covers stressed and critical plants, follow-ups, treatments, and the kinds `check`, `reservoir_check`, `photo_request` and `intake_question`.
6. `can_claim` = kind is `water` or `refill` and no claim held by another member: an active or `expired_unconfirmed` claim of someone else blocks it (`services.md`: such a claim is never taken over), while the claimant may claim again to renew an `expired_unconfirmed` claim (an active claimant is offered release); `can_release_claim` = the actor holds the active claim. `claim` from the occurrence's claimant, claim state and expiry.
7. `hint`: `photo_request` → `send_in_chat`; `intake_question` → `answer_in_chat`; else null.

### 11.2 Resulting offers (the conformance target for the web tests)

| Kind | Offered in the Mini App |
|---|---|
| `water`, `refill` | Watered; each "Not yet" answer of the plant's wording; claim; snooze when allowed |
| `check`, `reservoir_check` | the three answers of the plant's wording |
| `water_change`, `flush`, `rotate`, `clean_leaves`, `feed`, `mist`, `humidity_care`, `pest_treatment`, `isolate`, `set_traps` | Done; snooze when allowed |
| `risk_fix`, `seasonal_advice` | Done; Not now; snooze when allowed |
| `pest_check`, `repot_check`, `pest_inspection` | Nothing found; Found something (result hint: send a photo in the chat); snooze when allowed |
| `follow_up`, `rescue_checkpoint` | Same; Better; Worse; New growth; Symptom gone |
| `photo_request` | Not now; hint "Send it in the chat" |
| `intake_question` | Not now; hint "Answer it in the chat" |

Wording and labels are `care-advisor.md`'s check-wording table (`label`, `not_yet_label`); the web package copies them, it never writes its own.

### 11.3 Plant detail quick care

`quick_care` = water, feed, mist, rotate, clean_leaves (`POST .../care`), plus "New growth" (`POST .../growth`) and the reading options of `check` (`POST .../readings`). For a water-culture plant, water logs as `water_change`, as the bot does (QA round 8).

## 12. Roles

1. Read endpoints: admin and helper.
2. Care writes (complete, claim, release, snooze, care, readings, growth, undo of one's own record, alert acknowledge): admin and helper.
3. Inventory writes (room save, placements, outdoor spot): admin only. The web package refuses a helper's request with 403 `permission_denied` before it validates the body or looks anything up (QA round 7: a helper learns nothing from a 404 or 422 first); the service's own `PermissionDenied` stays as the second line.
4. Helpers set spot and height only in the chat (answering an intake question, or for a plant they added within 24 h, `services.md`); the Mini App offers them no placement editing.
5. The frontend hides editing controls when `/api/me` says `is_admin = false`; that is presentation, not enforcement.

## 13. Frontend rules

The frontend must:
1. Send `Authorization: tma <Telegram.WebApp.initData>` on every `/api/` request, read fresh from `Telegram.WebApp.initData` each time.
2. Load every image with `fetch` plus the header and show it through a revoked-on-unmount `blob:` URL.
3. Handle errors: 401 shows "This session has expired. Close the app and open it again from the chat." and keeps caller state (unsaved room edits survive); 403 `not_a_member` shows "You are no longer a member of this household."; 403 `permission_denied` shows "Only the admin can change this."; 409 `conflict` hands `current` to the caller; 429 waits `Retry-After` and retries once.
4. Keep unsaved room-editor drafts in `localStorage` (or Telegram `DeviceStorage`) keyed by `member_id`, room ID and the room revision the edit started from.
5. Convert room coordinates only in `webapp/src/geometry/frame.ts`.

The frontend must never:
1. Put `initData`, its hash or any credential in a URL, query, fragment, cookie, `localStorage`, `DeviceStorage` or log; or send `location.href` or its fragment to the server or a log.
2. Compute a care rule: guards, windows, which responses a task offers, snooze limits, claim eligibility, undo eligibility (it shows `undo_until` and lets the server decide), whether a reading means ready.
3. Compute a light rule: verdicts, scorch, thresholds, suitability of a spot, legend bins.
4. Carry information by colour alone: verdicts, threshold lines and heatmap bins carry text labels or patterns.

## 14. Foundation endpoints (owned by `app.md`, listed here for consumers)

1. `GET /healthz` (T01). No authentication. Body: `{"status": "ok" | "fail", "checks": {"polling": {"state": "ok" | "stale" | "offline" | "starting", "age_s": number | null}, "scheduler": {"state": "ok" | "stale" | "starting", "age_s": number | null}, "database": {"state": "ok" | "error"}}}`. 200 only when polling is `ok`, `offline` or `starting`, the scheduler is `ok` or `starting`, and the database is `ok` (`starting` = no heartbeat yet and the process up under 120 s); otherwise 503. No secrets, versions or configuration values. The web header middleware adds §5's headers with `Cache-Control: no-store`.
2. `POST /__dev/fault/{loop}`, `loop` in `polling`, `scheduler`, `web` (T01). Registered only when `ENV=dev`; loopback peer only; no `tma` authentication; ends the named loop so the supervisor exits. Absent otherwise: in production the path is 404. Status and body as `app.md` defines.

## 15. Constants

`web/constants.py` (T23 writes every value below, each with a one-line note; T24 and T33 import them):

| Name | Value |
|---|---|
| `CSP` | the string of §5.1 |
| `FORWARDING_HEADERS` | `x-forwarded-for`, `x-real-ip`, `forwarded`, `cf-connecting-ip` |
| `LOOPBACK_PEERS` | `127.0.0.1`, `::1` |
| `RATE_WINDOW` | 10 s (the window of the per-member limits) |
| `FAILED_AUTH_WINDOW` | 60 s |
| `TIMELINE_LIMIT` | 1000 (starting value) |
| `RECENT_LIMIT` | 20 (starting value) |

From `config.md`: `DEFAULTS.initdata_max_age` (24 h), `DEFAULTS.initdata_future_skew` (5 min), `DEFAULTS.miniapp_requests_per_10s` (30), `DEFAULTS.miniapp_writes_per_10s` (5), `DEFAULTS.miniapp_failed_auth_per_min` (30), `DEFAULTS.undo_window` (10 min); env `ENV`, `TELEGRAM_BOT_TOKEN`, `WEB_DEV_BYPASS`, `WEBAPP_DIST_DIR`, `DATA_DIR`, `MINIAPP_URL`.

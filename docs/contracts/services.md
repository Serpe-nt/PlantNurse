# Services

Code: `plantnurse.domain.services` (DTOs and protocols). Provider: the `services` package (T10: Users, Household, Inventory, Photos, MessageMap; T14: Care, Health, Notes, Tasks). Every other package uses these protocols through `container.get(...)`.

Owned tables: every table under "services" in `domain.md` §7. Events: `events.md`. T14 builds the sub-package `services.care_tasks`, which `services.register` discovers (`app.md` §2 rule 4).

## 1. Rules for every protocol here

1. **Actor rule.** Every mutating method takes an `Actor` first and enforces the role matrix (last section) itself, raising `PermissionDenied(operation, actor_kind)`. Read methods take no actor (callers already resolved membership). A stranger (`ActorKind.none`) may do nothing. The system actor may never log care or a reading.
2. **One event per mutation.** Every committed mutating call writes exactly one outbox event, in the same transaction, named in its rule below; its payload lists every record the call touched. A rolled-back call writes none. Exempt (no event): `MessageMap.record`, `Photos.set_view_type`, regenerating a derived photo copy on read, `Users.touch_profile` when nothing changed, and idempotent replays (a call recognised by its `operation_id` or `idempotency_key` returns the original result and writes nothing).
3. **Text limits** are those of `domain.md` §6 (nickname, room name, display name, note, symptom note); a longer value raises `ValidationFailed("<field>", "too_long")`, except `touch_profile`, which truncates the display name.
4. **Time.** `happened_at` defaults to the clock's now; a value more than 5 minutes in the future is refused with `ValidationFailed("happened_at", "future")`. `recorded_at` is always the clock's now. Dates (`due_on`, windows) are household-local.
5. **Revisions.** `Plant.revision` rises by one on: species set, status change, placement change (room or position or canopy), archive, restore. `Plant.care_state_revision` rises by one on: a care entry, a reading, a void or undo, an occurrence resolution (done, cancelled, superseded), and on nothing else (not snooze, not claim, not occurrence creation or re-dating). One call raises each at most once.
6. **Guards limit advice, never records.** Care that really happened is always accepted, whatever the advice.
7. **Idempotency.** `operation_id` (`OperationId`, `domain.md` §1) on Care, Tasks and Photos writes and on `Health.record_growth`: a repeated call with the same `operation_id` returns the first call's result unchanged and writes nothing. `Tasks.complete` and `Tasks.complete_bulk` keep their first result in the `operations` table (`domain.md` §7); the other writes find it through the unique `operation_id` column of the record they wrote, except `Care.log_care` and `Care.record_reading`, whose result carries more than the record (released claims, revision): they keep it in `operations` under the key `Care.<method>:<operation_id>` (QA round 8). A replay of a reading written before 1.1.0 has no `operations` row: it returns the stored reading with `released_claim_ids` empty, because the version that wrote it kept no list (QA round 9).
8. **Read scopes.** `plantnurse.services` exports two database helpers besides `register`: `read_scope(db)`, an async context manager under which the reads of the current task share one read session (one snapshot; a write by that task ends it before its next read), and `read_session(db)`, which yields that shared session inside a scope or a session of its own outside one. The engine uses them to group one plant snapshot's reads. They hold no domain state and are not part of any protocol, so fakes have nothing to mirror; nothing else imports `services` internals.

## 2. Shared DTOs

```python
class Evidence(BaseModel):            # one line of "why", shown beside advice
    kind: EvidenceKind
    summary: str                      # display-ready English built by the engine (engine.md), e.g. "Soil reported wet today at 07:55 by Anna"
    happened_at: datetime | None
    member_id: MemberId | None
    is_estimate: bool                 # True for estimates ("probably dry by Thursday"), False for facts
    record_ref: str | None            # "reading:12", "care:5", ...

class Fine(BaseModel):
    outcome: Literal["fine"] = "fine"
class AlreadyResolved(BaseModel):
    outcome: Literal["already_resolved"] = "already_resolved"
    by: MemberId | None               # None when the system resolved it
    at: datetime
    via: ResolvedVia
    state: TaskState                  # done, cancelled or superseded
class AdviceChanged(BaseModel):
    outcome: Literal["advice_changed"] = "advice_changed"
    current_action: DecisionAction
    evidence: tuple[Evidence, ...]
CompletionCheck = Fine | AlreadyResolved | AdviceChanged
```

`CompletionCheck` is produced by the engine's `CareGuard.can_complete` (`engine.md`) and returned by `Tasks.complete`.

## Protocol: Users

```python
class Member(BaseModel):
    id: MemberId
    telegram_user_id: int
    display_name: str
    role: Role
    care_messages_on: bool
    urgent_alerts_on: bool
    joined_at: datetime
    removed_at: datetime | None
    language: Language = Language.en   # i18n.md §1

class Invite(BaseModel):
    id: InviteId
    created_by: MemberId
    created_at: datetime
    expires_at: datetime

class NewInvite(BaseModel):
    invite_id: InviteId
    code: str            # 32 characters, base64url of 24 random bytes; shown once, stored only as its SHA-256
    expires_at: datetime

class Users(Protocol):
    async def resolve(self, telegram_user_id: int) -> Actor: ...
    async def member(self, member_id: MemberId) -> Member: ...
    async def member_by_telegram_id(self, telegram_user_id: int) -> Member | None: ...
    async def members(self, *, include_removed: bool = False) -> tuple[Member, ...]: ...
    async def admin(self) -> Member: ...
    async def ensure_admin(self, telegram_user_id: int) -> Member: ...
    async def touch_profile(self, telegram_user_id: int, display_name: str) -> None: ...
    async def set_language(self, actor: Actor, language: Language) -> Member: ...
    async def create_invite(self, actor: Actor) -> NewInvite: ...
    async def pending_invites(self, actor: Actor) -> tuple[Invite, ...]: ...
    async def revoke_invite(self, actor: Actor, invite_id: InviteId) -> None: ...
    async def redeem_invite(self, code: str, telegram_user_id: int, display_name: str) -> Member: ...
    async def remove_member(self, actor: Actor, member_id: MemberId, *, purge_conversations: bool) -> None: ...
    async def request_conversation_purge(self, actor: Actor, member_id: MemberId) -> None: ...
    async def set_switches(self, actor: Actor, member_id: MemberId, *, care_messages: bool | None = None, urgent_alerts: bool | None = None) -> Member: ...
    async def recipients(self, switch: NudgeSwitch) -> tuple[Member, ...]: ...
    async def is_eligible(self, member_id: MemberId, switch: NudgeSwitch) -> bool: ...
```

1. `resolve` returns `member_actor(id, role)` for an active member and `STRANGER` for anyone else, including a removed member. It writes nothing.
2. `member` returns removed members too (their name stays on history). `NotFound` for an unknown ID.
3. `ensure_admin` is called once at startup with `ADMIN_USER_ID`: it creates that user as admin if absent (display name "Admin" until `touch_profile`), makes them admin if they were a helper, and makes any other admin a helper. Event `member_joined` when created, `member_updated` when a role changed, none otherwise; each other admin it demotes gets its own `member_updated` in the same transaction, the one exception to one event per call (QA round 6, 2026-12-16).
4. `touch_profile` updates the display name (truncated to 64) of an active member when it differs. Event `member_updated`. The bot calls it with the sender's Telegram name on each private update from a resolved member, so the admin's "Admin" is replaced on their first message (QA round 5, 2026-12-16).
5. Invites: `create_invite` (admin) makes a single-use code valid 48 hours (`DEFAULTS.invite_ttl`). `redeem_invite` checks the SHA-256 of the code and creates a helper, event `member_joined`. Refusals (`Refused.code`): `unknown`, `used`, `expired`, `revoked`, `already_member` (the user is an active member; the invite stays unused). A removed member may rejoin with a new invite: the same `users` row is reactivated with role helper. `revoke_invite` (admin) on a pending invite: event `invite_revoked`; on a used, expired or revoked one: `Refused("not_pending")`. `create_invite`: event `invite_created`.
6. `remove_member` (admin; `Refused("self")` for the admin's own ID): in one transaction sets `removed_at`, runs the services-internal removal hooks (Tasks releases every claim the member holds, setting `claim_state` released, and returns the occurrence IDs it released), and writes one `member_removed` event carrying the member's Telegram user ID, the purge choice and the released occurrence IDs. The bot, the AI package and the engine clean up from that event.
7. `request_conversation_purge` (admin) writes only `purge_requested`. The AI package deletes the transcripts.
8. `set_language` sets the acting member's own language (admin or helper; `PermissionDenied` for anyone else, role matrix). Event `member_updated` when it changed, none otherwise (languages, 2026-12-16; `i18n.md`).
8. `set_switches`: a member changes only their own switches (`PermissionDenied` otherwise, also for the admin on someone else). Event `switches_changed`.
9. `recipients(switch)`: active members whose switch is on, ordered by member ID; `always_on` returns only the admin. `is_eligible` answers the same for one member.

## Protocol: Household

```python
class Location(BaseModel):
    id: LocationId
    city: str
    region: str | None
    country: str | None
    latitude: float
    longitude: float
    elevation_m: float
    time_zone: str

class HouseholdSettings(BaseModel):
    care_round_time: time
    evening_reminder_time: time
    quiet_hours_start: time
    quiet_hours_end: time
    routine_cutoff_time: time
    evaluation_time: time
    preferred_care_days: tuple[int, ...]      # ISO weekdays 1-7, ascending, may be empty
    quiet_week_note_on: bool
    plantnet_on: bool
    art_on: bool
    spend_soft_threshold_usd: Decimal | None  # None: no notice
    revision: int

class SettingsUpdate(BaseModel):              # only fields present in model_fields_set are applied
    care_round_time: time | None = None
    evening_reminder_time: time | None = None
    quiet_hours_start: time | None = None
    quiet_hours_end: time | None = None
    routine_cutoff_time: time | None = None
    evaluation_time: time | None = None
    preferred_care_days: tuple[int, ...] | None = None
    quiet_week_note_on: bool | None = None
    plantnet_on: bool | None = None
    art_on: bool | None = None
    spend_soft_threshold_usd: Decimal | None = None   # set explicitly to None to clear

class SetupStatus(BaseModel):
    has_location: bool
    has_room: bool
    has_plant: bool
    member_count: int
    pending_invites: int

class Household(Protocol):
    async def settings(self) -> HouseholdSettings: ...
    async def update_settings(self, actor: Actor, update: SettingsUpdate) -> HouseholdSettings: ...
    async def location(self) -> Location | None: ...
    async def set_location(self, actor: Actor, candidate: GeocodeCandidate) -> Location: ...
    async def clear_location(self, actor: Actor) -> None: ...
    async def time_zone(self) -> str: ...
    async def setup_status(self) -> SetupStatus: ...
```

`GeocodeCandidate` is defined in `light-weather.md`.

1. The single household row is created on first use with `HOUSEHOLD_DEFAULTS` (`config.md` §2).
2. `update_settings` (admin) validates the result as a whole; quiet hours may span midnight. `Refused` codes: `care_round_in_quiet_hours`, `care_round_after_cutoff`, `reminder_in_quiet_hours`, `reminder_after_cutoff`, `cutoff_in_quiet_hours`, `evaluation_not_before_care_round` (the evaluation time must be earlier in the day than the care-round time; it may lie inside quiet hours), `bad_weekday`, `negative_threshold`. A field given as None is `ValidationFailed(field, "required")`, a time with seconds or a time zone `ValidationFailed(field, "not_a_clock_time")`, a non-number threshold `ValidationFailed(field, "not_a_number")` (QA round 3 fixes, 2026-12-15). Event `settings_changed` naming the changed fields.
3. `set_location` (admin) stores the city-level candidate with latitude and longitude rounded to 0.01° and replaces any previous location; an empty city is `ValidationFailed("city", "empty")`, a latitude or longitude outside ±90° or ±180° `ValidationFailed(<field>, "out_of_range")`, an unknown zone `ValidationFailed("time_zone", "unknown")` (QA round 3 fixes, 2026-12-15); `clear_location` removes it. Event `location_changed` (location ID or null).
4. `time_zone()`: the location's zone, else `DEFAULT_TIME_ZONE` from `config.md`.

## Protocol: Inventory

```python
class ObstructionProfile(BaseModel):
    elevations_deg: tuple[float, ...]          # exactly 24 sectors, domain.md §5

class Overhang(BaseModel):
    depth_m: float
    height_m: float                             # height of its edge above the floor

class WindowSpec(BaseModel):
    wall: Wall
    offset_m: float
    width_m: float
    height_m: float
    sill_m: float
    reveal_depth_m: float = 0.2
    glazing: GlazingPreset = GlazingPreset.double
    glazed_fraction: float = 0.75
    opens_for_airing: bool = False
    obstruction: ObstructionProfile = ObstructionProfile(elevations_deg=(0.0,) * 24)   # open sky
    overhang: Overhang | None = None

class WindowInput(WindowSpec):
    id: WindowId | None = None                  # None: a new window

class Window(WindowSpec):
    id: WindowId
    room_id: RoomId

class OutdoorSetup(BaseModel):
    slab_above: bool
    slab_height_m: float = 2.5
    slab_depth_m: float = 1.5
    railing: Railing
    railing_height_m: float = 1.0
    railing_distance_m: float = 1.5

class RoomGeometry(BaseModel):
    name: str
    kind: RoomKind
    width_m: float
    depth_m: float
    height_m: float
    rotation_deg: float
    wall_reflectance: WallReflectance = WallReflectance.light
    outdoor: OutdoorSetup | None = None         # required for outdoor rooms, None for indoor
    windows: tuple[WindowInput, ...] = ()       # indoor only; windows absent from the tuple are removed

class Room(BaseModel):
    id: RoomId
    name: str
    kind: RoomKind
    width_m: float
    depth_m: float
    height_m: float
    rotation_deg: float
    wall_reflectance: WallReflectance
    outdoor: OutdoorSetup | None
    windows: tuple[Window, ...]
    revision: int

class Placement(BaseModel):
    id: PlacementId
    plant_id: PlantId
    room_id: RoomId
    x_m: float | None
    y_m: float | None
    canopy_height_m: float
    height_preset: HeightPreset
    height_source: HeightSource
    canopy_width_m: float | None
    window_id: WindowId | None
    spot_distance: SpotDistance | None
    spot_side: SpotSide | None
    effective_from: datetime
    recorded_at: datetime

class PlacementInput(BaseModel):
    room_id: RoomId
    x_m: float | None
    y_m: float | None
    height_preset: HeightPreset | None = None   # None keeps the current canopy height, preset and height_source
    canopy_height_m: float | None = None        # required when height_preset is exact
    canopy_width_m: float | None = None
    effective_from: datetime | None = None      # default now; never earlier than the current placement

class Plant(BaseModel):
    id: PlantId
    nickname: str
    species_key: SpeciesKey | None
    species_name: str | None
    species_confidence: float | None
    species_confirmed: bool
    medium: GrowingMedium
    pot_size: PotSize
    pot_diameter_cm: float | None
    pot_height_cm: float | None                 # null: as deep as it is wide
    pot_material: PotMaterial
    drainage: Drainage
    saucer: bool | None
    plant_height_cm: float | None               # the plant's own height, pot excluded
    near_radiator: bool
    outdoor: bool
    rain_exposed: bool
    status: PlantStatus
    new_to_home_on: date | None
    added_by: MemberId
    added_at: datetime
    archived_at: datetime | None
    revision: int
    care_state_revision: int
    placement: Placement | None                 # the current one

class NewPlant(BaseModel):
    room_id: RoomId
    nickname: str | None = None                 # default: species common name, else "Plant <n>"
    species_key: SpeciesKey | None = None
    species_name: str | None = None
    species_confidence: float | None = None
    medium: GrowingMedium = GrowingMedium.unknown
    pot_size: PotSize = PotSize.unknown
    pot_diameter_cm: float | None = None
    pot_height_cm: float | None = None
    pot_material: PotMaterial = PotMaterial.unknown
    drainage: Drainage = Drainage.unknown
    rain_exposed: bool = False
    near_radiator: bool = False
    new_to_home_on: date | None = None

class PlantFactsUpdate(BaseModel):              # only fields in model_fields_set are applied; None clears a nullable field
    nickname: str | None = None
    medium: GrowingMedium | None = None
    pot_size: PotSize | None = None
    pot_diameter_cm: float | None = None
    pot_height_cm: float | None = None
    pot_material: PotMaterial | None = None
    drainage: Drainage | None = None
    saucer: bool | None = None
    plant_height_cm: float | None = None
    near_radiator: bool | None = None
    rain_exposed: bool | None = None
    new_to_home_on: date | None = None

class PlantDefaults(BaseModel):                 # "Same as the last plant"
    room_id: RoomId
    medium: GrowingMedium
    pot_size: PotSize
    pot_diameter_cm: float | None
    pot_height_cm: float | None
    pot_material: PotMaterial
    drainage: Drainage

class WindowDistance(BaseModel):
    window_id: WindowId
    room_id: RoomId
    distance_m: float                           # canopy centre to the nearest point of the opening, horizontal
    opens_for_airing: bool

class Inventory(Protocol):
    async def rooms(self) -> tuple[Room, ...]: ...
    async def room(self, room_id: RoomId) -> Room: ...
    async def create_room(self, actor: Actor, geometry: RoomGeometry) -> Room: ...
    async def quick_room(self, actor: Actor, name: str, facing: Compass8, *, size: RoomSizePreset = RoomSizePreset.medium, window: WindowSizePreset, obstruction: ObstructionPreset) -> Room: ...
    async def quick_outdoor(self, actor: Actor, name: str, facing: Compass8, slab_above: bool, railing: Railing) -> Room: ...
    async def save_room(self, actor: Actor, room_id: RoomId, expected_revision: int, geometry: RoomGeometry) -> Room: ...
    async def plants(self, *, room_id: RoomId | None = None, include_archived: bool = False) -> tuple[Plant, ...]: ...
    async def plant(self, plant_id: PlantId) -> Plant: ...
    async def plants_in_room(self, room_id: RoomId) -> tuple[Plant, ...]: ...
    async def create_plant(self, actor: Actor, new: NewPlant) -> Plant: ...
    async def last_plant_defaults(self, member_id: MemberId) -> PlantDefaults | None: ...
    async def update_facts(self, actor: Actor, plant_id: PlantId, update: PlantFactsUpdate, *, occurrence_id: OccurrenceId | None = None) -> Plant: ...
    async def set_species(self, actor: Actor, plant_id: PlantId, species_key: SpeciesKey | None, species_name: str | None, confidence: float | None, *, confirmed: bool = False) -> Plant: ...
    async def set_spot(self, actor: Actor, plant_id: PlantId, window_id: WindowId | None, distance: SpotDistance, side: SpotSide, *, occurrence_id: OccurrenceId | None = None) -> Placement: ...
    async def set_height(self, actor: Actor, plant_id: PlantId, preset: HeightPreset, exact_m: float | None = None, *, canopy_width_m: float | None = None, occurrence_id: OccurrenceId | None = None) -> Placement: ...
    async def place(self, actor: Actor, plant_id: PlantId, placement: PlacementInput) -> Placement: ...
    async def placement_at(self, plant_id: PlantId, at: datetime) -> Placement | None: ...
    async def placements(self, plant_id: PlantId, *, since: datetime | None = None) -> tuple[Placement, ...]: ...
    async def room_placements(self, room_id: RoomId, *, since: datetime | None = None) -> tuple[Placement, ...]: ...
    async def neighbours(self, plant_id: PlantId, radius_m: float) -> tuple[PlantId, ...]: ...
    async def nearest_windows(self, plant_id: PlantId) -> tuple[WindowDistance, ...]: ...
    async def archive(self, actor: Actor, plant_id: PlantId) -> Plant: ...
    async def restore(self, actor: Actor, plant_id: PlantId) -> Plant: ...
    async def purge(self, actor: Actor, plant_id: PlantId) -> None: ...
    async def fact_states(self, plant_id: PlantId) -> Mapping[LazyFact, FactState]: ...
    async def next_missing_fact(self, plant_id: PlantId) -> LazyFact | None: ...
    async def set_fact_state(self, actor: Actor, plant_id: PlantId, fact: LazyFact, state: FactState, *, occurrence_id: OccurrenceId | None = None) -> None: ...
    async def missing_fact_count(self) -> int: ...
    async def can_edit_facts(self, actor: Actor, plant_id: PlantId) -> bool: ...
```

1. **Rooms.** Sizes, rotation, window fit and positions are validated by `validate_room_geometry` and `validate_position` (`plantnurse.domain.light_weather`, `light-weather.md` §2.11), called on every create, save, `place`, `set_spot` and `set_height`; their `ValidationFailed(field, reason)` passes through unchanged, with the field (e.g. `windows[1].offset_m`) and the snake_case reason code `light-weather.md` §2.11 lists. Inventory then checks the fields that rule leaves to it, in this order, raising `ValidationFailed(field, reason)` with these codes: an outdoor room without `outdoor` (`outdoor`, `required`); an indoor room with `outdoor` set (`outdoor`, `not_allowed`); `0 < glazed_fraction ≤ 1` (`windows[i].glazed_fraction`, `out_of_range`); an obstruction profile of exactly 24 elevations (`windows[i].obstruction`, `wrong_length`), each 0–90 (`windows[i].obstruction`, `out_of_range`); an overhang with `depth_m > 0` (`windows[i].overhang.depth_m`, `out_of_range`) and `0 < height_m ≤` room height (`windows[i].overhang.height_m`, `out_of_range`); outdoor fields `slab_height_m`, `slab_depth_m`, `railing_height_m`, `railing_distance_m` each > 0 (`outdoor.<field>`, `out_of_range`); a window ID that is not a window of this room (`windows[i].id`, `unknown_window`). `create_room`, `quick_room` and `quick_outdoor`: event `room_created`. `save_room` with a stale `expected_revision` raises `Conflict("room_revision", current=<Room>)`; otherwise it replaces the geometry and windows, raises `revision` by one and writes `room_changed` (room ID, new revision, removed window IDs). Placements that named a removed window keep their position; their `window_id` becomes null. Presets: `domain.md` §5. An outdoor room's rotation is the direction it faces (the facade lies along y = 0, +y points away from the building).
2. **Plants.** `create_plant` (admin or helper) creates the plant and its first placement in the given room (`height_source` default; in an indoor room position unknown and canopy height 0.8 m; in an outdoor room `x_m` = the room's `width_m` / 2, `y_m` = 0.8 and canopy height 0.5 m, the outdoor defaults of `domain.md` §5; `outdoor` from the room kind), sets `added_by` and `added_at`, marks every `LazyFact` not given as `asked`-able (no row yet), and writes `plant_created`. A plant is usable for care from the moment it exists. `plants()` excludes archived plants unless asked; order by room name, then nickname, then ID. `plants_in_room(room_id)` equals `plants(room_id=room_id)`.
3. **Who may edit facts.** The admin always. A helper only (a) for a plant they added, within 24 hours of `added_at` (`DEFAULTS.adder_edit_window`), or (b) when `occurrence_id` names an open `intake_question` occurrence of that plant asking for that fact. `can_edit_facts` answers (a) for UI use. Applies to `update_facts`, `set_species`, `set_spot`, `set_height` and `set_fact_state`. `place` is admin only. The system actor may `set_species`.
4. `update_facts`: event `plant_facts_changed` naming the fields. `set_species`: event `species_set` (old and new key); raises `revision`. An answered fact sets its `plant_facts` row to `answered`. `create_plant` and `update_facts` check sizes (owner decision 2026-12-12): `pot_diameter_cm` and `pot_height_cm` greater than 0 and at most 200, `plant_height_cm` greater than 0 and at most 1,000, each finite, else `ValidationFailed(<field>, "out_of_range")`. A create or update that sets `pot_diameter_cm` (not None) and not `pot_size` also sets `pot_size` to the size whose nominal diameter is nearest (ties to the larger; `domain.md` §5). An explicit `pot_size` given without `pot_diameter_cm`, on a plant whose stored diameter's nearest size differs from it, clears `pot_diameter_cm` and `pot_height_cm` (the size word wins) (owner decision 2026-12-13, QA round).
5. **Spot and height** append a placement (same room) and raise `revision`; event `placement_changed` (plant, placement ID, room, previous room, outdoor flag, effective_from). `set_spot` computes `x_m, y_m` from the window and the `SpotDistance`/`SpotSide` presets (`domain.md` §5; the side by `right_when_facing(wall)`, the distance along the inward normal, `light-weather.md` §2.3); with `window_id` None it keeps the previous position and records only the distance. A side the member skipped is given as `centre`, the middle of the window, as the position estimate (QA round 2026-12-13). `set_height` with `exact` requires `0 < exact_m` (`ValidationFailed("exact_m", "out_of_range")`) and passes `validate_position`. `set_height` with `canopy_width_m` also sets the canopy width (`0 < canopy_width_m`, else `ValidationFailed("canopy_width_m", "out_of_range")`); None keeps the current width. `place` sets everything at once; moving to another room is `place` with that room. `place` with `height_preset` None keeps the current canopy height, preset and `height_source` (so an estimate stays `default`), and validates the kept height like a given one; a given preset records source `preset` or `entered` as before. `outdoor` always follows the room kind of the current placement. **Canopy height from the plant's height** (owner decision 2026-12-13): when the plant has `plant_height_cm` and the placement's preset is `floor`, `table`, `sill` or `shelf`, the stored `canopy_height_m` is that preset's stand surface height (`domain.md` §5) + the pot height + half the plant height, where the pot height is `pot_height_cm`, else `pot_diameter_cm`, else the `PotSize` nominal diameter, else 15 cm; in metres, rounded to 0.01 m, capped at the room height (so `validate_position` passes). Without `plant_height_cm`, with preset `exact`, or while the height is the unentered default (`HeightSource.default`), the canopy height is as before. Every placement write (`set_spot`, `set_height`, `place`) applies this; `place` with `height_preset` None keeps the preset and source and, when this rule applies, recomputes the height. `update_facts` that changes `plant_height_cm`, `pot_height_cm`, `pot_diameter_cm` or `pot_size` appends a placement with the recomputed height (same room, position, width, preset and source) when it differs from the current one, in the same transaction, with its `placement_changed` event. A plant whose height was entered before this rule gets the new canopy height at its next such write. Clearing `plant_height_cm` (None) likewise appends a placement whose canopy height is what the preset gives without a plant height, when that differs (owner decision 2026-12-13, QA round).
6. `placement_at` returns the placement effective at that instant (the latest with `effective_from ≤ at`). `placements(plant_id)` returns that plant's placements, oldest first by `effective_from`; with `since`, only those still current at `since` or starting after it (the same rule as `room_placements`). `room_placements` returns every placement in that room of any plant, ended ones included, newest first by `effective_from`; with `since`, only those still current at `since` or starting after it. `neighbours` returns other active plants in the same room whose current positions lie within `radius_m` (plants with unknown positions are not neighbours). `nearest_windows` returns the room's windows ordered by distance, empty for outdoor rooms or unknown positions.
7. **Archive, restore, purge** (admin). Archive sets `archived_at` and, in the same transaction, cancels every open and snoozed occurrence of the plant as the system (`resolved_via` system, `cancelled_by` None, `cancel_reason` "archived"), listing them in `plant_archived` (`cancelled_occurrence_ids`); the engine creates no occurrence for an archived plant. Restore clears `archived_at` and reopens nothing (`plant_restored`); the engine creates the plant's occurrences again. Purge deletes the plant and, through cascades and services-internal hooks, every row that names it, deletes blobs no other attachment uses, and writes `plant_purged` (plant ID and every copy hash of the deleted blobs). Purge of an unknown plant: `NotFound`.
8. **Lazy facts.** `next_missing_fact` returns, in the order spot, height, pot, medium, last_watering, new_to_home, the first fact with no `plant_facts` row or state `skipped` or `asked` (asked but not answered; final QA round 2026-12-13), and None when all are `answered` or `unknown`. `set_fact_state`: event `fact_state_changed`. It never moves a fact from `answered` to `skipped` or `unknown`: such a call changes no state and writes no `fact_state_changed`, unless it resolves an intake question (the named `occurrence_id`, or without one the plant's open question for that fact, rule 9): that question is still resolved as usual and the event lists it, with state `answered`. The same guard holds for every write of a fact state, including `Tasks.complete` with `not_now` on an intake question (owner decision 2026-12-13, final QA round) (owner decision 2026-12-13, QA round). `missing_fact_count`: active plants with at least one missing fact.
9. **Answering an intake question.** An `intake_question` occurrence's payload is `{"fact": <LazyFact value>}` (`care-rules.md` §10). Each fact is answered by its owning method: `spot` by `set_spot`; `height` by `set_height`; `pot` by `update_facts` with any of `pot_size`, `pot_diameter_cm`, `pot_height_cm`, `pot_material`, `drainage`, `saucer`; `plant_height_cm` answers no fact on its own (the height fact is answered by `set_height`); `medium` by `update_facts` with `medium`; `new_to_home` by `update_facts` with `new_to_home_on`; `last_watering` by `Care.log_intake_watering`; any fact by `set_fact_state` with state `unknown` ("I don't know", which stores nothing else). A call that answers a fact sets that fact's `plant_facts` row to `answered` (`set_fact_state`: the given state). Without `occurrence_id` it resolves the plant's open `intake_question` for that fact, if there is one, the same way. With `occurrence_id` it also resolves that occurrence in the same transaction (state `done`, response `answered`, `resolved_via` task, `resolved_by` the actor's member, `resolved_record` `fact:<name>`) and lists it in its event's `resolved_occurrence_ids` (`events.md` §1 rule 6). The occurrence must be an open `intake_question` of that plant whose fact the call answers: one no longer open raises `Conflict("occurrence_not_open", current=<Occurrence>)`, any other `ValidationFailed("occurrence_id", "not_for_fact")`. `Tasks.complete` accepts only `not_now` for an intake question.

## Protocol: Photos

```python
class Attachment(BaseModel):
    id: AttachmentId
    plant_id: PlantId | None        # None: an intake upload not yet linked to a plant
    blob_hash: str
    attached_at: datetime
    source: PhotoSource
    album_id: str | None
    view_type: ViewType
    uploader_id: MemberId

class StoredImage(BaseModel):
    attachment_id: AttachmentId
    size: PhotoSize
    data: bytes
    media_type: str                 # "image/jpeg" or "image/png"
    sha256: str
    width: int
    height: int

class StoreReport(BaseModel):
    referenced: int
    missing: tuple[str, ...]        # hashes whose original file is absent
    mismatched: tuple[str, ...]     # hashes whose file content does not match

class Photos(Protocol):
    async def add(self, actor: Actor, plant_id: PlantId | None, data: bytes, *, source: PhotoSource, operation_id: OperationId, album_id: str | None = None, view_type: ViewType = ViewType.unknown) -> Attachment: ...
    async def link(self, actor: Actor, attachment_ids: tuple[AttachmentId, ...], plant_id: PlantId) -> tuple[Attachment, ...]: ...
    async def set_view_type(self, actor: Actor, attachment_id: AttachmentId, view_type: ViewType) -> Attachment: ...
    async def attachment(self, attachment_id: AttachmentId) -> Attachment: ...
    async def attachments(self, plant_id: PlantId, *, limit: int = 50, before: datetime | None = None) -> tuple[Attachment, ...]: ...
    async def stored(self, attachment_id: AttachmentId, size: PhotoSize) -> StoredImage: ...
    async def delete(self, actor: Actor, attachment_id: AttachmentId) -> None: ...
    async def can_delete(self, actor: Actor, attachment_id: AttachmentId) -> bool: ...
    async def verify_store(self) -> StoreReport: ...
```

1. `add` (admin or helper): applies EXIF orientation, strips all metadata (GPS included), re-encodes deterministically (same input bytes give the same stored bytes), hashes, stores the original once per hash and writes the files before committing the row. Each call creates one attachment; a repeated `operation_id` returns the existing attachment. `ValidationFailed("data", "not_an_image")` for undecodable bytes, and for a picture over 64* megapixels, which is refused before it is decoded (QA round 9). With `plant_id` None the attachment is an intake upload: it belongs to no plant until `link`. Intake never creates a plant before the member confirms it. Event `photo_added` (plant ID null for an intake upload).
2. `link` (the uploader of every listed attachment, or the admin) sets `plant_id` on each listed attachment that has none, in one transaction, and returns all listed attachments. An attachment already linked to that plant is returned unchanged; one linked to another plant raises `Conflict("linked", current=<Attachment>)`. Event `photo_linked` (the attachment IDs it linked, the plant ID); a call that links nothing writes no event.
3. `set_view_type` (system actor only) stores the view type the AI package learned for an attachment. No event.
4. **Unlinked uploads.** The job `services.photo_cleanup` (`Daily(time(4, 30))`, registered by the services package) removes every unlinked attachment older than `DEFAULTS.unlinked_photo_ttl` (48 hours) exactly as `delete` removes one, with one `photo_deleted` event per removed attachment (plant ID null).
5. **Files.** The original lives at `DATA_DIR/photos/<first two hex>/<hash>.<ext>`; derived copies (`px2576`, `px1568`, `thumbnail`) at `DATA_DIR/photos/derived/<first two hex>/<hash>.<ext>`, each named by its own hash (`domain.md` §7 `photo_blobs`). Backups skip `photos/derived/` (`app.md` §9 rule 2). `stored` returns the exact stored bytes of the requested copy: `original`, `px2576` and `px1568` (long edge at most that many pixels, never upscaled) and `thumbnail` (long edge 320, starting value). A missing derived copy is regenerated and stored first; a missing original raises `NotFound("photo_file", hash)`.
6. `delete`: the uploader within 24 hours of `attached_at` (`DEFAULTS.photo_delete_window`) or the admin. Removes the attachment; when no attachment still uses the blob, removes the blob row and all its files. Event `photo_deleted` (attachment ID, plant ID, every copy hash of the blob, whether the blob was deleted).
7. `attachments`: the plant's linked attachments, newest first. `attachment` and `stored` also serve unlinked ones. `verify_store` checks every blob's original file against its hash.

## Protocol: MessageMap

```python
class MessageMap(Protocol):
    async def record(self, chat_id: int, message_id: int, plant_id: PlantId) -> None: ...
    async def lookup(self, chat_id: int, message_id: int) -> PlantId | None: ...
```

Maps a sent message to the one plant it is about. Recording the same pair again overwrites the plant. No actor, no event. Only messages about one plant for their whole life are mapped (diagnosis cards, chat answers, single-plant alerts); the navigation screen and care messages never are.

## Protocol: Care

```python
class CareInput(BaseModel):
    kind: CareKind
    happened_at: datetime | None = None
    member_id: MemberId | None = None          # who acted; default the actor's member
    amount_ml: int | None = None
    strength: FeedStrength | None = None       # feed only
    check_result: CheckResult | None = None    # pest_check only
    approximate: bool = False

class CareEntry(BaseModel):
    id: CareEntryId
    plant_id: PlantId
    kind: CareKind
    happened_at: datetime
    recorded_at: datetime
    approximate: bool
    origin: CareOrigin
    member_id: MemberId
    recorded_by: MemberId
    occurrence_id: OccurrenceId | None
    batch_id: BatchId | None
    amount_ml: int | None
    strength: FeedStrength | None
    check_result: CheckResult | None
    voided_at: datetime | None
    voided_by: MemberId | None
    void_reason: VoidReason | None

class CareLogged(BaseModel):
    entry: CareEntry
    resolved_occurrence_ids: tuple[OccurrenceId, ...]
    care_state_revision: int

class ReadingInput(BaseModel):
    check_kind: CheckKind
    level: ReadingLevel | None = None          # exactly one of level and meter_value
    meter_value: float | None = None           # 1-10 meter; soil check kinds only
    happened_at: datetime | None = None
    member_id: MemberId | None = None

class Reading(BaseModel):
    id: ReadingId
    plant_id: PlantId
    check_kind: CheckKind
    level: ReadingLevel
    meaning: ReadingMeaning
    meter_value: float | None
    happened_at: datetime
    recorded_at: datetime
    member_id: MemberId
    recorded_by: MemberId
    occurrence_id: OccurrenceId | None
    voided_at: datetime | None
    voided_by: MemberId | None
    void_reason: VoidReason | None
    @property
    def ready(self) -> bool: ...               # meaning == ready

class ReadingRecorded(BaseModel):
    reading: Reading
    opened_watering_id: OccurrenceId | None    # the must-do watering a ready reading opened
    resolved_occurrence_ids: tuple[OccurrenceId, ...]
    released_claim_ids: tuple[OccurrenceId, ...]
    care_state_revision: int

class UndoTarget(BaseModel):
    kind: Literal["care", "reading", "growth", "batch"]
    id: int | None = None                      # care, reading, growth
    batch_id: BatchId | None = None            # batch

class UndoResult(BaseModel):
    undone: bool                               # False: it was already voided (a second undo does nothing)
    plant_ids: tuple[PlantId, ...]             # every plant the target's records belong to, ascending (a batch can span plants); filled also when undone is False
    reopened_occurrence_ids: tuple[OccurrenceId, ...]
    cancelled_occurrence_ids: tuple[OccurrenceId, ...]
    care_state_revision: int

class CareCycle(BaseModel):
    started_by: CareEntry | None               # the cycle-starting watering, None: no cycle yet
    current_reading: Reading | None
    readings: tuple[Reading, ...]              # non-voided readings in the cycle, by happened_at

class CycleHistory(BaseModel):                 # for the estimator's learned factor
    watering: CareEntry
    next_watering: CareEntry | None
    readings: tuple[Reading, ...]

class EnvironmentEvent(BaseModel):
    id: EnvironmentEventId
    plant_id: PlantId
    kind: EnvironmentKind
    amount_mm: float | None
    period_start: datetime
    period_end: datetime
    happened_at: datetime
    recorded_at: datetime

class Care(Protocol):
    async def log_care(self, actor: Actor, plant_id: PlantId, care: CareInput, *, occurrence_id: OccurrenceId | None = None, operation_id: OperationId | None = None) -> CareLogged: ...
    async def log_intake_watering(self, actor: Actor, plant_id: PlantId, band: LastWateringBand, *, occurrence_id: OccurrenceId | None = None) -> CareEntry | None: ...
    async def record_reading(self, actor: Actor, plant_id: PlantId, reading: ReadingInput, *, occurrence_id: OccurrenceId | None = None, operation_id: OperationId | None = None) -> ReadingRecorded: ...
    async def undo(self, actor: Actor, target: UndoTarget) -> UndoResult: ...
    async def void(self, actor: Actor, target: UndoTarget) -> UndoResult: ...
    async def can_undo(self, actor: Actor, target: UndoTarget) -> bool: ...
    async def entries(self, plant_id: PlantId, *, since: datetime | None = None, until: datetime | None = None, limit: int | None = None, include_voided: bool = False) -> tuple[CareEntry, ...]: ...
    async def readings(self, plant_id: PlantId, *, since: datetime | None = None, until: datetime | None = None, limit: int | None = None, include_voided: bool = False) -> tuple[Reading, ...]: ...
    async def care_cycle(self, plant_id: PlantId) -> CareCycle: ...
    async def cycles(self, plant_id: PlantId, *, limit: int = 6) -> tuple[CycleHistory, ...]: ...
    async def last_watering(self, plant_id: PlantId, *, include_intake: bool = False) -> CareEntry | None: ...
    async def record_environment_event(self, actor: Actor, plant_id: PlantId, kind: EnvironmentKind, *, amount_mm: float | None, period_start: datetime, period_end: datetime, dedupe_key: str) -> EnvironmentEvent | None: ...
    async def environment_events(self, plant_id: PlantId, *, since: datetime | None = None) -> tuple[EnvironmentEvent, ...]: ...
```

The rules behind these methods are `care-rules.md` §1–§3 and §8–§10; in short:

1. `log_care` (admin or helper; system refused): one care entry with origin `app` (or `task` when called by `Tasks.complete`, `bulk` from a bulk batch). It resolves the matching open occurrences of that plant (same kind; a watering also resolves an open `check`; a refill resolves an open `reservoir_check`), with `resolved_via` care. `occurrence_id` is passed only by `Tasks.complete`: it links the entry to that occurrence, which `Tasks.complete` resolves itself (rule 4), so `log_care` leaves it alone; other callers pass none. A watering (`water`, `refill` or `water_change`, non-approximate) starts a new care cycle. Event `care_logged`. A watering-kind entry also releases any claim on the resolved occurrences.
2. `log_intake_watering`: `unknown` stores nothing, resolves nothing, writes no event and returns None ("I don't know" is `Inventory.set_fact_state` with state `unknown`). Other bands store an approximate `water` entry with origin `intake`, `happened_at` at the band's midpoint (today: now; few_days: 3 days ago; about_week: 7 days ago; longer: 14 days ago; starting values), and set the `last_watering` fact to `answered`. It starts no cycle, resolves no care occurrence and is excluded from care-done counts; with `occurrence_id` it resolves that intake question (Inventory rule 9). Event `care_logged`.
3. `record_reading` (admin or helper; system refused; no bulk form): the check kind must suit the medium (`care-rules.md` §1), else `ValidationFailed("check_kind", "not_for_medium")`; a level must belong to the check kind; a meter value maps 1–3 / 4–7 / 8–10 to the dry / middle / wet level (starting values). Stores level and meaning. Resolves an open `check` or `reservoir_check` occurrence of the plant. A `not_ready` or `veto` reading releases an active claim on the plant's watering occurrence. If the reading is `ready` and `CareGuard.water_allowed(plant_id, with_reading=<the new reading>)` is true, opens one must-do watering occurrence for today (kind `water`, or `refill` for clay pebbles; origin `ready_reading`; window today to today; idempotency key `ready:<reading_id>`) in the same transaction, superseding the plant's open decision-origin `water`/`refill` occurrence. Event `reading_recorded`.
4. `undo` within 10 minutes of `recorded_at` (`DEFAULTS.undo_window`) by the member who recorded it or the admin; afterwards `Refused("undo_expired")`. `void` is the admin at any time. Both void the record (kept as history), reopen the occurrence it completed with its original window and every occurrence it resolved by reconciliation (state `open`, overdue if the window has passed), cancel every open occurrence created from it (predecessor or `source_ref` naming it, e.g. the `ready_reading` watering), and write one `voided` event. `UndoResult.plant_ids` and the event's `plant_ids` list every plant whose records were voided. A second undo or void returns `undone=False` with the same `plant_ids` and writes nothing. A batch target voids every entry of the batch.
5. `care_cycle` and `cycles` exclude voided and intake entries. `last_watering` returns the latest cycle-starting watering (`care-rules.md` §2.2); with `include_intake=True` an intake watering also counts when it is the latest (the plant card passes it and labels such an entry "(reported)"); voided entries never count. Engine cycle logic never passes `include_intake`. `entries` and `readings` return newest first (by `happened_at`), with `since ≤ happened_at < until` for the bounds given, at most `limit` records, and voided records only with `include_voided`.
6. `record_environment_event`: system only. Inferred, never a reading, never a cycle start, never returned by reading or cycle queries. `happened_at` is `period_end`. A repeated `dedupe_key` returns None and writes nothing. Event `environment_recorded`.

## Protocol: Health

```python
class HealthLogEntry(BaseModel):
    id: HealthLogId
    plant_id: PlantId
    kind: HealthLogKind
    old_status: PlantStatus | None
    new_status: PlantStatus | None
    source: StatusSource | None
    reason: str | None
    plan_kind: PlanKind | None
    payload: Mapping[str, Any] | None         # StagedPlan, SecondOpinion or WeeklyReview as JSON
    diagnosis_id: DiagnosisId | None
    protocol_id: ProtocolId | None
    actor_kind: ActorKind
    member_id: MemberId | None
    happened_at: datetime
    recorded_at: datetime

class Symptom(BaseModel):
    id: SymptomId
    plant_id: PlantId
    kind: SymptomKind
    note: str | None
    observed_at: datetime
    recorded_at: datetime
    member_id: MemberId
    closed_at: datetime | None
    closed_by: MemberId | None

class GrowthEntry(BaseModel):
    id: GrowthEntryId
    plant_id: PlantId
    note: str | None
    happened_at: datetime
    recorded_at: datetime
    member_id: MemberId
    occurrence_id: OccurrenceId | None
    voided_at: datetime | None

class DiagnosisCause(BaseModel):
    issue: IssueKey
    label: str
    evidence: str

class DiagnosisActionItem(BaseModel):
    action: DiagnosisAction
    wording: str

class FollowUpSpec(BaseModel):
    due_in_days: int
    observation: ObservationKind
    what_to_look_for: str

class PlanStage(BaseModel):
    day_offset: int
    action: DiagnosisAction
    wording: str
    observation: ObservationKind | None = None

class StagedPlan(BaseModel):
    stages: tuple[PlanStage, ...]
    standing_instructions: str

class DiagnosisContent(BaseModel):
    summary: str
    causes: tuple[DiagnosisCause, ...]          # ranked, most likely first
    actions: tuple[DiagnosisActionItem, ...]
    do_not: tuple[str, ...]
    issue_key: IssueKey
    pest_type: PestType | None
    risks_noticed: tuple[StandingRiskKind, ...]
    suggested_status: PlantStatus | None
    follow_up: FollowUpSpec | None
    staged_plan: StagedPlan | None
    nutrient_deficiency: bool = False
    roots_sound: bool | None = None             # None: not known

class Diagnosis(BaseModel):
    id: DiagnosisId
    plant_id: PlantId
    analysis_id: AnalysisId | None
    content: DiagnosisContent
    follow_up_due_on: date | None
    recorded_at: datetime
    superseded_by: DiagnosisId | None
    closed_at: datetime | None

class SecondOpinion(BaseModel):
    diagnosis_holds: bool
    revised_cause: DiagnosisCause | None
    revised_plan: StagedPlan | None
    notes: str

class WeeklyReview(BaseModel):
    trend: ReviewTrend
    working: str
    change: str
    status_suggestion: PlantStatus | None

class PhotoComparisonRecord(BaseModel):
    id: ComparisonId
    plant_id: PlantId
    earlier_attachment_id: AttachmentId
    later_attachment_id: AttachmentId
    outcome: ComparisonOutcome
    evidence: str
    recorded_at: datetime

class Health(Protocol):
    async def set_status(self, actor: Actor, plant_id: PlantId, status: PlantStatus, *, reason: str, source: StatusSource) -> Plant: ...
    async def status_history(self, plant_id: PlantId, *, since: datetime | None = None) -> tuple[HealthLogEntry, ...]: ...
    async def last_improvement(self, plant_id: PlantId) -> datetime | None: ...
    async def record_symptom(self, actor: Actor, plant_id: PlantId, kind: SymptomKind, *, note: str | None = None, observed_at: datetime | None = None) -> Symptom: ...
    async def close_symptom(self, actor: Actor, symptom_id: SymptomId, *, closed_at: datetime | None = None, occurrence_id: OccurrenceId | None = None) -> Symptom: ...
    async def open_symptoms(self, plant_id: PlantId) -> tuple[Symptom, ...]: ...
    async def symptoms(self, plant_id: PlantId, *, since: datetime | None = None, include_closed: bool = False) -> tuple[Symptom, ...]: ...
    async def record_growth(self, actor: Actor, plant_id: PlantId, *, note: str | None = None, happened_at: datetime | None = None, occurrence_id: OccurrenceId | None = None, operation_id: OperationId | None = None) -> GrowthEntry: ...
    async def growth(self, plant_id: PlantId, *, since: datetime | None = None) -> tuple[GrowthEntry, ...]: ...
    async def record_diagnosis(self, actor: Actor, plant_id: PlantId, content: DiagnosisContent, *, analysis_id: AnalysisId | None) -> Diagnosis: ...
    async def open_diagnosis(self, plant_id: PlantId) -> Diagnosis | None: ...
    async def diagnoses(self, plant_id: PlantId) -> tuple[Diagnosis, ...]: ...
    async def close_diagnosis(self, actor: Actor, diagnosis_id: DiagnosisId) -> None: ...
    async def record_plan(self, actor: Actor, plant_id: PlantId, kind: PlanKind, plan: StagedPlan | SecondOpinion, *, diagnosis_id: DiagnosisId | None = None, protocol_id: ProtocolId | None = None) -> HealthLogEntry: ...
    async def latest_plan(self, plant_id: PlantId, kind: PlanKind | None = None) -> HealthLogEntry | None: ...
    async def plans(self, plant_id: PlantId, *, since: datetime | None = None, kinds: tuple[PlanKind, ...] | None = None) -> tuple[HealthLogEntry, ...]: ...
    async def record_review(self, actor: Actor, plant_id: PlantId, review: WeeklyReview) -> HealthLogEntry: ...
    async def latest_review(self, plant_id: PlantId) -> HealthLogEntry | None: ...
    async def record_photo_comparison(self, actor: Actor, plant_id: PlantId, earlier: AttachmentId, later: AttachmentId, outcome: ComparisonOutcome, evidence: str, *, analysis_id: AnalysisId | None = None) -> PhotoComparisonRecord: ...
    async def photo_comparisons(self, plant_id: PlantId) -> tuple[PhotoComparisonRecord, ...]: ...
```

1. `set_status`: the admin may set any status, but an improvement moves one level at a time (critical → stressed → healthy); a two-level jump is `Refused("one_level_at_a_time")`. The system actor may only worsen (`Refused("system_cannot_improve")`), with source `diagnosis`, `rescue` or `review`. A call that does not change the status is `Refused("unchanged")`. Writes a `status_change` health-log entry, raises `revision`; event `status_changed` (old status, new status, source). `status_history` returns the plant's `status_change` entries, newest first. `last_improvement` returns the `happened_at` of the latest status change to a better status, or None.
2. Symptoms and growth: admin or helper. `record_symptom`: event `symptom_recorded`; `close_symptom`: event `symptom_closed`; a `closed_at` before the symptom's `observed_at` is moved up to `observed_at` (QA round 5, 2026-12-16); `record_growth`: event `growth_recorded`; idempotent by `operation_id` (§1 rule 7). Growth entries are voidable through `Care.undo` / `Care.void` with target kind `growth`. `symptoms` returns symptoms observed at or after `since`, newest first, closed ones only with `include_closed`. `growth` returns non-voided growth entries at or after `since`, newest first.
3. `record_diagnosis`: system only. Stores the diagnosis; supersedes the open diagnoses of the same plant with the same `issue_key` (sets `superseded_by`); computes `follow_up_due_on` = today + `due_in_days` (household-local). It never changes status by itself. Event `diagnosis_recorded` (diagnosis ID, plant, issue key, pest type, follow-up due date and observation, risks noticed, superseded IDs). The engine creates the follow-up occurrence from this event.
4. `open_diagnosis`: the latest diagnosis of the plant with `superseded_by` and `closed_at` null, or None. `close_diagnosis` (admin, or system when the status returns to healthy): event `diagnosis_closed`. A follow-up or rescue checkpoint answered `symptom_gone` closes the diagnosis and symptoms inside `Tasks.complete` instead (Tasks rule 4), listed in its `occurrence_resolved`.
5. `record_plan` (system): kind `staged` or `rescue` takes a `StagedPlan`; `second_opinion` takes a `SecondOpinion`. Event `plan_recorded`. `latest_plan` returns the newest plan entry of that kind (any plan kind when None). `plans` returns the plant's plan entries (every entry with a `plan_kind`) at or after `since`, of the given kinds (every kind when None), newest first.
6. `record_review` (system): event `review_recorded`. `latest_review` returns the plant's newest `weekly_review` entry, or None.
7. `record_photo_comparison` (system): `inconclusive` is `Refused("inconclusive_not_recorded")`. Event `photo_compared`.

## Protocol: Notes

```python
class Note(BaseModel):
    id: NoteId
    plant_id: PlantId
    text: str
    source: Literal["chat", "card"]
    member_id: MemberId
    created_at: datetime

class Notes(Protocol):
    async def add(self, actor: Actor, plant_id: PlantId, text: str, *, source: Literal["chat", "card"]) -> Note: ...
    async def list(self, plant_id: PlantId, *, since: datetime | None = None) -> tuple[Note, ...]: ...
```

Admin or helper; text 1–2,000 characters: empty text raises `ValidationFailed("text", "empty")`, longer text `ValidationFailed("text", "too_long")`. Event `note_added`. `list` is newest first.

## Protocol: Tasks

```python
class Claim(BaseModel):
    member_id: MemberId
    claimed_at: datetime
    expires_at: datetime
    state: ClaimState

class Occurrence(BaseModel):
    id: OccurrenceId
    plant_id: PlantId
    kind: TaskKind
    origin: TaskOrigin
    state: TaskState
    due_on: date
    earliest_on: date            # the effective window (a snooze moves it)
    latest_on: date
    original_latest_on: date     # escalation counts from here
    snoozed_until: date | None
    source_ref: str | None
    observation: ObservationKind | None
    payload: Mapping[str, Any] | None
    issue_key: IssueKey | None
    predecessor_id: OccurrenceId | None
    created_at: datetime
    resolved_at: datetime | None
    resolved_by: MemberId | None
    resolved_via: ResolvedVia | None
    response: TaskResponse | None
    resolved_record: str | None
    cancelled_by: MemberId | None   # state cancelled: the member who cancelled it; None when the system cancelled it (and on every occurrence not cancelled)
    cancel_reason: str | None    # state cancelled: the reason given to cancel
    batch_id: BatchId | None
    claim: Claim | None
    def is_must_do(self, today: date) -> bool: ...     # open or snoozed and today >= latest_on
    def on_today_list(self, today: date) -> bool: ...   # False for an early decision item: origin decision and today < due_on (owner decision 2026-12-15, combined care days)
    def includes(self, day: date) -> bool: ...          # earliest_on <= day <= latest_on

class NewOccurrence(BaseModel):
    plant_id: PlantId
    kind: TaskKind
    origin: TaskOrigin
    due_on: date
    earliest_on: date
    latest_on: date
    idempotency_key: str
    source_ref: str | None = None
    observation: ObservationKind | None = None
    payload: Mapping[str, Any] | None = None
    issue_key: IssueKey | None = None
    predecessor_id: OccurrenceId | None = None

class CompletionInput(BaseModel):
    response: TaskResponse
    check_kind: CheckKind | None = None          # response "reading": required
    level: ReadingLevel | None = None            # response "reading"
    meter_value: float | None = None
    observation: ObservationKind | None = None   # response "observed"
    attachment_id: AttachmentId | None = None    # response "photo_sent"
    amount_ml: int | None = None
    strength: FeedStrength | None = None         # feed: None means by the feed advice (Tasks rule 4)
    happened_at: datetime | None = None

class Completed(BaseModel):
    outcome: Literal["completed"] = "completed"
    occurrence: Occurrence
    record_ref: str | None                       # "care:<id>", "reading:<id>", ...; None for not_now / acknowledged
    care_state_revision: int

CompletionResult = Completed | AlreadyResolved | AdviceChanged

class BulkSkip(BaseModel):
    occurrence_id: OccurrenceId
    reason: Literal["not_watering", "already_resolved", "advice_changed", "not_found"]

class BulkResult(BaseModel):
    batch_id: BatchId | None                     # None when nothing was completed
    completed: tuple[Completed, ...]
    skipped: tuple[BulkSkip, ...]

class Tasks(Protocol):
    async def create(self, actor: Actor, new: NewOccurrence) -> Occurrence: ...
    async def redate(self, actor: Actor, occurrence_id: OccurrenceId, *, due_on: date, earliest_on: date, latest_on: date, reset_original: bool = False) -> Occurrence: ...
    async def supersede(self, actor: Actor, occurrence_id: OccurrenceId, *, by: OccurrenceId | None = None) -> Occurrence: ...
    async def cancel(self, actor: Actor, occurrence_id: OccurrenceId, *, reason: str) -> Occurrence: ...
    async def get(self, occurrence_id: OccurrenceId) -> Occurrence: ...
    async def open_for_plant(self, plant_id: PlantId) -> tuple[Occurrence, ...]: ...
    async def open_all(self) -> tuple[Occurrence, ...]: ...
    async def due_on(self, day: date, *, include_overdue: bool = True) -> tuple[Occurrence, ...]: ...
    async def resolved_between(self, start: date, end: date) -> tuple[Occurrence, ...]: ...
    async def with_latest_between(self, start: date, end: date) -> tuple[Occurrence, ...]: ...
    async def batch(self, batch_id: BatchId) -> tuple[Occurrence, ...]: ...
    async def complete(self, actor: Actor, occurrence_id: OccurrenceId, seen_care_revision: int, response: CompletionInput, *, operation_id: OperationId, override_stale: bool = False) -> CompletionResult: ...
    async def complete_bulk(self, actor: Actor, occurrence_ids: tuple[OccurrenceId, ...], *, operation_id: OperationId) -> BulkResult: ...
    async def snooze(self, actor: Actor, occurrence_id: OccurrenceId, until: date) -> Occurrence: ...
    async def claim(self, actor: Actor, occurrence_id: OccurrenceId) -> Occurrence: ...
    async def release_claim(self, actor: Actor, occurrence_id: OccurrenceId) -> Occurrence: ...
    async def answer_claim(self, actor: Actor, occurrence_id: OccurrenceId, *, watered: bool, happened_at: datetime | None = None) -> CompletionResult: ...
    async def expire_claims(self, now: datetime) -> tuple[OccurrenceId, ...]: ...

TASK_RESPONSES: Mapping[TaskKind, tuple[TaskResponse, ...]]   # sync constant: the care-rules.md §8 table, responses in table order; every TaskKind is a key
```

The rules are `care-rules.md` §8–§10; in short:

1. `create`, `redate`, `supersede`: system actor only (the engine and the care package). `create` with an existing `idempotency_key` returns that occurrence and writes nothing. A new `follow_up` occurrence supersedes open `follow_up` occurrences of the same plant with the same `issue_key`, and only those. Events `occurrence_created`, `occurrence_redated` (applies to open and snoozed occurrences; clears a snooze; `original_latest_on` changes only with `reset_original`), `occurrence_resolved` (state superseded).
2. `cancel`: the system actor, the admin, or a helper for a `follow_up` occurrence. It stores `reason` as `cancel_reason`. A member's cancel sets `resolved_by` and `cancelled_by` to that member and `resolved_via` task; the system's sets both None and `resolved_via` system. Event `occurrence_resolved` (state cancelled).
3. `open_for_plant` and `open_all` return open and snoozed occurrences. `due_on(day)` returns open and snoozed occurrences whose effective window includes that day and, with `include_overdue`, those whose `latest_on` (for a snoozed one, `snoozed_until`) is before `day`. `resolved_between(start, end)` returns occurrences resolved on those local dates; `with_latest_between(start, end)` returns occurrences in any state whose `original_latest_on` lies between them (the monthly report). Both include both dates.
4. `complete` (admin or helper): if `operation_id` was seen, returns the first result. If the occurrence is no longer open or snoozed, returns `AlreadyResolved`. Otherwise asks `CareGuard.can_complete(occurrence_id, seen_care_revision, lang=<the acting member's language>)` (so the evidence of `AdviceChanged` reads in that member's language; `bulk` the same; languages, 2026-12-16): `AdviceChanged` is returned unchanged unless `override_stale` is true and the kind is `water` or `refill` ("I already watered it": the watering is recorded). The response must be in `TASK_RESPONSES[kind]` (`care-rules.md` §8), else `ValidationFailed("response", "not_for_kind")`; a `reading` response without `check_kind` is `ValidationFailed("check_kind", "required")`. On success writes exactly one record linked to the occurrence (a care entry with origin `task`, a reading, a growth entry, the closes of `symptom_gone`, or nothing for `not_now`/`acknowledged`), resolves the occurrence (`done`, `resolved_via` task) in the same transaction, releases its claim, and writes one `occurrence_resolved` event naming the record. A `reading` response is a reading (`Care.record_reading` semantics, including the ready-reading watering); "Not yet" on a watering task records the reading and leaves the watering task open for the engine to re-date. A `feed` completion with `strength` None records half when `Engine.guarded_advice(plant_id).feed` is `half`, otherwise full. An `observed` completion also stores the answer in the occurrence's `payload` under the key `"observed"` (the `ObservationKind` value, added to any existing payload keys) in the same transaction, so `Tasks.get`, `open_for_plant` and `resolved_between` return it; an undo or void that reopens the occurrence removes the key. The first `snooze` of an occurrence also stores its window before the snooze in `payload` under `"pre_snooze"` (`[earliest_on, latest_on]`, ISO dates; a later snooze keeps the first); an undo or void that reopens the occurrence restores that window (an overdue item stays overdue) and removes the key, and `redate` removes it (QA round 6, 2026-12-16). `observed` with `symptom_gone` closes the diagnosis and the symptoms `care-rules.md` §8 names in the same transaction and lists them in `occurrence_resolved` (`closed_diagnosis_id`, `closed_symptom_ids`), with no `diagnosis_closed` or `symptom_closed` event. An `intake_question` accepts only `not_now`, which sets the fact state `skipped`; answers go through the owning method (Inventory rule 9).
5. `complete_bulk`: watering occurrences only (`water`, `refill`); each is re-checked like `complete` at confirmation; every completed one gets a care entry with origin `bulk` and one shared `batch_id`; others are listed in `skipped`. One event `bulk_completed`. Undo of the batch is `Care.undo(UndoTarget(kind="batch", ...))`.
6. `snooze` (admin or helper): `until` must be after today (else `ValidationFailed("until", "not_after_today")`); an occurrence whose window has not opened (today < `earliest_on`; for a snoozed one that is its `snoozed_until`) is `Refused("not_open_yet")`, in any state (owner decision 2026-12-13, final QA round), so a snooze never moves `earliest_on` earlier (owner decision 2026-12-13, QA round); and no later than `Engine.snooze_limit(occurrence_id)`; `Refused("not_allowed")` where the limit is None (`care-rules.md` §9.4), `Refused("past_limit")` beyond it. Moves the same occurrence (state `snoozed`, `snoozed_until`, effective window `[until, max(latest_on, until)]`), never creates another, keeps `original_latest_on`, releases its claim. It reads as open again from `snoozed_until`. Event `occurrence_snoozed`.
7. Claims (`water` and `refill` occurrences only, else `Refused("not_claimable")`; an active claim by someone else: `Refused("already_claimed")`): `claim` sets the claimant and expiry now + 2 hours (`DEFAULTS.claim_ttl`), records no care; event `claim_made`. `release_claim` (the claimant or the admin): event `claim_released`. `expire_claims(now)` moves every active claim past its expiry to `expired_unconfirmed` and writes one `claim_expired` event listing them; a second run at the same time writes none. `answer_claim` (the claimant): `watered` completes the occurrence as `complete` would with response `watered`; not watered releases the claim. Claims are also released by any completion or snooze of the occurrence, a `not_ready` or `veto` reading on the plant, and the claimant's removal.

## Jobs

The services package registers one job on the container's job registry (`app.md`):

| Name | Schedule | After | Does |
|---|---|---|---|
| `services.photo_cleanup` | `Daily(time(4, 30))` | — | removes unlinked attachments older than `DEFAULTS.unlinked_photo_ttl` (Photos rule 4) |

## Bundle and household loader

```python
@dataclass(frozen=True)
class ServicesBundle:
    users: Users
    household: Household
    inventory: Inventory
    care: Care
    health: Health
    notes: Notes
    tasks: Tasks
    photos: Photos
    message_map: MessageMap
```

```python
# tests/fakes/household.py (T03)
CANONICAL_HOUSEHOLD: Final[CanonicalHousehold]                  # frozen plain data; T03 defines its dataclasses
CANONICAL_PROFILES: Final[Mapping[SpeciesKey, SpeciesProfile]]  # one profile per species key in CANONICAL_HOUSEHOLD

async def load_household(services: ServicesBundle, actor: Actor, *, species: FakeSpeciesKnowledge | None = None, only: Collection[str] | None = None) -> Mapping[str, int]: ...
async def seed_cycles(services: ServicesBundle, plant_key: str, n: int, interval_days: int, end: datetime) -> None: ...
```

1. `CANONICAL_HOUSEHOLD` is the canonical sample household: the Berlin location; members `alex` (admin, Telegram user 100001) and `anna` (helper, 100002); rooms `living_room`, `bedroom` and the outdoor `balcony` with their windows; and 12 plants by key (`monstera`, `sansevieria`, `orchid`, `pothos_reservoir`, `calathea`, `fern`, `aloe`, `tradescantia_water`, `unknown_plant`, `basil`, `rosemary`, `pelargonium`), each with nickname, room key, species key (None for `unknown_plant`), watering class (None: unknown), medium, status, position, height and flags. No value depends on the clock or on randomness.
2. `CANONICAL_PROFILES` holds the `SpeciesProfile` (`ai-routes.md`) of each species key in the household; its `watering_sensitivity` is that plant's watering class, so the class column takes effect through Engine rule 12 (`engine.md`); these profiles carry `source` `seed`, since a `generic` source would make the class unknown (QA round 3 fixes, 2026-12-15).
3. `load_household` takes the bundle (fake or real). It calls `ensure_admin(100001)` and `touch_profile(100001, "Alex")`, creates an invite and redeems it for Anna (100002), then sets the location and creates the rooms, windows and plants as `actor`. With `species`, it first `put`s every profile of `CANONICAL_PROFILES` into it (`ai-routes.md` §13). With `only`, it creates the members, location and rooms and only the plants whose keys are listed. It returns each created member, room and plant ID by key. Loading twice into the same services is refused. For tests, `ADMIN_USER_ID` is 100001.
4. `seed_cycles` finds the plant with that key by its canonical nickname and adds `n` completed cycles: `n + 1` cycle-starting waterings by the admin with origin `app`, `interval_days` apart, the last at `end`, each preceded one hour earlier by a ready reading of the plant's check kind (`care-rules.md` §1). Water culture gets `water_change` entries and no readings; clay pebbles get `refill` entries.

## Role matrix

✓ allowed; — refused with `PermissionDenied`. "Own" = the member's own record or switches. Reads (methods with no actor) are open to callers inside the process; the bot and the web layer resolve membership first.

| Operation | admin | helper | system | stranger |
|---|---|---|---|---|
| Users: create, list, revoke invites; remove member; request purge | ✓ | — | — | — |
| Users: set switches | own | own | — | — |
| Users: set language | own | own | — | — |
| Household: update settings, set or clear location | ✓ | — | — | — |
| Inventory: create, quick-setup or save rooms and windows; place; archive; restore; purge | ✓ | — | — | — |
| Inventory: create plant | ✓ | ✓ | — | — |
| Inventory: update facts, set spot, set height, set fact state | ✓ | plant they added, within 24 h; or answering an open intake question for that fact | — | — |
| Inventory: set species | ✓ | plant they added, within 24 h | ✓ | — |
| Photos: add | ✓ | ✓ | — | — |
| Photos: link | ✓ | own uploads | — | — |
| Photos: set view type | — | — | ✓ | — |
| Photos: delete | ✓ | own upload, within 24 h | — | — |
| Care: log care, intake watering, record reading | ✓ | ✓ | — | — |
| Care: undo | own or anyone's, within 10 min | own, within 10 min | — | — |
| Care: void (any age) | ✓ | — | — | — |
| Care: record environment event | — | — | ✓ | — |
| Health: set status | ✓ (one level up at a time) | — | worsen only | — |
| Health: symptoms, growth | ✓ | ✓ | — | — |
| Health: record diagnosis, plan, review, photo comparison | — | — | ✓ | — |
| Health: close diagnosis | ✓ | — | ✓ | — |
| Notes: add | ✓ | ✓ | — | — |
| Tasks: create, redate, supersede | — | — | ✓ | — |
| Tasks: cancel | ✓ | follow-ups only | ✓ | — |
| Tasks: complete, bulk, snooze, claim | ✓ | ✓ | — | — |
| Tasks: release claim, answer claim | claimant or admin | claimant | — | — |
| CareAdvisor: dismiss risk; ArtLibrary: approve, reject, generate; PlantIntelligence: second opinion (button); SpeciesKnowledge: regenerate with note | ✓ | — | as their contracts say | — |

Other packages' operations are in their contracts; each enforces its own rows.

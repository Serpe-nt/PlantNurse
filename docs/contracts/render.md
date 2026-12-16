# Render: the four code-drawn images

Code: `plantnurse.domain.render` (protocol, DTOs, `RENDER_SIZES`; T02). `RenderKind` is an enum of `domain.md` §2 (`plant_card`, `room_map`, `sun_chart`, `health_timeline`), the values of `render_cache.renderer`. Implementation: `plantnurse.render` (T32). Constants: `plantnurse.render.constants`. Fonts: `src/plantnurse/render/fonts/`.

Four deterministic PNG images drawn by code: plant card, room map, sun chart, health timeline. Callers pass IDs, and a `lang` keyword for the language of the image's words (`i18n.md` §4); Render resolves everything it draws through other packages' protocols, caches the file by content, and remembers the Telegram file ID once the bot has uploaded it. Generated art is only ever a backdrop or an illustration under code-drawn text (`art.md`).

## Protocol: Render

```python
class Render(Protocol):
    async def plant_card(self, plant_id: PlantId, *, lang: Language = Language.en) -> RenderResult: ...
    async def room_map(self, room_id: RoomId, *, lang: Language = Language.en) -> RenderResult: ...
    async def sun_chart(self, plant_id: PlantId, *, lang: Language = Language.en) -> RenderResult: ...
    async def health_timeline(self, plant_id: PlantId, days: int = 90, *, lang: Language = Language.en) -> RenderResult: ...
    async def set_file_id(self, key: str, file_id: str) -> None: ...
    async def forget_file_id(self, key: str) -> None: ...
```

```python
class RenderResult(BaseModel):
    key: str                        # cache key: 64 lowercase hex characters
    kind: RenderKind
    path: Path                      # absolute; DATA_DIR/render/<key[:2]>/<key>.png
    width: int                      # pixels, equals RENDER_SIZES[kind]
    height: int
    telegram_file_id: str | None    # set once the bot uploaded this exact file
```

```python
RENDER_SIZES: Mapping[RenderKind, tuple[int, int]]   # (width, height) in pixels; table below
```

| `RenderKind` | Size (W × H px) | Shown on (consumer) |
|---|---|---|
| `plant_card` | 1080 × 1350 | the bot's plant card (T50, through the `card_image` slot) |
| `room_map` | 1080 × 1350 (starting value) | the bot's room view (T50) |
| `sun_chart` | 1080 × 1080 (starting value) | the bot's Light screen (T50) |
| `health_timeline` | 1080 × 1350 (starting value) | the bot's History screen (T50) |

### Rules

1. **Flow of every image method.** Resolve the input DTO (below) from IDs through the protocols in rule 14 → compute the key (rule 3) → look up `render_cache`:
   - row present and file present: return it without drawing; update `last_used_at`;
   - row present, file missing (for example after a restore, since `DATA_DIR/render` is not backed up): draw, write to the row's path, keep the row and its `telegram_file_id`, return it;
   - no row: draw, write the file, insert the row, return it with `telegram_file_id = None`.
2. **Determinism.** The same input DTO, theme version, renderer version and library versions give a byte-identical file. PNG, RGB, fixed zlib level, no ancillary chunks that vary (no `tIME`, no text chunks carrying versions or dates). Renderers use only the bundled fonts in `src/plantnurse/render/fonts/` (with their licence file, for example `OFL.txt`), never a system font lookup; a character the bundled fonts lack is drawn as the font's missing-glyph box. No input holds the current instant: dates are household-local `date` values and drawn as absolute dates ("Tue 1 Dec"), never "today" or "yesterday".
3. **Cache key.** `key = content_hash({"kind": kind, "renderer_version": RENDERER_VERSIONS[kind], "theme_version": THEME_VERSION, "libraries": LIBRARY_VERSIONS, "input": input_dto})` with `content_hash` from `plantnurse.domain.canonical`. `THEME_VERSION: str`, `RENDERER_VERSIONS: Mapping[RenderKind, str]` and `LIBRARY_VERSIONS: Mapping[str, str]` (the installed Pillow version and the FreeType and raqm versions Pillow reports through `PIL.features.version`, `"none"` when absent; read at import; matplotlib is not used) live in `plantnurse.render.constants`. Images enter the input by hash (`PhotoRef.sha256`, `ArtRef.sha256`), never by path. Any changed drawn value, image, theme version, renderer version or library version changes the key. Bump the renderer version whenever its drawing code or fonts change.
4. **Files and table.** `render_cache` (owner render, `domain.md` §7): `key` = rule 3; `renderer` = the `RenderKind` value; `path` relative to `DATA_DIR` (`render/<key[:2]>/<key>.png`), so a restore into another data directory still resolves; `plant_id` (a plain integer with no foreign key, so the row outlives a purge until rule 12 removes it; null for room maps); `attachment_ids` (the attachments the input used, `[]` when none); `telegram_file_id`; `created_at`; `last_used_at`. A file is written to a temporary name in the same folder and renamed into place before its row is committed. `RenderResult.path` is absolute.
5. **Telegram file IDs.** `set_file_id(key, file_id)` stores the ID the bot got from uploading `path` (the bot passes it as `PhotoRef.remember`, `bot-framework.md` §9.2); the next call for that key returns it, and the bot sends by file ID. `forget_file_id(key)` clears only the file ID (the bot calls it when Telegram rejects the ID, then uploads `path` again and calls `set_file_id`). Both are idempotent and do nothing for an unknown key (the entry may have been pruned). Neither changes the file or the key.
6. **Errors.** `NotFound` for an unknown or purged plant or room. `ValidationFailed("days", ...)` when `days` is outside 1–365. "Not available" light is never raised: it is drawn (rule 10). Archived plants render normally.
7. **No banners, no nudge images.** Render has no renderer for care messages, reminders, alerts or any nudge, and no seasonal or weather banner. Care messages carry no image (T40). Exactly the six protocol methods exist.
8. **Text never comes from art.** Every word and number is drawn by render code. Art (`ArtLibrary.get`) is used only as the card backdrop and, when the plant has no photo, as the species illustration. Only what `get()` returns is used (approved assets only, `art.md`); render never calls a generation method. Swapping art for none leaves every text item identical.
9. **Estimates are labelled.** Every light value on any image is labelled as an estimate. The four verdict words are exactly "too dark", "low", "good", "very bright" (`LightBand`); scorch risk is a separate warning, never a fifth band.
10. **Not available.** When light is not available, the light line on the card, the plant markers on the map and the whole sun chart say so in words instead of values. Sun chart texts by reason: `no_location` "Light not available: set your city in Settings"; `no_placement` "Light not available: set where this plant stands"; `not_computed` and `computing` "Light not computed yet"; `service_unavailable` "Light not available right now". A plant with no species profile has no thresholds and no verdict: the card says "Light: needs the species" and the chart draws bars without threshold lines.
11. **Drawing off the event loop.** Drawing runs in a worker thread (`asyncio.to_thread`), at most `RENDER_CONCURRENCY` (starting value 1) at a time. Each renderer finishes in under 1.5 s on one core at its size.
12. **Clean-up.** Render subscribes to `photo_deleted`: every cache entry whose `attachment_ids` hold that attachment loses its row and file. On `plant_purged`: every entry whose `plant_id` is that plant, and every `room_map` entry, loses its row and file. A daily job `render.prune` (`Daily(at=time(3, 45))`, starting value) deletes entries whose `last_used_at` is older than `RENDER_CACHE_MAX_AGE_DAYS` (starting value 30), row and file. Subscribers tolerate a repeat.
13. **Layout.** Each renderer builds a plain layout spec (text items with string and box, shapes, image slots with their `PhotoRef`/`ArtRef`/`PlaceholderRef`) and rasterises it; the rasteriser has no logic. No text box leaves the canvas and no two text boxes intersect, including for: no photo, a 40-character name, a room with no windows, 30 plants in one room, unknown species, all-zero light, five standing risks. Colour is never the only signal: status and verdict colours are paired with an icon or word.
14. **What Render may consume** (read-only calls only; never another package's tables, never an AI route, never a generation method): Household (`time_zone()`, `location()`), Users (`member()` for display names), Inventory (`plant()`, `room()`, `plants(room_id=...)`), Photos (`attachments()`, `stored()`), Care (`last_watering(include_intake=True)`, `entries()`), Health (`status_history()`), Engine (`guarded_advice()`), Light (`thresholds()`, `light_verdict()`, `monthly_profile()`, `sun_path()`), SpeciesKnowledge (`get()` only, never `get_or_create()`), CareAdvisor (`standing_risks()`), ArtLibrary (`get()` only).
15. **Provided by** T32 (`render.register(container)` binds Render, subscribes to the two events, registers `render.prune` with `container.jobs.add`). **Consumed by** T50 (card image, sun chart, timeline, room map; sends by stored file ID on every later send), T13 (`BotDeps.render`), T42/T52/T53 (end to end, including a restored timeline drawing again). The Mini App draws its own charts and does not use Render (T33). Fake: `FakeRender` in `tests/fakes/render.py` (T04).

## Input DTOs

What Render hashes and draws. One per kind; built only by Render's resolver. Defined in `plantnurse.domain.render`.

```python
class PhotoRef(BaseModel):          # a household photo; the only image type a timeline accepts
    type: Literal["photo"] = "photo"
    attachment_id: AttachmentId
    size: PhotoSize                 # which stored copy is drawn
    sha256: str                     # hash of that copy (Photos.stored(...).sha256)

class ArtRef(BaseModel):            # an approved art asset (ArtLibrary.get)
    type: Literal["art"] = "art"
    asset_id: ArtAssetId
    key: AssetKey
    sha256: str

class PlaceholderRef(BaseModel):    # a built-in flat-style placeholder of the theme
    type: Literal["placeholder"] = "placeholder"
    name: str

CardImage = Annotated[PhotoRef | ArtRef | PlaceholderRef, Field(discriminator="type")]
```

```python
class SpeciesLabel(BaseModel):
    name: str | None                # display name; None when not identified
    state: Literal["confirmed", "estimate", "not_identified"]

class LightSummary(BaseModel):     # from Light.light_verdict
    band: LightBand | None          # None when unavailable or no species profile
    scorch: bool = False            # LightVerdict.scorch_risk
    unavailable: UnavailableReason | None = None
    no_species: bool = False        # no species profile, so no thresholds and no verdict

class NextAction(BaseModel):        # from Engine.guarded_advice
    action: DecisionAction
    amount_ml: int | None = None
    medium: GrowingMedium = GrowingMedium.unknown  # the plant's growing medium: a bark plant's check names the bark (QA round 6, 2026-12-16)

class LastWatering(BaseModel):      # from Care.last_watering(plant_id, include_intake=True)
    on: date                        # household-local date of happened_at
    member_name: str | None         # who watered; None when unknown or reported at intake
    reported: bool                  # CareEntry.origin == intake (approximate): the last watering reported when the plant was added

class PlantCardInput(BaseModel):
    plant_id: PlantId
    nickname: str
    species: SpeciesLabel
    status: PlantStatus
    archived: bool
    room_name: str | None           # None: no placement
    light: LightSummary
    risks: tuple[StandingRiskKind, ...]   # all open risks, oldest first; drawn: three, then "+N more"
    next_action: NextAction | None  # None for archived plants
    last_watering: LastWatering | None
    image: CardImage
    backdrop: ArtRef | None
```

```python
class MapWindow(BaseModel):
    window_id: WindowId
    wall: Wall
    offset_m: float
    width_m: float

class MapPlant(BaseModel):
    plant_id: PlantId
    nickname: str
    x_m: float | None               # None: room known, position not set
    y_m: float | None
    band: LightBand | None
    scorch: bool = False

class SunPoint(BaseModel):
    azimuth_deg: float              # compass, clockwise from north
    elevation_deg: float            # > 0 only

class RoomMapInput(BaseModel):
    room_id: RoomId
    name: str
    kind: RoomKind
    width_m: float
    depth_m: float
    rotation_deg: float
    windows: tuple[MapWindow, ...]  # ordered by window_id
    plants: tuple[MapPlant, ...]    # ordered by plant_id; non-archived plants whose current placement is this room
    local_date: date                # date of the sun path
    sun_path: tuple[SunPoint, ...]  # Light.sun_path(local_date).samples; empty when unavailable
    sun_path_unavailable: UnavailableReason | None = None
```

```python
class ChartMonth(BaseModel):       # one MonthLight of Light.monthly_profile, the drawn fields only
    month: int                      # 1–12
    dli_level: float                # mol/m²/day, level plane at canopy height
    dli_tilted: float               # mol/m²/day, tilted plane; extra information only
    sun_hours: float                # direct-sun hours per day

class SunChartInput(BaseModel):
    plant_id: PlantId
    nickname: str
    unavailable: UnavailableReason | None = None   # set: draw the not-available card; months empty
    months: tuple[ChartMonth, ...]  # 12 entries, January first, or empty
    light_class: LightClass | None  # None: no species profile
    survival: float | None          # Light.thresholds(light_class).survival_min (mol/m²/day, level plane)
    good_growth: float | None       # .good_growth_min
    growing_season_months: tuple[int, ...]   # MonthlyProfile.brightest_months: the six months the verdict is judged on, ascending
    current_month: int
    canopy_height_m: float
    height_source: HeightSource
    profile_reviewed: bool | None   # SpeciesProfile.reviewed; None: no species profile
```

```python
class StatusMark(BaseModel):
    on: date
    status: PlantStatus

class TimelinePhoto(BaseModel):
    on: date
    photo: PhotoRef                 # household photos only, by type

class CareTick(BaseModel):
    on: date
    kind: CareKind

class HealthTimelineInput(BaseModel):
    plant_id: PlantId
    nickname: str
    start_on: date
    end_on: date
    initial_status: PlantStatus     # status at start_on
    status_changes: tuple[StatusMark, ...]   # ascending
    photos: tuple[TimelinePhoto, ...]        # at most TIMELINE_MAX_PHOTOS, ascending
    care_ticks: tuple[CareTick, ...]         # ascending by (on, kind)
```

## Per-image rules

### Plant card (1080 × 1350)

1. Image slot: the newest photo of view type `whole_plant` among the plant's newest `CARD_PHOTO_LOOKBACK` (starting value 20) attachments (`Photos.attachments(plant_id, limit=CARD_PHOTO_LOOKBACK)`), else the newest attachment of any view type, drawn from its `px1568` copy (`Photos.stored(attachment_id, PhotoSize.px1568)`) and centre-cropped to fill the slot. No photo: `ArtLibrary.get("species:<species_key>")` when the plant has a species key that fits the `AssetKey` grammar and `get` returns an image; otherwise the built-in placeholder. A pending or rejected asset is never returned by `get()`, so it never appears.
2. Backdrop: the approved `backdrop:<n>` assets in ascending `n` (`ArtLibrary.get` for n = 1 … `BACKDROP_COUNT` of `art.md`); `plant_id mod count` picks one; none approved gives the flat theme background.
3. Species: `not_identified` when the plant has no species key ("Species not identified"); `confirmed` when `species_confirmed`; otherwise `estimate` ("<name> (estimate)").
4. Light: from `Light.light_verdict(plant_id, light_class, sun_tolerance)` with the light class and sun tolerance of `SpeciesKnowledge.get(species_key)`; drawn "Light: <verdict> (estimate)", plus a separate "Scorch risk" warning when flagged.
5. Last watering from `Care.last_watering(plant_id, include_intake=True)`, drawn as a fact: "Watered Tue 1 Dec by Anna"; without a member "Watered Tue 1 Dec"; a reported intake entry "Watered around Tue 24 Nov (reported)", with no member name.
6. Each `StandingRiskKind` has one fixed short label in the theme.

### Room map (1080 × 1350)

1. Indoor room, drawn top-down in the room frame (`light-weather.md`): scale `s`, origin offset `(ox, oy)`; room point `(x, y)` is drawn at pixel `(ox + x·s, oy + (depth − y)·s)`. Wall A at the top, B on the right, C at the bottom, D on the left.
2. Compass rose: the north arrow is rotated counter-clockwise from "up" by `rotation_deg` (up is the room's +y, azimuth = rotation).
3. Each window is labelled with the `Compass8` direction nearest its wall's outward azimuth (A = r, B = r + 90°, C = r + 180°, D = r + 270°, modulo 360); a value exactly half-way rounds clockwise. Required cases: r = 0, window on B → right edge, "E"; r = 90, window on A → top edge, "E", north arrow pointing left; r = 30, window on C → "SW" (210°).
4. Sun path: each `SunPoint` is drawn in direction `θ = azimuth − rotation` (clockwise from +y) from the room centre, pixel direction `(sin θ, −cos θ)`, as one arc.
5. Plants: numbered markers coloured and iconed by verdict, with a legend list (number, name, verdict word), so 30 plants never overlap. Plants with no position are listed under "Position not set".
6. Outdoor room: no floor plan; the compass with the facing direction and an "Outdoor" strip listing its plants with their verdicts.

### Sun chart (1080 × 1080)

1. Twelve bars of `dli_level` from `Light.monthly_profile(plant_id)`; two horizontal lines at `survival` and `good_growth`, each labelled in text; legend "Level plane at canopy height (<h> m)" with one decimal.
2. Direct-sun hours as a second series. The current month is marked. The six `growing_season_months` are marked as the growing season. `dli_tilted` may appear only as a small marker labelled "facing the window", never as the bars.
3. Footer "Light values are estimates" always; plus "Thresholds from an unreviewed species profile (estimate)" when `profile_reviewed is False`; plus "Height not entered (estimate)" when `height_source == default`.
4. `unavailable` set: the not-available card (rule 10) at the same size.

### Health timeline (1080 × 1350)

1. Window: the `days` local days ending today. Photos: the newest `TIMELINE_MAX_PHOTOS` (starting value 9) attachments in the window, drawn oldest first; a status ribbon from `Health.status_history(plant_id, since=...)`; one tick per non-voided care entry of `Care.entries(plant_id, since=...)` (origin `intake` excluded).
2. Household photos only: `TimelinePhoto.photo` admits only a `PhotoRef`, so an art asset, a render output or an edited image cannot be passed (validation error). Portraits never appear.

## Conformance (`RenderConformance`, `tests/contracts/render.py`)

Checked through the protocol only. `arrange` must offer: a plant with and without a photo, a plant rename, a room with a given rotation and windows, clearing the household location, and the sample household.

1. Each of the four methods returns a `RenderResult` for the sample household: `key` is 64 lowercase hex, `path` is absolute, exists, ends in `.png`, and the PNG's dimensions equal `RENDER_SIZES[kind]`.
2. Calling the same method twice with no change returns equal results and identical file bytes.
3. After renaming the plant, `plant_card` returns a different key; the earlier file is unchanged.
4. Deleting the file at `path` and calling again returns the same key and path, the file exists again, its bytes equal the earlier bytes, and a file ID set before is still returned.
5. `set_file_id(key, "F")` then the same call returns `telegram_file_id == "F"`; `forget_file_id(key)` then returns `None` with the same key. Both on an unknown key raise nothing.
6. Unknown plant or room ID raises `NotFound`; `health_timeline(plant, days=0)` and `days=366` raise `ValidationFailed`.
7. With no household location, `sun_chart` and `room_map` return results and raise nothing.
8. The protocol class has exactly the methods `plant_card`, `room_map`, `sun_chart`, `health_timeline`, `set_file_id`, `forget_file_id`; no attribute name contains "banner", "nudge" or "care_message".

# Light and weather: room frame, Weather, Light

Code: `plantnurse.domain.light_weather` (T02: DTOs, the two protocols, the frame helpers of §2.12). Providers: the `weather` package binds **Weather** (T20, `weather/`) and **Light** (T27, `weather/pipeline/`). The pure light library `light/` (T11) and `light/integration/` (T15) has no protocol; only the `weather` package imports it. Registration (`app.md` §2): `weather.register(container)` provides `Weather` and calls `weather.pipeline.register(container)` when that sub-package exists, which provides `Light`; `light.register(container)` provides nothing and only discovers `light.integration`. Shared fixture: `docs/contracts/fixtures/room_frame_east_west.json` (Chief-written; read in place, never copied).

What this file fixes: the room frame every package and the Mini App use; the light and weather rules other packages rely on; the Weather protocol (forecast, measured weather, geocoding, alerts, heating season, dark months, summary, attributions); the Light protocol (daily and monthly light, verdicts, risk basis, outlook, spot comparison, heatmaps, spot evaluation, sun path); jobs and events of the `weather` package; conformance rules for both protocols.

Neither protocol takes an `Actor`, so neither raises `PermissionDenied`. Neither raises `Refused`. Enums used below are in `domain.md` §2: `Wall`, `Compass8`, `RoomKind`, `LightClass`, `SunTolerance`, `LightBand`, `HeightSource`, `UnavailableReason`, `WeatherCondition`, `UrgentAlertKind`, `StandingRiskKind`, `HeatmapSpotKind`, `ScorchTrigger`. Every DTO below is a pydantic `BaseModel` with `model_config = ConfigDict(frozen=True)` (the line is omitted from the code blocks).

## 1. Units

| Quantity | Unit | Notes |
|---|---|---|
| Length, height, distance | m | Stored and compared to the millimetre (§2.11) |
| Angle, azimuth, elevation | degrees | Azimuth: compass degrees clockwise from north, in [0, 360). Elevation: apparent (refracted) unless stated |
| Instant | aware UTC `datetime` | Weather hours are stamped with the END of the hour (`hour_end`) |
| Local day | `datetime.date` in the household zone | A daylight-saving day has 23 or 25 hours |
| Irradiance | W/m² | Open-Meteo hourly values are means over the hour before `hour_end` |
| Photon flux density | µmol/m²/s | |
| Daily light integral (DLI) | mol/m²/day | Shown to people as "daily light", never "DLI" |
| Direct-sun hours, exceedance hours | h/day | Means over the days of a month when monthly |
| Temperature | °C | |
| Wind speed and gusts | m/s | 60 km/h = 16.67 m/s |
| Precipitation | mm | |
| Snow depth | m | |
| Cloud cover, relative humidity | % | |

## 2. Room frame

### 2.1 Axes and rotation

- A room is a rectangle of width W (along +x), depth D (along +y) and height H, in metres. z is up.
- The room's **rotation** r is the compass azimuth of its +y axis, 0 ≤ r < 360.
- **+x is +y turned 90° clockwise seen from above.** A room with rotation 0 has +y north and +x east.
- **Origin:** the floor corner where walls C and D meet. The floor spans x ∈ [0, W], y ∈ [0, D].

### 2.2 Walls

Walls are named by outward normal (`Wall` in `domain.md`):

| Wall | Line | Outward normal (room) | Outward azimuth | Length | Screen side |
|---|---|---|---|---|---|
| A | y = D | (0, 1) | r | W | top |
| B | x = W | (1, 0) | r + 90 | D | right |
| C | y = 0 | (0, −1) | r + 180 | W | bottom |
| D | x = 0 | (−1, 0) | r + 270 | D | left |

Azimuths are taken modulo 360.

### 2.3 Windows: offset convention, faces, reveal

- A window's `offset_m` is the distance along its wall from the wall's start corner to the window's near edge. The window runs from `offset_m` to `offset_m + width_m`:
  - walls A and C: along +x from x = 0, so it spans x ∈ [offset, offset + width];
  - walls B and D: along +y from y = 0, so it spans y ∈ [offset, offset + width].
- Vertically every opening spans z ∈ [sill, sill + height].
- The **inner face** is the opening on the wall line (the room-side surface). The **outer face** is the same rectangle moved outward along the outward normal by `reveal_depth_m` (default 0.2 m).

| Wall | Inner face | Span start → end (x, y) | Outer face | Inward normal |
|---|---|---|---|---|
| A | y = D | (offset, D) → (offset + width, D) | y = D + reveal | (0, −1) |
| B | x = W | (W, offset) → (W, offset + width) | x = W + reveal | (−1, 0) |
| C | y = 0 | (offset, 0) → (offset + width, 0) | y = −reveal | (0, 1) |
| D | x = 0 | (0, offset) → (0, offset + width) | x = −reveal | (1, 0) |

- **Left and right facing a window** (for `SpotSide`, "as seen from inside, facing the window"): a person inside faces the outward normal n = (nx, ny); their right is (ny, −nx). Facing A: right is +x. Facing B: right is −y. Facing C: right is −x. Facing D: right is +y.
- **Distance from a window** (for `SpotDistance` and heatmap spots): measured from the window's wall line along the inward normal.

### 2.4 Room to East-North-Up and back

The room origin coincides with the ENU origin; only directions matter.

- E = x·cos r + y·sin r
- N = −x·sin r + y·cos r
- U = z
- Inverse: x = E·cos r − N·sin r, y = E·sin r + N·cos r.
- A room-frame horizontal vector (vx, vy) has compass azimuth (r + atan2(vx, vy)) mod 360, with atan2 in degrees.

### 2.5 Sun vector

For sun azimuth a and elevation e (apparent elevation for every light calculation):

- ENU: s = (sin a·cos e, cos a·cos e, sin e).
- Room frame: s = (sin(a − r)·cos e, cos(a − r)·cos e, sin e).
- The sun is **in front of** a wall when s · n_out > 0, with n_out the wall's outward normal as a 3-vector (z = 0).

### 2.6 Facing labels (`Compass8`)

- A wall's facing is its outward azimuth (§2.2). An outdoor room's facing is r.
- **45° binning:** label = POINTS[floor(((a mod 360) + 22.5) / 45) mod 8], POINTS = (n, ne, e, se, s, sw, w, nw). Each label covers [c − 22.5°, c + 22.5°) around its centre c. So 22.5° is ne, 337.5° is n, 359.9° is n.
- Display form: the upper-case label, e.g. "E", with the azimuth when space allows ("B · E 90°").

### 2.7 Screen and image mapping

Screen y runs down. Every drawing (Render images, the Mini App editor and heatmap) draws the room unrotated with wall A at the top and B on the right:

- px = pad + x·s, py = pad + (D − y)·s, with scale s in px/m and margin pad in px (images: pad 0 unless the layout adds a margin).
- Inverse: x = (px − pad)/s, y = D − (py − pad)/s.
- On screen, window offsets on walls A and C run left to right; on walls B and D bottom to top.
- A compass direction a points (a − r) degrees clockwise from screen-up. The north arrow is therefore rotated r degrees counter-clockwise from up (rotation 90: north points left).
- Python: the helpers in §2.12. Web: `webapp/src/geometry/frame.ts` (T24) implements the same formulas; no other web code converts coordinates.

### 2.8 Outdoor rooms

An outdoor spot is a room of kind `outdoor` (`domain.md` `rooms`). It holds the answers shared by every plant there:

- r is the facing azimuth: the outward normal of the building facade, the direction of +y away from the building.
- The facade is the line y = 0; the building occupies y < 0. x runs along the facade (0 to W), y away from it (0 to D).
- No windows (§2.11 refuses them), no room-reflection term, no glazing; `wall_reflectance` is ignored.
- **Building mask:** every 15° obstruction sector (`domain.md` §5) whose centre is more than 90° from r has elevation 90°; the others 0°. Derived, not stored.
- **Slab:** when `slab_above`, a horizontal opaque plane at z = `slab_height_m` covering y ∈ [0, `slab_depth_m`] for all x.
- **Railing:** when `railing` ≠ none, a vertical plane at y = `railing_distance_m` from z = 0 to `railing_height_m` for all x. A ray crossing it below its top is multiplied by the railing transmittance (`domain.md` §5: none 1.0, solid 0.0, glass 0.8, open 0.75). Only points with y < `railing_distance_m` are behind it.
- A plant's placement there holds x (along the facade), y (distance from the facade, default 0.8) and canopy height (default 0.5). Defaults: `domain.md` §5. There is no per-plant outdoor-spot table.
- A beam crossing a railing with transmittance > 0 counts as reaching the plant.

### 2.9 Worked example per wall

Room W = 4 m, D = 5 m, H = 2.6 m, rotation 0. A window 1.2 m wide, 1.4 m tall, sill 0.85 m, reveal 0.2 m, offset 1.0 m, placed on each wall in turn. Screen at s = 100 px/m, pad 0.

| Wall | Faces | Inner span (x, y) | Outer face | z | Screen span (px, py) | Screen side |
|---|---|---|---|---|---|---|
| A | 0° N | (1.0, 5.0) → (2.2, 5.0) | y = 5.2 | 0.85–2.25 | (100, 0) → (220, 0) | top |
| B | 90° E | (4.0, 1.0) → (4.0, 2.2) | x = 4.2 | 0.85–2.25 | (400, 400) → (400, 280) | right |
| C | 180° S | (1.0, 0.0) → (2.2, 0.0) | y = −0.2 | 0.85–2.25 | (100, 500) → (220, 500) | bottom |
| D | 270° W | (0.0, 1.0) → (0.0, 2.2) | x = −0.2 | 0.85–2.25 | (0, 400) → (0, 280) | left |

The same window with offset 3.0 fits walls B and D (3.0 + 1.2 ≤ 5) and is refused on A and C (3.0 + 1.2 > 4) with `ValidationFailed("windows[0].offset_m", "exceeds_wall")`.

### 2.10 Rotation table

Outward azimuth and `Compass8` label per wall, and the room axes in ENU (E, N):

| r | A | B | C | D | +x in ENU | +y in ENU |
|---|---|---|---|---|---|---|
| 0 | 0 n | 90 e | 180 s | 270 w | (1, 0) east | (0, 1) north |
| 30 | 30 ne | 120 se | 210 sw | 300 nw | (0.8660254, −0.5) | (0.5, 0.8660254) |
| 90 | 90 e | 180 s | 270 w | 0 n | (0, −1) south | (1, 0) east |
| 270 | 270 w | 0 n | 90 e | 180 s | (0, 1) north | (−1, 0) west |

Room-frame sun vectors: sun at a = 90, e = 0 is (1, 0, 0) at r = 0 and (0, 1, 0) at r = 90; sun at a = 180, e = 30 is (0.8660254, 0, 0.5) at r = 90.

### 2.11 Geometry validation (the fit rule)

`validate_room_geometry` and `validate_position` (§2.12) are the single implementation. `Inventory` calls them on every create and save and lets their `ValidationFailed(field, reason)` through unchanged; the web API returns it as a 422 body with the same reason (`web-api.md` §7).

1. Every length is first rounded to the millimetre (integer mm, half to even as Python's `round`; the Mini App rounds the same way); comparisons are exact on those integers. Rotation is rounded to 0.01°.
2. Checks run in this order and the first failure is raised, as (field, reason):
   1. `width_m`, `depth_m`, `height_m` each > 0, else (that field, `not_positive`).
   2. 0 ≤ `rotation_deg` < 360, else (`rotation_deg`, `out_of_range`).
   3. An outdoor room has no windows, else (`windows`, `windows_outdoor`).
   4. For each window i in the given order: `width_m` > 0 (`windows[i].width_m`, `not_positive`); `height_m` > 0 (`windows[i].height_m`, `not_positive`); `offset_m` ≥ 0 (`windows[i].offset_m`, `negative`); `offset_m + width_m` ≤ the wall's length (§2.2) (`windows[i].offset_m`, `exceeds_wall`); `sill_m` ≥ 0 (`windows[i].sill_m`, `negative`); `sill_m + height_m` ≤ H (`windows[i].height_m`, `exceeds_ceiling`); 0 ≤ `reveal_depth_m` ≤ 1 (`windows[i].reveal_depth_m`, `out_of_range`).
   5. Two windows on one wall must not overlap: spans [o₁, o₁ + w₁] and [o₂, o₂ + w₂] overlap when o₁ < o₂ + w₂ and o₂ < o₁ + w₁ (touching is allowed). The later window j is named: (`windows[j].offset_m`, `overlaps_window`).
3. `validate_position`: 0 ≤ x ≤ W (`x_m`, `outside_floor`); 0 ≤ y ≤ D (`y_m`, `outside_floor`); canopy height ≥ 0 (`canopy_height_m`, `negative`) and ≤ H (`canopy_height_m`, `exceeds_ceiling`).
4. Index i is the window's position in the list passed in, zero-based. The reason is always one of the fixed codes below; it never contains a number or user text.

   | Reason | Meaning |
   |---|---|
   | `not_positive` | a size that must be greater than 0 is not |
   | `negative` | an offset, sill or canopy height is below 0 |
   | `out_of_range` | rotation outside [0, 360), reveal depth outside [0, 1] m, or a canopy height that is not a finite number (`Inventory`) |
   | `windows_outdoor` | an outdoor room was given windows |
   | `exceeds_wall` | the window runs past the end of its wall |
   | `exceeds_ceiling` | the window top or the canopy is above the room height |
   | `overlaps_window` | the window overlaps an earlier window on the same wall |
   | `duplicate_window` | a window id appears twice in one room save (`Inventory` checks it; QA round 7) |
   | `outside_floor` | the position lies outside the floor |

5. The other window fields (`glazing`, `glazed_fraction`, `opens_for_airing`, `obstruction`, `overhang` of `WindowSpec`, `services.md`) are validated by `Inventory`, not here.

### 2.12 Frame helpers (pure, sync)

`plantnurse.domain.light_weather` provides these; T02 implements them and tests §2.9 and §2.10 with them. T10 (Inventory), T11, T32, T34 and the fakes use them instead of their own copies.

```python
class RoomFrame(BaseModel):
    width_m: float          # W, along +x
    depth_m: float          # D, along +y
    height_m: float         # H
    rotation_deg: float     # compass azimuth of +y, 0 <= r < 360

class WindowFrame(BaseModel):
    wall: Wall
    offset_m: float
    width_m: float
    height_m: float
    sill_m: float
    reveal_depth_m: float = 0.2

class WindowSpan(BaseModel):
    start: tuple[float, float]          # inner face at offset, room (x, y)
    end: tuple[float, float]            # inner face at offset + width
    outer_start: tuple[float, float]    # outer face, same order
    outer_end: tuple[float, float]
    z_bottom: float                     # sill
    z_top: float                        # sill + height
    outward_normal: tuple[float, float] # room frame
    outward_azimuth_deg: float
    facing: Compass8

POINTS: tuple[Compass8, ...]                 # (n, ne, e, se, s, sw, w, nw)
WALL_OFFSET_DEG: Mapping[Wall, float]        # A 0, B 90, C 180, D 270
SCREEN_SIDE: Mapping[Wall, Literal["top", "right", "bottom", "left"]]

def wall_azimuth(rotation_deg: float, wall: Wall) -> float: ...           # in [0, 360)
def compass8(azimuth_deg: float) -> Compass8: ...                        # §2.6
def wall_length(room: RoomFrame, wall: Wall) -> float: ...
def outward_normal(wall: Wall) -> tuple[float, float]: ...
def right_when_facing(wall: Wall) -> tuple[float, float]: ...            # §2.3
def room_to_enu(rotation_deg: float, x: float, y: float) -> tuple[float, float]: ...
def enu_to_room(rotation_deg: float, east: float, north: float) -> tuple[float, float]: ...
def vector_azimuth(rotation_deg: float, vx: float, vy: float) -> float: ...
def sun_vector_room(azimuth_deg: float, elevation_deg: float, rotation_deg: float) -> tuple[float, float, float]: ...
def window_span(room: RoomFrame, window: WindowFrame) -> WindowSpan: ...  # no validation
def room_to_screen(room: RoomFrame, x: float, y: float, scale: float, pad: float = 0.0) -> tuple[float, float]: ...
def screen_to_room(room: RoomFrame, px: float, py: float, scale: float, pad: float = 0.0) -> tuple[float, float]: ...
def validate_room_geometry(room: RoomFrame, kind: RoomKind, windows: Sequence[WindowFrame]) -> None: ...  # §2.11, raises ValidationFailed
def validate_position(room: RoomFrame, x_m: float, y_m: float, canopy_height_m: float) -> None: ...      # §2.11, raises ValidationFailed
def light_band(dli: float, thresholds: ClassThresholds) -> LightBand: ...  # §3.5

ATTRIBUTION_OPEN_METEO: Final = "Weather data by Open-Meteo.com"
ATTRIBUTION_COPERNICUS: Final = "Generated using Copernicus Climate Change Service information"
FALLBACK_DARK_MONTHS: Final = (1, 2, 3, 10, 11, 12)   # northern hemisphere, or no location
FALLBACK_DARK_MONTHS_SOUTH: Final = (4, 5, 6, 7, 8, 9)
def fallback_dark_months(latitude: float | None) -> tuple[int, ...]: ...  # SOUTH when latitude < 0, else FALLBACK_DARK_MONTHS; callers' choice when Weather.dark_months is not available
def growing_start(today: date, dark_months: tuple[int, ...]) -> date: ...  # today when its month is not dark, else the first day of the first later month that is not dark; today when every month is dark (owner decision 2026-12-13)
def is_rest_day(day: date, dark_months: tuple[int, ...], lead_days: int = 14) -> bool: ...  # day's month is dark, or day + lead_days falls in a dark month (owner decision 2026-12-13)
```

Rules: every helper is deterministic and side-effect free; room → ENU → room and room → screen → room return the input within 1 mm at any rotation; `window_span` reproduces the §2.3 table.

### 2.13 The shared east/west fixture

`docs/contracts/fixtures/room_frame_east_west.json` is the one copy. Python tests (T02 helpers, T11 engine, T04 Light fake and the Light conformance suite) and the web tests (T24 `frame.ts`) read it from that path. A test fails with a message naming the path when it is missing, and a test fails if a copy exists under `tests/` or `webapp/`.

- **Location** 50.0° N, 8.0° E, elevation 100 m, Europe/Berlin; **local date** 2026-03-20 (UTC+1 that day).
- **Cases:** rotation 0 with a window on wall B (east) and one on wall D (west); rotation 90 with a window on wall A (east) and one on wall C (west). Room 4 × 5 × 2.6 m. Each window carries its receiver point and its expectations: outward azimuth, `Compass8` label, screen side, outward normal in ENU, inner span in room and screen coordinates, the receiver's ENU and screen coordinates, and the beam expectation.
- **Beam expectation**, per window **alone** (evaluate the room with only that window; other windows removed): over every 5-minute sub-step midpoint whose household-local date is 2026-03-20, the beam reaches the receiver through that window at no fewer than `min_lit_substeps` midpoints; for an east window every such midpoint is **before solar noon**, for a west window every one is **after**. Open sky, no overhang.
- **Solar noon** is the transit time from `pvlib.solarposition.sun_rise_set_transit_spa` for that local date at that location, in UTC. The fixture's `solar_noon.approx_utc` is informative (tolerance ±120 s) for code without pvlib.
- **Tolerances:** 1 mm for coordinate round trips; 1e-9 for azimuths and unit vectors.
- Also in the file: `frame_examples` (§2.9 and §2.10 as data).

## 3. Light rules

These definitions bind the Light implementation (T11, T15, T27), its fake and every consumer. Numbers marked * are starting values from PLAN §18. Where a rule names a `DEFAULTS` field, the value is read from `plantnurse.config.DEFAULTS` (`config.md`); every other starred number lives in the owning package's constants module (`light` or `weather`).

### 3.1 Sub-steps and the sun

- An hourly value stamped t covers (t − 1 h, t]. It is split into 12 sub-steps of 5 minutes with midpoints t − 57.5 min, t − 52.5 min, …, t − 2.5 min.
- A sub-step belongs to the household-local date of its midpoint.
- Sun positions come from pvlib at each midpoint; light uses apparent elevation; the sun is up when apparent elevation > 0.
- **Solar noon** of a local date: the pvlib transit time (§2.13).

### 3.2 Beam reaching a point

Indoors, the beam reaches a point through a window when: the sun is up and in front of the window's wall (§2.5); the ray toward the sun passes through both the inner and the outer face (§2.3); its elevation is above the window's obstruction profile at its azimuth (`Window.obstruction.elevations_deg`, `services.md`; 24 sectors, `domain.md` §5); and it misses the overhang (`Window.overhang`: a horizontal opaque plane at `height_m` above the floor reaching `depth_m` outward from the wall line, over the window's width). Outdoors (§2.8): the ray is above the building mask, misses the slab, and either misses the railing or crosses it with transmittance > 0.

### 3.3 Daily light, sun hours, peak, exceedance

- **DLI** = Σ photon flux density × Δt / 10⁶ on the stated plane, mol/m²/day. The **level plane** is horizontal at canopy height (normal up); the **tilted plane** faces the dominant window (extra information only). DLI includes beam, sky, ground and room-reflected light, and is the mean over canopy samples.
- **Direct-sun hours** = Σ over sub-steps with sub-step DNI ≥ 120 W/m²* (`SUN_HOUR_DNI_WM2` in `plantnurse.light.integration.constants`; a change to any value there bumps `INTEGRATION_VERSION` and so `model_key()`) of (share of canopy samples the beam reaches) × 5 min. DNI is the renormalised sub-step value (T15), before the circumsolar share.
- **Peak** = the highest sub-step level-plane **beam** photon flux at the brightest canopy sample, µmol/m²/s. Beam only: no sky, ground or reflected light.
- **Exceedance hours** = hours per day in which that same beam value exceeds 300, 500 and 800 µmol/m²/s*. Always reported at all three thresholds: `above_300 ≥ above_500 ≥ above_800`.
- Monthly values: tables applied to every dated archive interval, totalled per day, then averaged per calendar month. The weather is never averaged first.

### 3.4 Light classes (level plane, mol/m²/day)*

Values from `DEFAULTS.light_class_thresholds` (survival and good growth) and `DEFAULTS.very_bright_factor` (3.0).

| `LightClass` | Survival minimum | Good-growth minimum | Very bright from (3 × good growth) |
|---|---|---|---|
| `low_light` | 0.5 | 1.5 | 4.5 |
| `medium` | 1 | 3 | 9 |
| `bright_indirect` | 2 | 5 | 15 |
| `some_direct_sun` | 4 | 8 | 24 |
| `full_sun` | 8 | 15 | 45 |

### 3.5 Bands and the verdict

- `light_band(dli, t)`: `too_dark` when dli < survival; `low` when survival ≤ dli < good growth; `good` when good growth ≤ dli < 3 × good growth; `very_bright` when dli ≥ 3 × good growth. Exactly at survival is `low`; exactly at good growth is `good`; exactly at 3 × good growth is `very_bright`.
- **Growing-season measure** of a monthly profile: the mean level-plane DLI of its six brightest months (largest `dli_level`; ties go to the lower month number).
- **Verdict** = `light_band(growing-season measure, thresholds of the class)`. Never the current month alone, never the tilted plane; the sun tolerance does not affect it. Scorch is a separate flag, never a fifth band.
- A month's own band (`light_band` of that month's `dli_level`) is shown in outlooks and heatmaps; it is not the verdict.

### 3.6 Scorch

- Threshold by `SunTolerance`*: `none` 300, `low` 500, `medium` 800 µmol/m²/s; `high` is never flagged.
- Judged on exceedance hours at that threshold (§3.3) from monthly profiles; "this month" and "last month" are household-local calendar months at the clock's now.
- The flag is set only when both hold:
  1. **Intensity:** this month's exceedance at the threshold ≥ 1.0 h/day*.
  2. **Step change**, one of:
     - **move:** the plant's placement changed within the last 21 days* and this month's exceedance at the threshold at the new geometry is greater than at the previous geometry (both from their monthly profiles);
     - **spring rise:** last month's exceedance at the threshold at the current geometry < 0.5 h/day*.
- Intensity alone or a step change alone never sets it. When both triggers hold, `move` is reported.
- **A candidate spot's scorch risk** (heatmaps): its exceedance at the threshold this month ≥ 1.0 h/day. (A move there is itself a step change.)
- **Spring-rise month** (outlooks): a month whose exceedance at the threshold ≥ 1.0 h/day while the month before is < 0.5 h/day.

### 3.7 Heatmap candidate spots

Indoor rooms only. Grid 0.25 m*, band 0.75 m*, heights 0.3, 0.8 and 1.2 m*.

- **Sill spots:** for each window, n = max(1, floor(width / 0.25)) spots at along-wall positions offset + (k + 0.5) · width / n, k = 0 … n − 1, 0.15 m* inside the inner face along the inward normal, at height sill + 0.2 m*. One height only.
- **Wall-band spots:** the centres (0.125 + 0.25·i, 0.125 + 0.25·j) with x < W and y < D whose distance to the nearest wall, min(x, W − x, y, D − y), is ≤ 0.75 m; each at the three heights.
- **Plant spots:** the floor position of each active plant placed in the room with a position; each at the three heights.
- Each spot names its window: a sill spot its own window; any other spot the window whose inner-face centre is nearest in plan (ties: lower window id). `window_distance_m` is the distance from that window's wall line along its inward normal. A room with no windows gives `None` for both.

## Protocol: Weather

Provided by the `weather` package (T20), bound with `container.provide(Weather, …)`. Consumers: bot (T13 plant card and weather line, T22 city step, T40 care-message weather line, T50 Help), engine (T30 evaluation state: heating season, dark months, outdoor summary), care (T34: outdoor alerts, cold draught, heating season, dark months), web (T33 dashboard weather line), Light (T27, same package).

```python
class Weather(Protocol):
    def attributions(self) -> tuple[str, str]: ...
    async def search(self, text: str) -> tuple[GeocodeCandidate, ...]: ...
    async def sync(self, *, force: bool = False) -> SyncResult: ...
    async def forecast(self, hours: int = 36) -> tuple[WeatherHour, ...]: ...
    async def measured(self, start: datetime, end: datetime) -> tuple[WeatherHour, ...]: ...
    async def summary(self, local_date: date) -> WeatherSummary: ...
    async def dark_months(self) -> tuple[int, ...]: ...
    async def heating_season(self) -> HeatingSeason: ...
    async def outdoor_alerts(self, plant_id: PlantId, min_temperature_c: float) -> tuple[OutdoorAlert, ...]: ...
```

```python
class GeocodeCandidate(BaseModel):
    city: str
    region: str | None
    country: str | None
    country_code: str | None        # ISO 3166-1 alpha-2 when the service gives one
    latitude: float                 # rounded to 0.01
    longitude: float                # rounded to 0.01
    elevation_m: float
    time_zone: str                  # IANA name

class SyncResult(BaseModel):
    location_id: LocationId | None  # None: no location set
    requested: bool                 # False: no request was made (no location, or the last sync is < 3 h old)
    hours_written: int
    synced_at: datetime | None

class WeatherHour(BaseModel):
    hour_end: datetime              # UTC; the value covers (hour_end - 1 h, hour_end]
    is_forecast: bool
    fetched_at: datetime
    temperature_c: float | None
    relative_humidity: float | None
    precipitation_mm: float | None
    cloud_cover: float | None
    wind_speed_ms: float | None
    wind_gusts_ms: float | None
    snow_depth_m: float | None
    direct_radiation: float | None          # horizontal beam, W/m²
    direct_normal_irradiance: float | None  # W/m²
    diffuse_radiation: float | None         # W/m²
    shortwave_radiation: float | None       # global horizontal, W/m²

class WeatherSummary(BaseModel):
    local_date: date
    condition: WeatherCondition
    mean_daytime_cloud_cover: float         # %
    max_temperature_c: float
    min_temperature_c: float
    precipitation_mm: float
    low_light_day: bool | None              # None: archive not complete
    global_light_ratio: float | None        # the day's global light / the archive's mean day for that month
    is_forecast: bool                       # any hour of the day is a forecast

class HeatingSeason(BaseModel):
    on: bool
    mean_temperature_c: float               # mean of the last 120 measured hours
    until: datetime                         # hour_end of the newest hour used

class OutdoorAlert(BaseModel):
    plant_id: PlantId
    kind: UrgentAlertKind                   # frost, heat or gust only
    urgent: bool
    first_hour_end: datetime                # first qualifying forecast hour
    local_date: date                        # household date of that hour's midpoint
    value: float                            # forecast minimum °C, maximum °C, or maximum gust m/s
    threshold: float                        # min_temperature_c + 2, 30.0, or 16.67
    key: str                                # "<kind>:<plant_id>:<local_date ISO>"
```

Rules (T20 implements; the conformance suite checks those marked †):

1. † `attributions()` returns exactly `(ATTRIBUTION_OPEN_METEO, ATTRIBUTION_COPERNICUS)` = ("Weather data by Open-Meteo.com", "Generated using Copernicus Climate Change Service information"), with or without a location. Surfaces show them verbatim; a surface may put a label before one (Help: "Weather history: " before the Copernicus text). The Mini App sun chart and heatmap screens show the Copernicus text.
2. † **Geocoding.** `search(text)` strips the text; empty or longer than 100 characters raises `ValidationFailed("text", …)`. It returns at most five candidates in the service's order, coordinates rounded to 0.01°, and `()` when nothing matches. It stores nothing and emits nothing; it works with no location set. The request carries the name, a count and a language only. The service failing after the client's retries raises `NotAvailable(service_unavailable)`. The confirmed candidate is stored by `Household.set_location(actor, candidate)` (`services.md`); "skip" stores nothing.
3. † **No location.** `forecast`, `measured`, `summary`, `dark_months`, `heating_season` and `outdoor_alerts` raise `NotAvailable(no_location)`. `sync` returns `SyncResult(location_id=None, requested=False, hours_written=0, synced_at=None)` and makes no request.
4. **Requests and the UTC rule.** Every Open-Meteo call uses `httpx.AsyncClient` against these endpoints: geocoding `https://geocoding-api.open-meteo.com/v1/search`, forecast `https://api.open-meteo.com/v1/forecast`, archive `https://archive-api.open-meteo.com/v1/archive`. Every forecast and archive request asks for UTC and Unix timestamps (Open-Meteo `timezone=GMT` and `timeformat=unixtime`, or the names its docs give); never `timezone=auto` or a zone name. Values are stored by UTC `hour_end`. A value stamped 12:00 UTC covers 11:00–12:00 UTC. Local dates are derived at the edges only.
5. † **Sync.** `sync()` makes no request when the last successful sync for the current location is less than 3 h* old minus `SYNC_SLACK` (30 s, so the next 3-hour job slot is never skipped because the last sync was stamped a few seconds into its slot; QA 2026-12-06) (returns `requested=False`), unless `force`. Otherwise one forecast request for the past 5 days and the next 3 days, hourly: `direct_radiation`, `direct_normal_irradiance`, `diffuse_radiation`, `shortwave_radiation`, cloud cover, temperature, relative humidity, precipitation, wind speed, wind gusts (m/s), snow depth. Rows are upserted by (location, `hour_end`); `is_forecast` is `hour_end > fetched_at`. In the same transaction it emits `weather_synced`. Then: heating season (rule 9; emits `heating_season_changed` when the flag differs from the last stored value, including the first determination for a location); rain inference (rule 11). The service failing after retries raises `NotAvailable(service_unavailable)`; nothing is written and nothing emitted.
6. † `forecast(hours)`: 1 ≤ hours ≤ 72, else `ValidationFailed("hours", …)`. Returns the stored forecast rows with `hour_end` in (now, now + hours], ascending, no duplicates, all `is_forecast`. `measured(start, end)`: start < end, else `ValidationFailed("start", …)`; returns rows with `is_forecast` false and `hour_end` in (start, end], ascending. A past hour that only ever had a forecast value is returned by neither. Forecasts, measured weather and inferences stay apart: no forecast creates any record.
7. † `summary(local_date)` needs every hour of that local date stored (measured or forecast), else `NotAvailable(not_computed)`. Daytime hours are those with at least one sub-step midpoint with the sun up (all hours when none). `condition` (`WeatherCondition`) from `mean_daytime_cloud_cover`: `clear` < 25, `partly_cloudy` < 70, `overcast` ≥ 70*. `low_light_day` = `global_light_ratio < 0.5`*, where the ratio is the day's Σ shortwave over the archive's mean daily Σ global radiation for that calendar month; both `None` until the archive is complete. Max, min and precipitation are over all hours of the date.
8. † `dark_months()`: the months, ascending, whose mean daily global radiation in the archive is under 40%* (`DEFAULTS.dark_month_fraction`) of the brightest month's. It never contains the brightest month. `NotAvailable(not_computed)` until the archive is complete. Callers then use `fallback_dark_months(latitude)` (October to March; April to September for a location south of the equator; October to March without a location) and label the result an estimate.
9. † `heating_season()`: `on` when the mean of the last 120 measured hourly temperatures (`DEFAULTS.heating_season_days` = 5 days; newest `hour_end` ≤ now) is below 12.0 °C* (`DEFAULTS.heating_season_mean_c`); exactly 12.0 is off. Fewer than 120 measured hours: `NotAvailable(not_computed)`.
10. † **Outdoor alerts** (side-effect free: reads stored forecast and geometry, writes and emits nothing). `outdoor_alerts(plant_id, min_temperature_c)` returns `()` for a plant that is not outdoor (inert until a plant is marked outdoor). For an outdoor plant it looks at forecast hours with `hour_end` in (now, now + 36 h]* (`DEFAULTS.frost_warn_within`); none stored raises `NotAvailable(not_computed)`. At most one alert per kind, for the first qualifying hour:
    - **frost:** some hour's temperature ≤ `min_temperature_c + 2.0`* (`DEFAULTS.frost_margin_c`); `value` = the minimum over the window;
    - **heat:** some hour with temperature ≥ 30.0 °C* (`DEFAULTS.heat_temp_c`), `direct_normal_irradiance` ≥ 600 W/m²* (`DEFAULTS.heat_dni_wm2`) and the beam reaching the plant (§3.2) at one or more of that hour's sub-step midpoints; a plant with no position is assumed reached;
    - **gust:** some hour with `wind_gusts_ms` ≥ 16.67* (`DEFAULTS.gust_kmh` = 60 km/h).
    - `urgent` when the first qualifying hour's `hour_end` ≤ now + 12 h* (`DEFAULTS.frost_urgent_within`; the same rule for heat and gust).
    - `key` = `"<kind>:<plant_id>:<local_date>"`; two calls on the same stored forecast return equal alerts.
    - The care package (T34) calls this on `weather_synced` with `SpeciesProfile.min_temperature_c` from `SpeciesKnowledge` (the generic profile when the plant has none), raises urgent ones through `UrgentAlerts.raise_alert` (idempotent by key) and emits `weather_alert`. Weather never raises alerts itself.
11. **Rain inference** (T20, inside `sync`, as the system actor). The active outdoor plants are read from `Inventory.plants()` (archived plants excluded; `Plant.outdoor`) at each sync; no list is kept from events. Inert while no active plant is outdoor: no event and no extra request. For each active outdoor plant with `rain_exposed`: measured precipitation ≥ 2 mm* (`DEFAULTS.rain_event_mm`) over the 24 hours ending at the newest measured hour creates one environment event through `Care.record_environment_event(SYSTEM, ...)` (kind `rain`, the amount, the period), dedupe key `rain:<plant_id>:<local date of the period end>`. A repeated dedupe key makes `record_environment_event` return `None` and write nothing (`services.md`), so a repeat sync creates none; it is never a reading, a watering or a care entry; a forecast never creates one.
12. **Snow and albedo** (package-internal input to Light): ground albedo 0.6 when snow depth ≥ 0.02 m*, else 0.2*, for recent and archive hours.
13. **Archive** (package-internal; job `weather.archive`): per location the three most recent complete UTC calendar years of hourly horizontal beam, DNI, diffuse and global radiation, temperature and snow depth, one request per year, every hour kept dated, resumable (a completed year is never fetched again). The **archive revision** is the newest complete year it holds (an `int`, the `archive_revision` column of `light_monthly`). From 15 January (household date), when a newer complete year exists, the job fetches it, drops the oldest year and emits `archive_revised` once.
14. **Sun positions** (package-internal): computed once per location, year, sub-step scheme and model version for every archive and forecast hour, stored in `sun_positions`; nothing recomputes them per plant.
15. A location change (set, replaced or cleared) resets the sync clock: the next `sync` requests for the new location; rows of the old location are kept until it is deleted (cascade).

## Protocol: Light

Provided by the `weather` package's `pipeline` sub-package (T27) on the pure light library (T11, T15), bound with `container.provide(Light, …)`. Consumers: bot (T13 plant card, T50 Light screen), engine (T30 evaluation state), care (T34 standing risks, best spot, look-ahead), render (T32 plant card, room map, sun chart), web (T33 plant detail, monthly light, heatmap; T24 none), e2e (T42, T52, T53). Verdict and risk queries take the light class and sun tolerance as arguments: callers get them from `SpeciesKnowledge`; Light never looks up a species.

```python
class Light(Protocol):
    def thresholds(self, light_class: LightClass) -> ClassThresholds: ...
    async def compute_light(self, local_date: date) -> LightRun: ...
    async def compute_yesterday(self) -> tuple[LightRun, ...]: ...
    async def light_verdict(self, plant_id: PlantId, light_class: LightClass, sun_tolerance: SunTolerance) -> LightVerdict: ...
    async def light_risk_basis(self, plant_id: PlantId, light_class: LightClass, sun_tolerance: SunTolerance) -> LightRiskBasis: ...
    async def monthly_profile(self, plant_id: PlantId) -> MonthlyProfile: ...
    async def recent_light(self, plant_id: PlantId, light_class: LightClass, days: int = 7) -> RecentLight: ...
    async def outlook(self, plant_id: PlantId, light_class: LightClass, sun_tolerance: SunTolerance) -> LightOutlook: ...
    async def compare_spots(self, plant_id: PlantId, light_class: LightClass, *, sun_tolerance: SunTolerance | None = None) -> SpotComparison: ...
    async def request_heatmap(self, room_id: RoomId) -> bool: ...
    async def heatmap(self, room_id: RoomId) -> HeatmapView: ...
    async def process_heatmap_queue(self) -> RoomId | None: ...
    async def suitable_spots(self, room_id: RoomId, light_class: LightClass, *, sun_tolerance: SunTolerance | None = None) -> SuitableSpots: ...
    async def evaluate_spot(self, room_id: RoomId, x: float, y: float, height_m: float, month: int, *, on: date | None = None) -> SpotLight: ...
    async def sun_path(self, local_date: date) -> SunPath: ...
```

```python
class ClassThresholds(BaseModel):
    light_class: LightClass
    survival_min: float             # mol/m²/day, level plane
    good_growth_min: float
    very_bright_from: float         # 3 × good_growth_min

class ExceedanceHours(BaseModel):
    above_300: float                # h/day, level-plane beam at the brightest canopy sample
    above_500: float
    above_800: float

class MonthLight(BaseModel):
    month: int                      # 1..12
    dli_level: float
    dli_tilted: float
    sun_hours: float
    exceedance: ExceedanceHours
    max_peak_umol: float

class MonthlyProfile(BaseModel):
    plant_id: PlantId
    months: tuple[MonthLight, ...]          # 12, months 1..12 in order
    brightest_months: tuple[int, ...]       # 6, ascending month numbers
    growing_season_dli: float               # mean dli_level of brightest_months
    growing_season_tilted_dli: float        # mean dli_tilted of the same months
    geometry_hash: str
    location_id: LocationId
    archive_revision: int
    archive_years: tuple[int, int]          # first, last
    model_key: str
    height_source: HeightSource             # default: label the canopy height an estimate
    computed_at: datetime

class DailyLight(BaseModel):
    plant_id: PlantId
    local_date: date
    dli_level: float
    dli_tilted: float
    beam: float                     # level-plane components, mol/m²/day
    sky: float
    ground: float
    reflected: float
    direct_sun_hours: float
    peak_umol: float
    exceedance: ExceedanceHours
    geometry_hashes: tuple[str, ...]  # every geometry used that day, in time order
    model_key: str

class RecentLight(BaseModel):
    plant_id: PlantId
    thresholds: ClassThresholds
    days: tuple[DailyLight, ...]      # ascending local_date
    mean_dli_level: float | None      # None when days is empty

class LightVerdict(BaseModel):
    plant_id: PlantId
    light_class: LightClass
    sun_tolerance: SunTolerance
    band: LightBand                   # on growing_season_dli
    thresholds: ClassThresholds
    growing_season_dli: float
    growing_season_tilted_dli: float  # extra information only
    growing_season_sun_hours: float   # mean sun_hours of the brightest months
    brightest_months: tuple[int, ...]
    current_month: int                # household-local month now
    current_month_dli: float
    current_month_tilted_dli: float
    current_month_sun_hours: float
    scorch_risk: bool
    scorch_trigger: ScorchTrigger | None      # move or spring_rise; None when scorch_risk is False
    scorch_threshold_umol: float | None       # None for SunTolerance.high
    current_exceedance_hours: float | None    # this month at that threshold; None for high
    height_source: HeightSource

class LightRiskBasis(BaseModel):
    plant_id: PlantId
    risks: tuple[StandingRiskKind, ...]       # a subset of (too_dark, scorch_risk), in that order
    growing_season_dli: float
    survival_min: float
    scorch_trigger: ScorchTrigger | None
    current_exceedance_hours: float | None

class OutlookMonth(BaseModel):
    year: int
    month: int
    dli_level: float
    month_band: LightBand             # light_band of this month's dli_level, not the verdict
    sun_hours: float
    spring_rise_scorch: bool          # §3.6; False for SunTolerance.high

class LightOutlook(BaseModel):
    plant_id: PlantId
    light_class: LightClass
    sun_tolerance: SunTolerance
    months: tuple[OutlookMonth, ...]  # 12, starting with the current local month

class LightRun(BaseModel):
    local_date: date
    written: tuple[PlantId, ...]      # values stored by this call
    skipped: tuple[PlantId, ...]      # already stored, no position that day, or hours missing

class SunSample(BaseModel):
    at_utc: datetime                  # sub-step midpoint
    azimuth_deg: float
    elevation_deg: float              # apparent

class SunPath(BaseModel):
    local_date: date
    sunrise_utc: datetime | None      # None in polar night or midnight sun
    sunset_utc: datetime | None
    solar_noon_utc: datetime          # pvlib transit
    max_elevation_deg: float
    samples: tuple[SunSample, ...]    # every sub-step midpoint of the local date with the sun up, ascending

class SpotLight(BaseModel):
    room_id: RoomId
    x: float
    y: float
    height_m: float
    month: int
    local_date: date                  # the day the timing fields describe
    solar_noon_utc: datetime
    first_sun_utc: datetime | None    # first sub-step midpoint that day at which the beam reaches the point (§3.2), weather ignored
    last_sun_utc: datetime | None
    beam_substeps: int                # number of such midpoints
    dli_level: float | None           # month mean from the archive; None until the archive is complete
    sun_hours: float | None           # month mean direct-sun hours (§3.3); None until the archive is complete

class SpotMonth(BaseModel):
    month: int
    dli_level: float
    sun_hours: float
    exceedance: ExceedanceHours

class HeatmapSpot(BaseModel):
    kind: HeatmapSpotKind             # sill, wall_band or plant (§3.7)
    x_m: float
    y_m: float
    height_m: float                   # canopy height above the floor
    window_id: WindowId | None
    window_facing: Compass8 | None
    window_distance_m: float | None
    plant_id: PlantId | None          # plant spots only
    months: tuple[SpotMonth, ...]     # 12, months 1..12

class HeatmapResult(BaseModel):
    room_id: RoomId
    key: str
    archive_revision: int
    model_key: str
    computed_at: datetime
    grid_m: float                     # 0.25
    heights_m: tuple[float, ...]      # (0.3, 0.8, 1.2)
    spots: tuple[HeatmapSpot, ...]    # sill spots by window id and position, then band spots, then plant spots

class HeatmapReady(BaseModel):
    state: Literal["ready"] = "ready"
    result: HeatmapResult

class HeatmapComputing(BaseModel):
    state: Literal["computing"] = "computing"
    previous: HeatmapResult | None    # latest complete result for an older key

class HeatmapNotAvailable(BaseModel):
    state: Literal["not_available"] = "not_available"
    reason: UnavailableReason         # no_location or not_computed

HeatmapView = Annotated[HeatmapReady | HeatmapComputing | HeatmapNotAvailable, Field(discriminator="state")]

class RatedSpot(BaseModel):
    room_id: RoomId
    spot: HeatmapSpot
    growing_season_dli: float         # mean of the spot's six brightest months
    band: LightBand                   # light_band(growing_season_dli)
    month_bands: tuple[LightBand, ...]  # 12, light_band of each month's dli_level
    current_month_dli: float
    suits: bool                       # band is good or very_bright
    scorch_risk: bool | None          # §3.6 candidate rule; None when no sun_tolerance was given

class SuitableSpots(BaseModel):
    room_id: RoomId
    thresholds: ClassThresholds
    spots: tuple[RatedSpot, ...]      # every candidate, growing_season_dli descending
    stale: bool                       # rated from an older key's result while a newer one is computed

class SpotComparison(BaseModel):
    plant_id: PlantId
    thresholds: ClassThresholds
    current_dli: float                # the plant's growing-season measure at its own position
    ranked: tuple[RatedSpot, ...]     # candidates of every indoor room with a result, growing_season_dli descending
    current_is_brightest: bool
    any_reaches_survival: bool
    any_reaches_good_growth: bool
    rooms_without_heatmap: tuple[RoomId, ...]
```

Rules (T27 implements on T11 and T15; the conformance suite checks those marked †):

1. † **Not available.** With no location, every method except `thresholds`, `heatmap`, `compute_light`, `compute_yesterday` and `process_heatmap_queue` raises `NotAvailable(no_location)`; `heatmap` returns `HeatmapNotAvailable(no_location)`; the two compute methods return runs with nothing written and compute nothing; `process_heatmap_queue` returns `None`. `thresholds` always answers.
2. † A plant with no placement, or whose current placement has no x and y, raises `NotAvailable(no_placement)` from every per-plant query. An unknown plant, room or window raises `NotFound`.
3. † `light_verdict`, `light_risk_basis`, `monthly_profile`, `outlook` and `compare_spots` raise `NotAvailable(not_computed)` while the location's archive is incomplete. Otherwise a missing or stale monthly profile is built on read (target under 2 s per plant*) and stored.
4. † `thresholds(c)` returns the §3.4 row exactly; `very_bright_from == 3 × good_growth_min`.
5. † **Monthly profile** (§3.3, §3.5): 12 entries for months 1..12; `brightest_months` are the six with the largest `dli_level` (ties: lower month); `growing_season_dli` is their mean. Every value ≥ 0; `sun_hours` ≤ 24; exceedance ordered as §3.3. Recomputed only when its key changes (plant geometry hash, location, archive revision, `model_key`).
6. † **Verdict.** `band == light_band(growing_season_dli, thresholds(light_class))`; `current_month_*` equal the profile's entry for the household-local month at now; `band` and every numeric field are the same for every `sun_tolerance`; scorch follows §3.6 (always `False` for `high`). Thresholds refer to the level plane; the tilted values are extra information.
7. † **Risk basis.** `too_dark ∈ risks` exactly when the verdict band is `too_dark`; `scorch_risk ∈ risks` exactly when the verdict's `scorch_risk` is true. Never judged on the current month alone, so winter never opens a low-light risk on a plant adequate over its growing season.
8. † `recent_light(plant_id, light_class, days)`: 1 ≤ days ≤ 31, else `ValidationFailed("days", …)`. The newest stored daily values with `local_date` ≤ yesterday, at most `days`, ascending. No stored day is not an error (`days=()`, `mean_dli_level=None`).
9. † `outlook`: 12 months starting at the current household-local month (year rolls over). Built from the monthly profile only; forecast weather never changes it.
10. † **Daily light.** `compute_light(local_date)` raises `ValidationFailed("local_date", …)` for today or a later date. For each plant that is not archived and has a positioned placement that day, and only when every hour of the date is stored as measured: it stores one `DailyLight`. A stored (plant, date) is never recomputed, also not after a move or a version change; a second call writes nothing. Each interval uses the placement in effect at that time (`Inventory.placement_at`): on the day of a move, intervals before it use the old geometry and those after it the new one, and `geometry_hashes` lists both. When it wrote anything it emits one `light_updated{plant_ids, local_date}`.
11. **Yesterday.** `compute_yesterday()` first calls `Weather.sync()` (not forced), then `compute_light` for each local date from 5 days ago through yesterday on which some active plant has no stored value, oldest first. It is the `light.yesterday` job.
12. **Caches.** Plant and room tables are keyed by geometry hash plus `MODEL_VERSION` and `CONSTANTS_VERSION`; daily values, profiles and heatmaps by `model_key()`. A plant move or canopy change rebuilds that plant's table and profile; a room or window change rebuilds the room table and every plant table and profile in that room; other changes rebuild nothing. Rebuilt profiles emit `light_updated{plant_ids, local_date=today}`. Tables of earlier placements are kept.
13. † **Heatmap state.** Heatmaps exist for indoor rooms only: `request_heatmap`, `heatmap` and `suitable_spots` on an outdoor room raise `ValidationFailed("room_id", …)`. The **current key** is the content hash of the room geometry hash, the positions of the room's plants that are not archived, the location, the archive revision and `model_key()`. `heatmap(room_id)` has no side effects and returns:
    - `HeatmapReady` when a complete result for the current key exists;
    - `HeatmapComputing(previous)` when a job for the current key is queued or running (also while it waits for the archive); `previous` is the latest complete result for an older key, or `None`;
    - `HeatmapNotAvailable(not_computed)` otherwise (nothing current, nothing queued, or the last job failed).
14. † `request_heatmap(room_id)` queues a job and returns `True` only when no complete result for the current key exists and no job for the room is queued or running; otherwise it does nothing and returns `False`. Two calls in a row queue one job.
15. **Heatmap triggers** (subscribers, T27): a room or window change, a placement change in the room, a plant in the room archived, restored or purged, a location change and `archive_revised` queue the room's job for its new key (indoor rooms only). For `plant_archived` and `plant_restored` the room is the plant's current placement room (`Inventory.plant`); for `plant_purged`, whose placements are already gone, the pipeline calls `request_heatmap` for every indoor room, which queues only the rooms whose current key changed. A trigger while that room's job runs sets `rerun_queued`: exactly one rerun, however many triggers. On its first run after process start, `light.heatmaps` queues every indoor room whose latest result's key is stale (version change). There is never more than one queued job per room.
16. † **Heatmap job.** `process_heatmap_queue()` takes the oldest queued room whose archive is complete, computes all twelve months in one vectorised pass over the §3.7 candidates (no per-spot tables; target under 5 s per room*), stores the result and returns the room ID; `None` when nothing is runnable. It never runs on a request path. A failure marks the row failed. Each spot's months carry DLI, sun hours and exceedance hours (§3.3). When a job completes, older complete rows of that room are deleted except the newest earlier one, kept as the stale-result fallback (QA 2026-12-06).
17. † **Suitable spots.** From the room's current result, else (`stale=True`) the latest older one; with neither: `NotAvailable(computing)` when a job is queued or running, else `NotAvailable(not_computed)`. Every `RatedSpot` satisfies `band == light_band(growing_season_dli)`, `month_bands[m-1] == light_band(months[m-1].dli_level)` and `suits == band in (good, very_bright)`; spots are in descending `growing_season_dli` (ties: the result's spot order). The frontend computes no rule: it shows these fields.
18. † **Compare spots.** Candidates are the rated spots of every indoor room with a result (current or stale); rooms without one are listed in `rooms_without_heatmap` and get `request_heatmap` (the only side effect of a query). An outdoor plant raises `NotAvailable(outdoor)`: spot comparison is for indoor plants (surfaces say "Spot comparison is for indoor plants."). `current_dli` is the plant's own growing-season measure. `current_is_brightest` when no candidate's `growing_season_dli` exceeds `current_dli × 1.10`*. `any_reaches_survival` / `any_reaches_good_growth` cover the candidates and the current spot. With no candidate reaching survival, callers say that nothing in the home is enough; Light never invents a spot.
19. † **Evaluate spot.** `month` in 1..12, else `ValidationFailed("month", …)`; the point must lie in the room (`validate_position`; fields `x`, `y`, `height_m`). The day described is `on` when given (its month must equal `month`, else `ValidationFailed("on", …)`), otherwise the 21st of `month` in the current household-local year. Timing fields use geometry and sun positions only, so they are available before the archive. Relations: `first_sun_utc ≤ last_sun_utc` when set; both `None` exactly when `beam_substeps == 0`. Works in outdoor rooms (§2.8). One point is computed on request (target under 1 s*).
20. † **Sun path.** `samples` are the sub-step midpoints of the local date with the sun up, ascending; every `elevation_deg > 0`; `max_elevation_deg` ≥ every sample; `sunrise_utc < solar_noon_utc < sunset_utc` when both are set. Polar night: no samples, no exception, no NaN.
21. **Outdoor plants** get profiles, verdicts and daily light for their outdoor point (§2.8); they have no heatmap and no spot comparison (rule 18).
22. **Archived plants:** queries answer from stored data; nothing new is computed for them.
23. Every number Light returns is an estimate; surfaces label it so ("Light values are estimates"; `height_source == default` adds "Height not entered (estimate)").

## Jobs

Registered by the `weather` package with `container.jobs.add` (schedule kinds: `app.md` §3; the runner and the "after" rule: `engine.md`). Times are household-local. All starting values*.

| Job | Registered by | Schedule | After | Does |
|---|---|---|---|---|
| `weather.sync` | T20 | `Interval(10800)` (every 3 h) | — | `Weather.sync()` |
| `weather.archive` | T20 | `EveryTick` | — | Fetches missing or rolled-forward archive years and their sun positions; does nothing (no request) when the archive is complete and current; after a failed request waits 15 min* before the next attempt |
| `light.yesterday` | T27 | `Daily(time(5, 30))` | `weather.sync` | `Light.compute_yesterday()` |
| `light.heatmaps` | T27 | `EveryTick` | — | `Light.process_heatmap_queue()`: at most one room per run |

Morning order (`app.md` §3): `weather.sync` → `light.yesterday` → `care.risks` → `engine.evaluate` (after `light.yesterday` and `care.risks`, at the `evaluation_time` setting) → `engine.plan`. Engine rules decide what happens when `light.yesterday` is late or absent.

## Events

Names and payloads are fixed in `events.md`; listed here as the `weather` package needs them. Every event is written in the same transaction as its change; every subscriber tolerates a repeat.

**Emitted**

| Event | By | When | Payload | Consumers |
|---|---|---|---|---|
| `weather_synced` | T20 | each successful `sync` that made a request | `location_id`, `synced_at`, `forecast_until` (newest forecast `hour_end`) | care (T34: outdoor alerts, cold draught) |
| `heating_season_changed` | T20 | the flag differs from the last stored value (first determination included) | `on` | care (T34) |
| `archive_revised` | T20 | an archive revision completes (first fill or roll-forward) | `location_id`, `revision` (newest year), `first_year`, `last_year` | weather.pipeline (T27) |
| `light_updated` | T27 | daily values written (rule 10) or a profile rebuilt (rule 12) | `plant_ids`, `local_date` | care (T34) |

**Subscribed**

| Event | Subscriber | Effect |
|---|---|---|
| `location_changed` (`location_id`, None when cleared) | T20; T27 | reset the sync clock and start the archive for the new location; queue heatmaps of every indoor room |
| `room_created`, `room_changed` (`room_id`) | T27 | rebuild the room table and its plants' tables and profiles; queue the room's heatmap |
| `placement_changed` (`plant_id`, `room_id`, `previous_room_id`, `outdoor`) | T27 | rebuild that plant's table and profile; queue the heatmaps of `room_id` and, when it differs, of `previous_room_id` (indoor rooms only) |
| `plant_archived`, `plant_restored` (`plant_id`) | T27 | stop or resume computing for it; queue the heatmap of its room (indoor rooms only; rule 15) |
| `plant_purged` (`plant_id`) | T27 | drop the plant from in-process state; queue the heatmap of every indoor room whose current key changed (rule 15); its rows go by cascade and no `weather` `package_state` key names a plant |
| `archive_revised` | T27 | rebuild profiles on next read; queue heatmaps |

## Package-internal (not protocols)

No other package imports these; none has a fake or a conformance suite.

- `light/` (T11) and `light/integration/` (T15): the pure library (frame use, solar position wrapper, visibility, glazing, view factors, tables, `point_irradiance`, sub-step radiation, photon conversion, daily and monthly helpers, verdict and scorch functions, `evaluate_points`, `build_month_bins`, `model_key()` in `light.integration.constants`, built from `MODEL_VERSION`, `CONSTANTS_VERSION` and `INTEGRATION_VERSION`; each version sits beside its constants with its own pinned test). Imported by `weather` only. Physics constants (photon conversion, glazing, IAM, reflectances, maintenance factor, albedo) live in their constants modules (PLAN §18) and are not part of this contract.
- `weather/store.py` (T20): reader functions over `weather_hourly`, `weather_archive_hourly` and `sun_positions`, the archive revision, and `hourly_inputs(location, start, end)` (per UTC hour: horizontal beam, DHI, albedo). Only `weather.pipeline` calls them.
- `weather.pipeline` (T27) internals: table caches, `forecast_light(local_date)` (today and tomorrow from forecast hours; stores nothing).
- `Weather.sync`, `Light.compute_light`, `compute_yesterday` and `process_heatmap_queue` are on the protocols for the jobs and tests; no other package calls them.
- `package_state` keys of `weather` (`domain.md` §8): `heating_season` (last flag and mean, per location), `last_sync` (location ID and time of the last successful sync), `archive_retry_after` (UTC instant after a failed archive request).
- The archive revision stored in `light_monthly.archive_revision` and inside the `heatmaps.key` is the newest complete UTC year the location's archive holds (an `int`; the archive always holds that year and the two before it).

## Conformance

Suites `WeatherConformance` and `LightConformance` in `tests/contracts/light_weather.py` (T04), fakes `FakeWeather` and `FakeLight` in `tests/fakes/light_weather.py`. They check relations through the protocol only and never assume a fake's scripted values. `Subject.arrange` provides these hooks (a fake wiring scripts; a real wiring uses recorded Open-Meteo responses and the real services):

```python
class WeatherArrange(Protocol):
    async def set_location(self, latitude: float, longitude: float, elevation_m: float, time_zone: str) -> None: ...
    async def clear_location(self) -> None: ...
    def geocoder(self, candidates: Sequence[GeocodeCandidate] | None) -> None: ...   # None: the service is unavailable
    async def hours(self, hours: Sequence[WeatherHour]) -> None: ...  # these hours become stored (real: served responses + sync(force=True))
    async def archive_ready(self) -> None: ...
    async def outdoor_plant(self, *, rain_exposed: bool = False) -> PlantId: ...
    async def indoor_plant(self) -> PlantId: ...

class LightArrange(Protocol):
    # room() and plant() create without delivering their creation events, so a fresh room has no queued heatmap;
    # move() and change_room() deliver theirs (rule 15). The subscribers are tested by the owning task.
    async def set_location(self, latitude: float, longitude: float, elevation_m: float, time_zone: str) -> None: ...
    async def clear_location(self) -> None: ...
    async def room(self, room: RoomFrame, windows: Sequence[WindowFrame], *, kind: RoomKind = RoomKind.indoor) -> RoomId: ...
    async def plant(self, room_id: RoomId, x_m: float | None, y_m: float | None, canopy_height_m: float,
                    canopy_width_m: float = 0.3, *, monthly_dli: Sequence[float] | None = None) -> PlantId: ...
        # monthly_dli: 12 values; a fake scripts them exactly, a real wiring stores them as the plant's profile at its current key
    async def move(self, plant_id: PlantId, x_m: float, y_m: float, canopy_height_m: float) -> None: ...
    async def change_room(self, room_id: RoomId, room: RoomFrame, windows: Sequence[WindowFrame]) -> None: ...
    async def weather_ready(self) -> None: ...   # archive complete and the last 5 days measured
```

**WeatherConformance** checks the Weather rules marked †, including:

1. `attributions()` equals the two texts exactly, with and without a location.
2. `search`: at most five candidates; each latitude and longitude equals itself rounded to 0.01; an empty text raises `ValidationFailed("text")`; zero matches give `()`; an unavailable geocoder raises `NotAvailable(service_unavailable)`; the location is unchanged afterwards.
3. With no location: every query raises `NotAvailable(no_location)` and `sync()` returns `requested=False`.
4. Two `sync()` calls within 3 h: the second returns `requested=False`; with `force=True` it returns `requested=True`.
5. `forecast(h)`: every row `is_forecast`, `hour_end` in (now, now + h], strictly ascending; `measured(a, b)`: no row `is_forecast`, `hour_end` in (a, b], strictly ascending; `forecast(0)` and `forecast(73)` raise `ValidationFailed("hours")`.
6. `heating_season().on == (mean_temperature_c < 12.0)`; arranged hours with a 120-hour mean of 11.9 give `on`, 12.0 give off.
7. `dark_months()`: distinct, ascending, within 1..12, never all twelve.
8. `summary(d).condition` agrees with `mean_daytime_cloud_cover` by the 25 / 70 rule; `low_light_day == (global_light_ratio < 0.5)` when both are set.
9. `outdoor_alerts`: `()` for an indoor plant; for an outdoor plant, a frost alert exists exactly when some hour of `forecast(36)` has temperature ≤ min + 2, and it is `urgent` exactly when the first such hour ends within 12 h; a gust alert exists exactly when some hour has gusts ≥ 16.67; a heat alert implies an hour with temperature ≥ 30 and DNI ≥ 600; keys follow the format and two calls return equal tuples; arranged values 7.0 °C against a minimum of 5 alert and 7.1 do not.

**LightConformance** checks the Light rules marked †, including:

1. `thresholds(c)` for every class equals §3.4.
2. For an arranged plant (any light): `band == light_band(growing_season_dli, thresholds)`, `growing_season_dli` equals the mean of the six largest `dli_level` of `monthly_profile` (relative 1e-9), `brightest_months` are those months, `current_month_dli` equals the profile's entry for the clock's local month.
3. `light_band` boundaries for every class: exactly survival → `low`, exactly good growth → `good`, exactly 3 × good growth → `very_bright`, 3.1 × good growth → `very_bright`, just below survival → `too_dark`.
4. A plant arranged adequate over its six brightest months but below survival in December (`monthly_dli`), with the clock in December: band is not `too_dark` and `too_dark ∉ light_risk_basis(...).risks`.
5. Band and numbers do not change with `sun_tolerance`; `scorch_risk` is `False` for `high`; `scorch_trigger is None` exactly when `scorch_risk` is false; `risks` mirror band and scorch (rule 7).
6. No location → `NotAvailable(no_location)` (and `HeatmapNotAvailable(no_location)`); a plant without position → `NotAvailable(no_placement)`; `compare_spots` for an outdoor plant → `NotAvailable(outdoor)`; unknown IDs → `NotFound`.
7. **East/west fixture:** for each case and each window of `room_frame_east_west.json`, arranged alone in its room at the fixture location: `evaluate_spot(room, receiver x, y, z, 3, on=2026-03-20)` has `beam_substeps ≥ min_lit_substeps`; an east window has `last_sun_utc < solar_noon_utc`, a west window `first_sun_utc > solar_noon_utc`; and `sun_path(2026-03-20).solar_noon_utc == evaluate_spot(...).solar_noon_utc`. The suite reads the file from `docs/contracts/fixtures/` and fails naming the path when it is missing.
8. `compute_light(d)` twice: the second call's `written` is empty; `compute_light(today)` raises `ValidationFailed("local_date")`.
9. Heatmaps: with no result, `request_heatmap` returns `True` then `False` and `heatmap` is `HeatmapComputing`; after `process_heatmap_queue()` returns the room, `heatmap` is `HeatmapReady` and `request_heatmap` returns `False`; after the room changes, `heatmap` is `HeatmapComputing` with the old result as `previous`; an outdoor room raises `ValidationFailed("room_id")`.
10. `suitable_spots` and `compare_spots` satisfy rules 17 and 18 (band, month bands, suits, order, `current_is_brightest` and the two "reaches" flags recomputed from the returned numbers).
11. `sun_path` relations (rule 20); at 78° N on 21 December: no samples, no exception.
12. `monthly_profile` shape and orderings (rule 5); `outlook` has 12 months starting at the clock's local month with `month_band == light_band(dli_level)`.

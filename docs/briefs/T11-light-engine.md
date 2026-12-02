# T11 — Light geometry

Track: light · Agent: dev-sun · Order: 1 · Needs merged: foundation · Builds against fakes of: —

## Goal

The geometric core of the light model: the room frame, windows with their reveals, direct visibility, glazing, the sky and ground each point sees through each window, the light reflected around the room, the two receiving planes, the per-plant and per-room tables, and the outdoor point. Everything here is a pure function over plain data: no database, no network, no clock, no `datetime.now()`. Time integration, conversion to daily light and verdicts are T15, which runs after you in the same package; storage and scheduling are T20 and T27.

If this brief proves too large for one session, the Lead splits it along this line: (a) frame, visibility, glazing, tables; (b) view factors, room reflection, outdoor point.

## You own

- `src/plantnurse/light/` and every file in it, including `light/__init__.py` and `light/constants.py`, **except** the sub-package `light/integration/`, which belongs to T15. Do not create that folder.
- `tests/light/` and every file in it, including `tests/light/__init__.py` (if the test layout uses one), `tests/light/conftest.py` and `tests/light/fixtures/`, **except** `tests/light/integration/`, which belongs to T15.

## Read first

- `CLAUDE.md`.
- `docs/contracts/domain.md`: room, window, plant position, outdoor spot and light DTOs; the glazing, wall-reflectance and railing presets.
- `docs/contracts/light-weather.md`: the room frame with a worked example per wall, the window-offset convention, and the shared east/west fixture and where it lives.
- `docs/contracts/app.md`: the `register(container)` rule.
- pvlib 0.16 documentation for `solarposition.get_solarposition`, `irradiance.get_extra_radiation` and `iam.physical`.

Where a contract and this brief differ, the contract wins; say so in your report.

## Build

### 1. Room frame (fixed convention)

- A room is a rectangle of width W (along +x), depth D (along +y) and height H. The origin is the floor corner where walls C and D meet, so the floor spans x ∈ [0, W], y ∈ [0, D], and z is up.
- The room's **rotation** r is the compass azimuth of its +y axis. The +x axis is +y turned 90° clockwise seen from above, so a room with rotation 0 has +y north and +x east. Azimuth is compass degrees clockwise from north everywhere.
- Walls are named by outward normal: **A** at y = D (normal +y, azimuth r), **B** at x = W (+x, r + 90°), **C** at y = 0 (−y, r + 180°), **D** at x = 0 (−x, r + 270°), all modulo 360.
- Room-local to East-North-Up: E = x·cos r + y·sin r, N = −x·sin r + y·cos r, U = z. Inverse: x = E·cos r − N·sin r, y = E·sin r + N·cos r.
- Sun vector in ENU: (sin az·cos el, cos az·cos el, sin el). In the room frame: (sin(az − r)·cos el, cos(az − r)·cos el, sin el).
- **Window offset convention.** A window's `offset` is the distance along its wall from the wall's start corner to the window's near edge, and the window extends from `offset` to `offset + width`:
  - walls A and C: measured along +x from x = 0, so the window spans x ∈ [offset, offset + width];
  - walls B and D: measured along +y from y = 0, so the window spans y ∈ [offset, offset + width].
  - Vertically every opening spans z ∈ [sill, sill + height].
  - A window must fit its wall: 0 ≤ offset, offset + width ≤ the wall's length, sill + height ≤ H; anything else is rejected with a typed error.
  - Example: a 4 m × 5 m room; a 1.2 m window on wall A with offset 1.0 spans x 1.0–2.2 at y = 5; the same window on wall B spans y 1.0–2.2 at x = 4.
- Worked examples, each a test:

  | Rotation | A faces | B faces | C faces | D faces | Room +x in ENU | Room +y in ENU |
  |---|---|---|---|---|---|---|
  | 0° | 0° (N) | 90° (E) | 180° (S) | 270° (W) | (1, 0) east | (0, 1) north |
  | 30° | 30° | 120° | 210° | 300° | (0.866, −0.5) | (0.5, 0.866) |
  | 90° | 90° (E) | 180° (S) | 270° (W) | 0° (N) | (0, −1) south | (1, 0) east |
  | 270° | 270° (W) | 0° (N) | 90° (E) | 180° (S) | (0, 1) north | (−1, 0) west |

- Image and screen coordinates run downward; this package never uses them. Renderers and the Mini App map through this frame.

### 2. Solar position and sub-steps

- A thin wrapper over pvlib: for UTC timestamps at a latitude, longitude and elevation, return azimuth, **apparent (refracted) elevation**, true elevation, and the extraterrestrial normal irradiance E0n for the date. Light calculations use apparent elevation; the closed-form test uses true elevation.
- The sub-step scheme, shared by every later task: an hourly value stamped t covers (t − 1 h, t]; it is split into 12 sub-steps of 5 minutes whose midpoints are t − 57.5 min, t − 52.5 min, …, t − 2.5 min. `substep_times(hour_end)` returns them, and `sun_positions_for_hours(location, hour_ends)` returns the positions at every midpoint as arrays. T20 stores these once per location.

### 3. Windows, reveal and direct visibility

- A window is a rectangular opening with an **inner** edge (the room-side face, on the wall line) and an **outer** edge (the same rectangle moved outward along the wall normal by the reveal depth; default 0.2 m).
- A ray from a receiving point toward the sun is **direct-visible** through a window if the sun is in front of the wall (positive component along the outward normal), the ray passes through both the inner and the outer rectangle (so the reveal shades oblique sun), its elevation is above the obstruction profile at its azimuth, and it misses the overhang.
- **Obstruction profile:** an obstruction elevation angle per compass sector, as defined in `domain.md`. A direction at or below it is blocked for beam and sky.
- **Overhang:** a horizontal slab at height h_o above the floor, projecting d_o outward from the outer wall face, wider than the window. A ray leaving the outer opening at height z, with elevation el and azimuth Δaz from the wall normal, is blocked when (h_o − z)·cos(Δaz) / tan(el) < d_o.
- Return, per window: visible or not, and the incidence angle on the glass. Also `opening_lit_fraction(window, direction)`: the fraction of the inner opening's area through which a parallel beam in that direction also passes the outer opening.

### 4. Glazing

- The preset gives **visible-light transmittance at normal incidence** τ_n: single 0.88, double 0.78, low-e double 0.70, triple 0.62. An unglazed opening has τ_n = 1, no incidence modifier and glazed fraction 1.
- Beam transmittance = τ_n × IAM(θ) × glazed fraction × maintenance factor. IAM for one pane is `pvlib.iam.physical(θ, n=1.526, K=4, L=0.002)`; a preset with N panes uses IAM^N (single 1, double and low-e double 2, triple 3). IAM(90°) = 0.
- Diffuse transmittance = 0.9 × τ_n × glazed fraction × maintenance factor.
- Glazed fraction (the share of the opening that is glass) 0.75; maintenance factor 0.9.

### 5. Sky and ground seen through a window

- Sample each window's inner opening on a grid of at least 20 × 20 cells. For a receiving point with plane normal n, a cell contributes dA·cos θ_w·cos θ_r / (π·r²), where θ_w is the angle between the ray and the window normal and θ_r the angle to n. Cells behind the plane (cos θ_r ≤ 0) and rays that do not pass the outer opening contribute nothing.
- A ray continuing outward above the obstruction profile and clear of the overhang sees **sky**; otherwise it sees **ground** (an obstruction counts as ground).
- **Sky factor** and **ground factor** = the two sums × diffuse transmittance. They are dimensionless. Irradiance from them: sky factor × isotropic sky horizontal irradiance; ground factor × π × ground radiance. T15 supplies those radiances.

### 6. Light reflected around the room (additive term)

- One room-average term per moment, the same at every point in the room and on both planes, added to what a point receives directly. A spot with no view of the glass still receives it.
- Split-flux formula: E_reflected = (Φ_beam·R_fw + Φ_sky·R_fw + Φ_ground·R_cw) / (S·(1 − R̄)).
  - Φ_beam: transmitted sunbeam flux entering through all windows = beam normal irradiance × Σ over windows of (opening area × lit fraction × cos(incidence) × beam transmittance), after obstruction and overhang.
  - Φ_sky and Φ_ground: transmitted sky and ground flux through all windows, from each window's own view of sky and of ground through its reveal, × diffuse transmittance. An unobstructed vertical opening with no reveal sees half its hemisphere as sky and half as ground.
  - R_fw: area-weighted reflectance of the floor and the wall area below the mean window mid-height (it receives the downward sun and sky light). R_cw: the ceiling and the wall area above it (it receives the upward ground light).
  - S: total interior surface (floor, ceiling, walls, window openings). R̄: area-weighted mean reflectance of all of it.
- Reflectances: walls by preset (light 0.6, medium 0.4, dark 0.2); ceiling 0.7; floor 0.3; window openings 0.1 (starting value).

### 7. Receiving planes and canopy samples

- A plant is a floor position, a canopy height above the floor and a canopy width. Two planes are always computed:
  - the **level plane** at canopy height (normal up); species thresholds refer to this plane;
  - the **tilted plane**: normal from the canopy centre to the centroid of the dominant window's inner opening (the window with the largest sky-plus-ground factor on the level plane), with the vertical component clamped to ≥ 0 and renormalised. Extra information only.
- Canopy samples: width under 0.3 m, one point at the centre; under 0.6 m, three points (centre and ±width/3 along the dominant window's wall); 0.6 m or more, five points (centre and ±width/3 along both room axes). All at canopy height.

### 8. Tables

- **Per plant:** for each canopy sample, a direct table over sun azimuth 0–359° and elevation 0–90° in 1° cells, holding Σ over windows of visibility × beam transmittance at the cell centre, stored compactly (float16 or quantised to 1/255, under 1 MB per plant); sky and ground factors per sample and plane; the tilted-plane normal.
- **Per room:** over the same grid, the entering beam area Σ(area × lit fraction × cos incidence × beam transmittance) in m² per unit beam normal irradiance; the entering sky and ground areas in m²; the split-flux coefficients (R_fw, R_cw, S, R̄).
- **Instantaneous evaluation:** `point_irradiance(plant_table, room_table, sample, plane, sun_direction, beam_normal, sky_horizontal, ground_radiance)` returns direct, sky, ground and room-reflected parts. It is linear in the three radiation inputs, so T15 can feed W/m² or photon flux. Irradiance from the direct table = beam_normal × table value × max(0, cos to the plane normal).
- **Keys:** a geometry hash (SHA-256 of canonical JSON: sorted keys, lengths rounded to 1 mm, angles to 0.01°) together with `MODEL_VERSION` and `CONSTANTS_VERSION` from `light/constants.py`. The plant hash covers its position, canopy and its room's geometry; the room hash covers the room and all its windows. A formula change bumps `MODEL_VERSION`; a change to any value in `light/constants.py` bumps `CONSTANTS_VERSION`, and a test pins a hash of those values so a forgotten bump fails.
- Identical inputs give byte-identical serialised tables.

### 9. Outdoor point

- An outdoor plant is a point at canopy height with a **horizon mask** (obstruction elevation per compass sector; 90° for the building behind it), an optional **slab** above (height above the canopy, depth outward from the building wall, the wall's azimuth and the point's distance from the wall), and an optional **front railing** parallel to the wall (distance from the wall, top height relative to the canopy, transmittance). Rays crossing the railing below its top are multiplied by its transmittance. Side railings and side walls are expressed through the horizon mask. There is no room-reflection term and no glazing.
- Sky and ground factors come from hemisphere quadrature at 1° or finer, weighted by the cosine to the plane. The same direct and instantaneous evaluation as indoors applies.
- **From the three chat answers** (which way the spot faces, whether there is a slab or balcony above, what the railing is) build the inputs with these starting values in `light/constants.py`:

  | Answer | Inputs |
  |---|---|
  | Faces direction f (eight compass points, N = 0°, NE = 45° …) | Building wall with outward normal f. Horizon mask 90° for every sector more than 90° from f (behind the wall), 0° elsewhere. Point 0.8 m from the wall, canopy 0.5 m above the balcony floor. |
  | Slab above: yes | Slab underside 2.5 m above the balcony floor (2.0 m above the canopy), 1.5 m deep from the wall. |
  | Slab above: no | No slab. |
  | Railing: solid | Front railing 1.5 m from the wall, top 1.0 m above the floor (0.5 m above the canopy), transmittance 0. |
  | Railing: glass | Same position, transmittance 0.8. |
  | Railing: open | Same position, transmittance 0.75. |
  | No railing | No railing. |

  The Mini App room editor may later replace any of these with measured values; the builder takes overrides field by field.

### 10. Package surface

`light/__init__.py` exports the public functions and DTO builders of this task and a `register(container)`. The package has no jobs or subscribers of its own; `register` calls `light.integration.register(container)` when that sub-package exists, using the sub-module discovery described in `app.md`, and otherwise does nothing. Nothing else in this task imports `light.integration`.

## Acceptance criteria

Every criterion has a test in `tests/light/`, outside `tests/light/integration/`. No network.

1. The four worked examples in Build 1 pass for wall azimuths and both axis vectors within 1e-9; the window-offset example places the window at the stated coordinates on walls A and B; a window that does not fit its wall is rejected.
2. Sub-steps: an hour stamped 12:00 UTC yields 12 midpoints from 11:02:30 to 11:57:30 UTC.
3. East/west fixture: the shared fixture the Chief writes at `docs/contracts/fixtures/room_frame_east_west.json` passes. It holds cases such as: at 50° N on 20 March, rotation 0, an unobstructed window on wall B (east), every sub-step midpoint at which the beam reaches the receiver is before solar noon; on wall D (west), every one is after; the same with rotation 90° and the window on wall A. The test reads that file; if it is missing, the test fails with a message naming the path, and you report it. Never build a copy.
4. Solar noon true elevation matches 90° − |latitude − declination| within 0.2° at 0°, 35° N and 60° N on both solstices.
5. Direct-beam counterexample: window 1.0–2.0 m above the floor, receiver at 0.5 m, sun square to the window at 45°, reveal 0 and again 0.2 m: at 0.2 m into the room the ray reaches the wall at 0.7 m and is blocked; at 1.0 m into the room it crosses the inner face at 1.5 m and is lit.
6. Reveal: a 1.0 m wide opening in a 0.30 m reveal with the sun 60° off the normal in plan leaves 1 − 0.30 × tan 60° = 0.48 m lit, within 0.005 m. With 20° elevation and a 1.0 m tall opening the lit area fraction is 0.480 × (1 − 0.30 × tan 20° / cos 60°) = 0.375, within 0.005.
7. Two plants at one floor position 1.5 m back from a window with sill 0.9 m, height 1.2 m and a 0.2 m reveal, sun square to the window at 30°: canopy at 0.4 m is lit, canopy at 1.6 m is not.
8. Overhang isolated: window 1.2 m tall, reveal 0.2 m, overhang 0.6 m deep at the window head, receiver 0.3 m inside at sill height, sun square to the window. At 60° the ray crosses the outer face 0.5 × tan 60° = 0.866 m above the sill (inside the opening), then needs (1.2 − 0.866) / tan 60° = 0.193 m of horizontal travel to reach the head, less than 0.6 m: blocked by the overhang, and lit when the overhang is removed. At 15° it crosses the outer face 0.134 m above the sill and needs (1.2 − 0.134) / tan 15° = 3.98 m, more than 0.6 m: lit.
9. A fully blocked obstruction profile gives zero direct and zero sky factor; the ground factor is reported separately and is non-zero on the tilted plane.
10. Sampled view factor against the closed form within 1%, transmittance forced to 1, no reveal, no obstruction, receiver level with the window's bottom edge:
    - plane parallel to the window, facing it, normal through a window corner: F = (1/2π)·[X/√(1+X²)·atan(Y/√(1+X²)) + Y/√(1+Y²)·atan(X/√(1+Y²))], X = a/c, Y = b/c; a = b = c = 1 m gives F = 0.1385;
    - level plane at distance c from the wall in front of a window corner, window a wide and b tall above the receiver: F = (1/2π)·[atan(a/c) − c/√(b²+c²)·atan(a/√(b²+c²))]; a = b = c = 1 m gives F = 0.0557.
11. Diffuse monotonicity: on the level plane, a receiver at or above sill height and below the head, moving straight back along the window's centre line from 0.02 m to 4 m in 0.1 m steps, never gains sky-plus-ground factor, with a reveal of 0 and of 0.2 m.
12. Below-sill counterexample: a 1.0 m wide, 1.2 m tall window whose sill is 0.5 m above the receiver, no reveal, receiver on the centre line: the factor at 0.5 m from the wall is at least 10 times the factor at 0.02 m (the closed form gives about 12.8).
13. Beside-the-window counterexample: the same window, receiver level with the sill but 0.5 m to the side of the window's edge (outside its width): the factor at 1.0 m from the wall is at least 5 times the factor at 0.02 m (the closed form gives about 12).
14. Glazing: double glazing gives beam transmittance 0.5265 at normal incidence and diffuse 0.4739, within 1e-4; IAM falls monotonically to 0 at 90°.
15. Room reflection: in a 4 × 5 × 2.6 m room with a sunlit south window, a receiver with zero view of any window gets a strictly positive value from `point_irradiance`, equal to the split-flux term within 1e-6; with the window removed it is zero; changing the wall preset from dark to light increases it.
16. Outdoor: an unobstructed point's level-plane irradiance from `point_irradiance` with beam normal B_n and sky horizontal D equals B_n·sin(el) + D within 1% at elevations 10°, 30° and 60°. A solid railing whose top is 0.5 m above the canopy and 1.0 m in front blocks a 20° sun in front; the horizon mask blocks a sun behind the building.
17. The answer mapping in Build 9 produces exactly the tabled inputs for "faces SW, slab yes, railing glass" and for "faces N, slab no, no railing", and a field override replaces only that field.
18. Every direct-table cell for a two-window fixture matches a brute-force ray test at the cell centre within the stored precision.
19. Identical geometry gives a byte-identical serialised table; changing any geometry field changes the hash; changing `MODEL_VERSION` or `CONSTANTS_VERSION` changes the table key without changing the geometry hash. Changing any value in `light/constants.py` without bumping `CONSTANTS_VERSION` fails the pinned-hash test.
19a. Canopy sampling: canopy widths 0.29, 0.30, 0.59 and 0.60 m give 1, 3, 3 and 5 sample points.
20. Building one plant's table with five canopy samples and two windows takes under 1 second on one core, and one room's table under 1 second (state measured times).
21. `register(container)` exists, registers nothing of its own, and calls `light.integration.register` only when that sub-package exists (tested with and without a stub). `make check-scope PKG=light` passes.

## Out of scope

Hourly data, the sky split, photon conversion, daily and monthly light, sun hours, peak, verdicts, scorch and the vectorised many-point evaluation (T15); fetching, storing and scheduling (T20, T27); rendering. Grow lights, curtains and lux calibration are not modelled.

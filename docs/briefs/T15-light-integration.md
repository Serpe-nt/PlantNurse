# T15 — Light integration

Track: light · Agent: dev-sun · Order: 2 (together with T20) · Needs merged: T11 · Builds against fakes of: —

## Goal

Turn hourly radiation and the geometry from T11 (already merged in `light/`) into the light a plant receives over time: sub-step radiation from Open-Meteo's hourly means, photon conversion, daily and monthly light, direct-sun hours, peak, verdicts and the scorch flag, and a vectorised evaluation of many points at once for heatmaps. Everything here is a pure function over plain data: no database, no network, no clock. Storage and scheduling belong to T20 and T27.

## You own

- `src/plantnurse/light/integration/` and every file in it, including `light/integration/__init__.py` and `light/integration/constants.py`.
- `tests/light/integration/` and every file in it, including `tests/light/integration/__init__.py` (if the test layout uses one), `tests/light/integration/conftest.py` and `tests/light/integration/fixtures/`.

Every other file under `light/` and `tests/light/` belongs to T11; import from it, never edit it. If you need a change there, put it under "Requests" in your report.

## Read first

- `CLAUDE.md`.
- `docs/contracts/domain.md`: the light-class, direct-sun-tolerance and light-verdict enums, and the daily and monthly light DTOs.
- `docs/contracts/light-weather.md`: the room frame, the light DTOs and the verdict queries (they take the light class and sun tolerance as arguments).
- The public API of `light/` (T11): sub-step times and sun positions, `point_irradiance`, the plant and room tables, visibility functions, `MODEL_VERSION` and `CONSTANTS_VERSION`.

The room frame (from T11, for reference): a room's rotation is the compass azimuth of its +y axis; +x is +y turned 90° clockwise seen from above; walls A (+y, rotation), B (+x, rotation + 90°), C (−y, rotation + 180°), D (−x, rotation + 270°). Azimuth is compass degrees clockwise from north.

## Build

### 1. Constants and versions

`light/integration/constants.py` holds, each with a one-line note and marked as a starting value: photon conversion 2.0 µmol/J for beam and 2.35 µmol/J for diffuse; sun hour at DNI ≥ 120 W/m²; anisotropy cut-off 5°; exceedance thresholds 300, 500 and 800 µmol/m²/s; the light-class table; "very bright" factor 3; the scorch rules; and `INTEGRATION_VERSION`. `model_key()` returns T11's `MODEL_VERSION`, `CONSTANTS_VERSION` and `INTEGRATION_VERSION` joined in one string; T27 uses it in every cache key for daily, monthly and heatmap results.

### 2. Hourly data to sub-steps

- Input per hour: the UTC end of the hour, horizontal beam B (Open-Meteo `direct_radiation`), diffuse horizontal DHI, and ground albedo for the hour (T20 sets 0.2, or 0.6 with snow). Each value is the mean over the hour before its timestamp.
- Use T11's 12 sub-steps of 5 minutes and the apparent elevation at each midpoint. Let S = mean over the 12 sub-steps of max(sin el, 0). If B ≤ 0 or S = 0, DNI = 0. Otherwise DNI = B / S for every sub-step with the sun up, **capped at E0n**; the beam energy removed by the cap is added to that hour's DHI. This conserves the hour's horizontal beam energy, including sunrise and sunset hours. DHI is spread evenly over the 12 sub-steps.

### 3. Anisotropic sky split

- Anisotropy index A = DNI / E0n, clamped to [0, 1]. **Below 5° apparent elevation, A = 0**, because the division below blows up near the horizon.
- Effective beam normal irradiance = DNI + A·DHI / sin(el). The remaining sky is uniform with horizontal irradiance (1 − A)·DHI.
- On an unobstructed horizontal plane the parts add back to exactly DNI·sin(el) + DHI.

### 4. Photon conversion

Convert at the input, before any geometry, then feed T11's linear `point_irradiance`:

- beam normal photon flux = 2.0·DNI + 2.35·A·DHI / sin(el) (the circumsolar share keeps the diffuse constant);
- isotropic sky horizontal photon flux = 2.35·(1 − A)·DHI;
- ground radiance = albedo × (2.0·DNI·sin(el) + 2.35·DHI) / π.

Everything after this is in µmol/m²/s. Daily light (DLI) = Σ photon flux × Δt / 10⁶ in mol/m²/day.

### 5. Daily light

- Each sub-step belongs to the household's local date of its midpoint (the time-zone name is an input). A daylight-saving day has 23 or 25 hours.
- **Direct-sun hours:** Σ over sub-steps with DNI ≥ 120 W/m² of (fraction of canopy samples the beam reaches) × 5 minutes.
- **Peak:** the highest sub-step **beam** photon flux density on the level plane (the direct component only, without sky, ground or room-reflected light) at the brightest canopy sample. Used only for scorch.
- **Exceedance hours:** hours per day in which that level-plane beam value at the brightest sample exceeds 300, 500 and 800 µmol/m²/s; all three are returned, so the result does not depend on the species.
- The function takes a list of (interval, plant table, room table) so the caller can switch geometry mid-day at a move. Output per local date: DLI on the level and tilted planes (mean over canopy samples), the components (beam, sky, ground, room-reflected), direct-sun hours, peak, exceedance hours, the geometry hashes used and `model_key()`.

### 6. Monthly helper

Given dated intervals, apply the tables to each interval, total each day, then average the daily totals by calendar month. The weather is never averaged before the tables are applied. Output per month: mean level and tilted DLI, mean direct-sun hours, mean exceedance hours at each threshold, and the highest peak.

### 7. Light classes and verdicts (mapped in code)

- Thresholds in mol/m²/day on the level plane (starting values):

  | Class | Survival minimum | Good-growth minimum |
  |---|---|---|
  | Low light | 0.5 | 1.5 |
  | Medium | 1 | 3 |
  | Bright indirect | 2 | 5 |
  | Some direct sun | 4 | 8 |
  | Full sun | 8 | 15 |

- The **growing-season measure** is the mean level-plane DLI of the six brightest months of a plant's monthly profile at its current spot.
- Verdict from that measure, using the enum in `domain.md`: **too dark** below survival; **low** from survival up to good growth; **good** from good growth up to 3 × good growth; **very bright** at or above 3 × good growth. Return the band, the measure, both thresholds, the current-month value, the tilted-plane value and a machine-readable reason. No prose.

### 8. Scorch flag

- A separate flag, never a verdict band. It is judged on the beam component on the level plane at the brightest canopy sample (the exceedance hours of item 5). Threshold by direct-sun tolerance (enum in `domain.md`): none 300 µmol/m²/s, low 500, medium 800, full never flagged.
- The flag needs both (a) at least 1.0 exceedance hour per day above the species' threshold, as a mean over the days or month given, and (b) a recent step change: a move within the last 21 days to a spot with more exceedance hours at that threshold than the previous spot, or a spring rise. A spring rise is at least 1.0 exceedance hour a day at the species' threshold this month after under 0.5 h last month. Intensity alone, or a step change alone, never sets it.

### 9. Spot comparison

A pure function that ranks candidate spots by growing-season measure and says whether any reaches the class's survival and good-growth minima, so callers can say "this is the brightest spot you have" in the dark months, or that nothing in the home is enough.

### 10. Vectorised many-point evaluation

- `evaluate_points(room, points, month_bins)` evaluates many points at once with NumPy, reusing T11's visibility and diffuse functions in vector form, without building per-point tables.
- `month_bins` holds, for each month: sun directions binned to 1° with each bin's summed beam photon energy and sun-hour weight (sub-steps with DNI ≥ 120 W/m²); the month's summed isotropic sky and ground photon energy; and the number of days. `build_month_bins(hours, sun_positions)` builds it from dated archive hours using items 2–4, adding each sub-step's energy to the bin of its own sun direction, so the pairing between sunny moments and sun directions is kept.
- Returns, per point and month, mean level-plane DLI (including the room-reflected term) and mean direct-sun hours.

## Acceptance criteria

Every criterion has a test in `tests/light/integration/`. Fixtures are synthetic or computed with pvlib offline; no network.

1. Renormalisation: for a sunrise hour, a midday hour and a sunset hour, sub-step DNI × sin(el) averaged over the hour equals the input B within 0.1%. In a capped case, DNI equals E0n and exactly the removed energy appears in DHI.
2. Sky split: with DNI 800, DHI 100, E0n 1361 and elevation 40°, effective beam is 891.4 W/m² and isotropic DHI 41.2 W/m² (±0.1); on an unobstructed horizontal plane they sum to 614.2 W/m² (±0.1). At 4° elevation A = 0 and nothing is divided by sin(el).
3. Hour alignment: an hour stamped 12:00 UTC is integrated over 11:00–12:00 UTC.
4. A daylight-saving change date in Europe/Berlin yields one daily value from 23 hours (29 March 2026) and one from 25 hours (25 October 2026), with no gap or duplicate.
5. Sun hours: a lit sub-step with DNI 121 W/m² counts 5 minutes, with DNI 119 counts 0, and with 2 of 5 canopy samples lit counts 2 minutes.
6. South versus north sill at 50° N, computed without a reveal: room rotation 0, window 1.2 m wide and 1.4 m tall, sill 0.9 m, receiver centred 0.1 m inside at 1.0 m, pvlib Ineichen clear sky with Linke turbidity 3.0. The window on wall C (south) gives more than 6 direct-sun hours on 21 June; on wall A (north) it gives 0 on 21 December. With a 0.2 m reveal the south case gives fewer hours than without.
7. Southern hemisphere: the same fixture at 50° S gives more than 6 hours through the north window on 21 December and 0 through the south window on 21 June.
8. First and last minute of sun on a sill: the first and last lit sub-step from the table pipeline lie within one sub-step (5 minutes) of a brute-force ray test at 1-minute steps without tables.
9. The table pipeline reproduces a brute-force calculation of the same clear day within 3% for daily DLI.
10. Two-date averaging: the same clock hour on two dates, 600 W/m² of beam on one date only, a window that passes half the beam on date 1 and none on date 2. The monthly helper gives a mean of 150 W/m² at the plant when the sun is on date 1 and 0 when it is on date 2. Averaging the weather first (300 outdoors) with the mean transmission (0.25) gives 75 in both cases; a test shows the helper does not.
11. An unobstructed outdoor point on the level plane recovers Σ(2.0·B + 2.35·DHI)·Δt over a clear day within 1%.
12. Polar night at 78° N on 21 December gives DLI 0, 0 sun hours, no exception and no NaN; midnight sun at 78° N on 21 June has the sun up in all 288 sub-steps and a finite, positive DLI.
13. A move at 12:00 local: a daily value computed with the old tables before noon and the new tables after equals the sum of the two half-day computations and lists both geometry hashes.
14. Verdict boundaries for every class: exactly at survival gives low; exactly at good growth gives good; exactly at 3 × good growth gives very bright; just below survival gives too dark.
15. The verdict follows the six brightest months: a fixture with an adequate summer and a December far below survival returns good, and still reports the December value.
16. The verdict uses the level plane: a level value below survival with a tilted value above good growth returns too dark.
16a. Peak and exceedance use the beam alone: a fixture sub-step with 250 µmol/m²/s of level-plane beam and 100 of sky and reflected light at the brightest sample gives a peak of 250 and no hour above 300.
17. Scorch: 2 exceedance hours a day without a step change gives no flag; a step change with 0.5 hours gives no flag; 2 hours within 21 days of a move to a spot with more exceedance hours gives the flag; a spring rise (1.5 hours this month, 0.2 last month) gives the flag; a "full" tolerance never flags.
18. Spot comparison ranks three fixture spots correctly and reports that none reaches survival when that is so.
19. Vectorised evaluation of a 4 × 5 m room with two windows (the 0.25 m grid points within 0.75 m of the walls at heights 0.3, 0.8 and 1.2 m, plus 10 sill points with the canopy 0.2 m above the sill), for twelve months of bins from a three-year fixture, takes under 4 seconds on one core (state the time). For a point that is also a plant position, its monthly DLI agrees with the per-plant table pipeline within 3% in every month.
20. Changing any value in `light/integration/constants.py` without bumping `INTEGRATION_VERSION` fails a test that pins a hash of the constants, so a forgotten bump is caught.
21. `light/integration/__init__.py` exports a `register(container)` that registers nothing; T11's `light.register` discovers and calls it (asserted with a fake container). `make check-scope PKG=light` passes.

## Out of scope

Geometry, glazing, tables and the outdoor point (T11); fetching, storing and scheduling, the albedo rule for snow, choosing candidate spots (T20, T27); rendering; anything about watering.

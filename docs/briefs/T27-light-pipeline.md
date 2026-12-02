# T27 — Light pipeline

Track: light · Agent: dev-sun · Order: 3 · Needs merged: T15, T20 · Builds against fakes of: inventory

## Goal

Turn stored weather (T20) and the light model (T11 geometry, T15 integration) into what the rest of the bot asks about light: cached tables, stored daily light with dated placement, monthly profiles, verdicts and the light basis for standing risks, a twelve-month outlook, and room heatmaps built as a background job. This task implements the **Light** protocol; T20 implements the separate Weather protocol.

## You own

- `src/plantnurse/weather/pipeline/` and every file in it, including `weather/pipeline/__init__.py`.
- `tests/weather/pipeline/` and every file in it, including `tests/weather/pipeline/__init__.py` (if the test layout uses one), `tests/weather/pipeline/conftest.py` and `tests/weather/pipeline/fixtures/`.

Everything else under `weather/` belongs to T20 and everything under `light/` to T11 and T15: import their public functions, never edit them. Tables: you are the only code that reads or writes `light_tables`, `room_light_tables`, `light_daily`, `light_monthly` and `heatmaps` (columns fixed in `domain.md`). Read weather and sun positions only through T20's `weather/store.py` readers and `hourly_inputs`. Read plants, rooms, windows, outdoor spots and dated placements through the Inventory protocol. If you need a column that does not exist, keep the data in `package_state` through the state API and say so in your report.

## Read first

- `CLAUDE.md`.
- `docs/contracts/light-weather.md`: the room frame, the Light protocol and DTOs (verdict and risk queries take the light class and sun tolerance as arguments), the "not available" result.
- `docs/contracts/domain.md`: your tables, the light enums.
- `docs/contracts/services.md`: Inventory (rooms, windows, plants, outdoor spots, dated placements).
- `docs/contracts/events.md`: placement, plant geometry, room, window, location and archive-revision events.
- `docs/contracts/app.md`: `register(container)`, sub-module discovery, and the job registry on the container.
- The public APIs of `light/` (T11), `light/integration/` (T15) and `weather/` (T20).

## Build

### 1. Table caches

- Plant tables in `light_tables`, room tables in `room_light_tables`, keyed by T11's geometry hash plus `MODEL_VERSION` and `CONSTANTS_VERSION`. Daily values, monthly profiles and heatmaps use T15's `model_key()`.
- Events: a plant move or a canopy change rebuilds that plant's table. A change to a room or any of its windows rebuilds the room table and every plant table in that room, and queues that room's heatmap. A change to any other field rebuilds nothing.
- A version change makes every key stale; stale tables, monthly profiles and heatmaps are rebuilt on the next read or job. Tables for earlier placements are kept, because the day of a move is computed with both.

### 2. Daily light with dated placement

- `compute_light(local_date)` for every active plant, from T20's hourly inputs and sun positions and T15's daily function. Each sub-step belongs to the household local date of its midpoint (23 or 25 hours on a daylight-saving day).
- Each interval uses the placement in effect at that time: on the day of a move, intervals before the move use the old geometry and intervals after it the new one.
- A past day already stored is never recomputed after a move or a version change; each stored value keeps the geometry hashes and `model_key()` it was computed with. Rerunning a date that is already stored does nothing.
- `forecast_light(local_date)` does the same for today and tomorrow from forecast hours and stores nothing.
- Expose "light for yesterday" so the engine's morning order (weather sync, light for yesterday, evaluation at 06:00) can call it.

### 3. Monthly profiles

Per plant, T15's monthly helper over every dated archive interval: twelve months of level and tilted DLI, direct-sun hours, exceedance hours and peak, stored in `light_monthly`. Key: plant geometry hash, location, archive revision, `model_key()`. Recomputed only when the key changes.

### 4. Verdicts and the light basis for standing risks

- The species profile lives in the AI package; callers pass the light class and direct-sun tolerance, and this code never looks them up.
- `light_verdict(plant, light_class, sun_tolerance)`: T15's verdict (too dark, low, good, very bright) on the growing-season measure, the mean level-plane DLI of the six brightest months, plus both thresholds, the current-month value, the tilted value and the scorch flag. Thresholds are on the level plane; the tilted value is extra information.
- Scorch inputs for T15: the current month's exceedance hours at the species' threshold; a step change if the plant moved within the last 21 days to a spot with more exceedance hours at that threshold than the old spot (both from monthly profiles), or a spring rise (at least 1.0 h this month after under 0.5 h last month).
- `light_risk_basis(plant, light_class, sun_tolerance)` is what the plant-health rules open standing risks on: "growing-season light below survival" when the growing-season measure is below survival, and "scorch risk" when the flag is set. Neither ever uses the current month alone, so winter does not open a low-light risk on a plant that is adequate over the growing season.
- `compare_spots(plant, light_class)`: the plant's spot against the room's heatmap candidates via T15's spot comparison, so in the dark months the bot can say "this is the brightest spot you have", or that nothing in the home is enough.
- Per plant: light for the last seven stored days against a given class's thresholds.

### 5. Light outlook

Per plant and per heatmap spot, for each of the next twelve months: the expected verdict band for a given class, the mean direct-sun hours, and whether that month is a spring-rise scorch month for a given tolerance. Built from monthly profiles; forecast weather never changes it.

### 6. Heatmaps as a background job per room

- One job per room computes all twelve months in one pass: T15's `build_month_bins` from the archive and sun positions, then one `evaluate_points` call. It never runs on a request path.
- Candidate spots: sill points every 0.25 m along each window's inner sill, 0.15 m in from the inner face, canopy 0.2 m above the sill; wall-band points at the centres of a 0.25 m grid within 0.75 m of any wall; and each existing plant's floor position. Band and plant points at three fixed heights: 0.3, 0.8 and 1.2 m.
- Key: room geometry hash, location, archive revision, `model_key()`. Triggers: a room or window change, a location change, an archive revision, a version change. A trigger while the job runs queues exactly one rerun.
- `request_heatmap(room)` queues the room's job only if no current result exists (none for the current key) and no job for that room is running or queued; otherwise it does nothing. There is never more than one queued rerun per room.
- A read returns the latest complete heatmap with a "computing" flag while a newer one is being built, or "computing" alone if none exists. "Spots that suit this plant" takes a light class.
- Target: under five seconds per room end to end.

### 7. Not available

With no location set, every query here returns the typed "not available" result and nothing is computed.

### 8. Registration

`weather/pipeline/__init__.py` exports `register(container)`, which binds the Light implementation, subscribes to the events in item 1, the location and the archive-revision events, and registers the per-room heatmap job and "light for yesterday" on the container's job registry. T20's `weather.register` discovers and calls it.

## Acceptance criteria

All tests run with sockets blocked, on T20's stored data built from recorded fixtures.

1. Moving a plant rebuilds exactly one plant table; renaming it rebuilds none; resizing a window in a room with two plants rebuilds the room table and both plant tables and queues one heatmap job.
2. Changing `MODEL_VERSION` or `INTEGRATION_VERSION` makes the next read rebuild tables, monthly profiles and heatmaps as their keys require, and leaves stored daily values unchanged.
3. A plant moved at 12:00 local time: morning intervals use the old geometry hash and afternoon intervals the new one; the stored value lists both hashes; yesterday's stored value is unchanged. Rerunning the date writes nothing.
4. On 29 March 2026 in Europe/Berlin the stored daily value is built from 23 hours.
5. On an archive fixture where sunny dates and beam-reaching dates do not coincide, the monthly profile matches a hand-computed value within 1% and differs from averaging the weather first. It is recomputed after a geometry, location, archive-revision or version change and not otherwise (call count asserted).
6. A plant whose six brightest months average above survival but whose December is below it: in December, `light_risk_basis` reports no low-light basis and `light_verdict` is not too dark; a plant whose six-month measure is below survival reports it.
7. Scorch: a move 10 days ago to a spot with more exceedance hours, with at least 1.0 h a day above the threshold, sets the flag; the same exceedance with no move and no spring rise does not.
8. A snowy archive day raises the tilted-plane DLI of a fixture plant whose tilted plane sees ground through the window, compared with the same day without snow.
9. Heatmap: the candidate rule produces exactly the expected spots for a 2 × 2 m test room with one window; all twelve months come from one `evaluate_points` call; a read during computation returns the previous result flagged "computing"; a trigger during a run queues one rerun. A 4 × 5 m room with two windows and a three-year archive fixture finishes in under five seconds end to end (state the measured time).
10. The outlook for a south-facing plant at 50° N marks the month of the spring rise for a "none" tolerance, and a changed forecast leaves the outlook unchanged.
11. With no location, every query returns "not available".
11a. `request_heatmap(room)` called twice for a room with no current result queues exactly one job; called for a room with a current result it queues none.
12. The Light conformance suite from `tests/contracts/` passes against the real implementation, wired from `tests/weather/pipeline/`.
13. `register(container)` binds Light, subscribes to the events and registers both jobs (asserted with a fake container and job registry).
14. `make check-scope PKG=weather` passes.

## Out of scope

Fetching weather, the archive, sun positions, rain events and alerts (T20); the light calculations themselves (T11, T15); opening standing risks (T34); drawing charts (T32).

# T20 — Weather

Track: light · Agent: dev-sun · Order: 2 (together with T15) · Needs merged: T11 · Builds against fakes of: household, inventory, care

## Goal

Place the home on the map and keep weather current: an Open-Meteo client that always asks in UTC, geocoding with candidates and "skip", the three-hourly sync, snow and ground albedo, the dated three-year archive, sun positions computed once per location, inferred rain events, outdoor alerts, the heating-season flag, dark months, a weather summary and the attribution texts. This task implements the **Weather** protocol (including geocoding). The **Light** protocol is built by T27 afterwards in the same package.

## You own

- `src/plantnurse/weather/` and every file in it, including `weather/__init__.py`, **except** the sub-package `weather/pipeline/`, which belongs to T27. Do not create that folder.
- `tests/weather/` and every file in it, including `tests/weather/__init__.py` (if the test layout uses one), `tests/weather/conftest.py` and recorded HTTP fixtures under `tests/weather/fixtures/`, **except** `tests/weather/pipeline/`, which belongs to T27.

Tables: you are the only code that reads or writes `weather_hourly`, `weather_archive_hourly` and `sun_positions` (columns fixed in `domain.md`). Expose plain reader functions for them in `weather/store.py` so T27 never writes SQL against them. You read the location and time zone through the Household protocol and plants through Inventory, and write environment events only through Care. If you need a column that does not exist, keep the data in `package_state` through the state API and say so in your report.

## Read first

- `CLAUDE.md`.
- `docs/contracts/light-weather.md`: the Weather protocol (including geocoding) and its DTOs, the "not available" result, the attribution texts.
- `docs/contracts/domain.md`: your tables, alert and environment-event DTOs.
- `docs/contracts/services.md`: Household (location, time zone), Inventory (plants, outdoor flag, rain exposure, outdoor spot), Care (environment events), and the Actor rule (you act as the system actor).
- `docs/contracts/events.md`: location and outdoor-flag events; every consumer tolerates a repeat.
- `docs/contracts/app.md`: `register(container)`, sub-module discovery, and the job registry on the container.
- `docs/contracts/config.md`.
- The public API of `light/` (T11): sub-step times, `sun_positions_for_hours`, the outdoor point and its visibility function.
- Open-Meteo's current documentation for the forecast, historical-weather (archive) and geocoding APIs. Confirm endpoint URLs, parameter names and variable names there; the plan did not verify the archive and geocoding details.

## Build

### 1. Client

An httpx client for Open-Meteo: 10 s connect and 30 s read timeouts, at most 3 retries with exponential backoff on timeouts and 5xx, a generic client name with no contact details, no API key. Requests carry coordinates, dates and variable names only.

### 2. The UTC rule

- Every forecast, archive and recent-past request asks for UTC with Unix timestamps (Open-Meteo's `timezone=GMT` and `timeformat=unixtime`, or whatever the docs name them). Never `timezone=auto` and never the household zone.
- Why: Open-Meteo applies one fixed UTC offset to a whole request and ignores daylight-saving changes inside it, so a local-time request is an hour off for about half the year. That moves the sun by about 15° and swaps morning and afternoon light on east and west windows.
- Store UTC. Convert to the household time zone only at the edges: local dates and display DTOs.
- Each hourly value is the mean over the hour before its timestamp; store it as the interval (t − 1 h, t].

### 3. Geocoding

- `search(text)` returns up to five candidates (name, region, country, latitude, longitude, elevation, time zone). Nothing is stored before the user confirms one; the bot stores the confirmed candidate through the Household service.
- Only city-level coordinates are kept: the candidate's city-centre coordinates, rounded to 0.01°.
- "Skip" is valid. With no location, every weather and light query returns the typed "not available" result, nothing is fetched and nothing fails.

### 4. Sync

- Every three hours, and on demand before the morning evaluation: the recent past (2 days) and the forecast (3 days), hourly: horizontal beam radiation (`direct_radiation`), direct normal irradiance, diffuse radiation, global (shortwave) radiation, cloud cover, temperature, relative humidity, precipitation, wind speed, wind gusts and snow depth. Wind in m/s.
- Upsert by UTC hour. Each row records when it was fetched and whether its hour had ended at fetch time (measured) or not (forecast).
- A sync within three hours of the last successful one makes no request unless forced.

### 5. Snow and ground albedo

Ground albedo per hour is 0.6 when snow depth is at least 0.02 m and 0.2 otherwise, for recent and archive hours alike. `hourly_inputs(location, start, end)` returns, per UTC hour, horizontal beam, DHI and albedo: the input T15's integration expects.

### 6. Archive

- Once per location, fetch the three most recent complete calendar years (UTC) of hourly horizontal beam, direct normal, diffuse and global radiation, temperature and snow depth into `weather_archive_hourly`, one year per request.
- Keep every hour dated. Never average by month or by hour of day: that loses the pairing between sunny dates and the dates the sunbeam reaches a spot.
- Resumable: a completed year is never fetched again.
- The archive revision is the location plus its first and last year. On the first sync after 15 January, if a newer complete year exists, fetch it, drop the oldest year and change the revision. Emit the archive-revision event from `events.md` when a revision completes.

### 7. Sun positions, computed once per location and shared

For each location, compute T11's sub-step sun positions (12 per hour: azimuth, apparent elevation, E0n) for every archive and forecast hour, once, and store them compactly per location and year in `sun_positions`, keyed by location, sub-step scheme and T11's `MODEL_VERSION`. Every later light calculation and heatmap reads these; nothing recomputes solar positions per plant.

### 8. Rain: inferred events and the forecast rule

- Three kinds of information stay apart, in separate fields and tables: forecasts, inferences from measured weather, and readings a person took.
- For each active outdoor plant whose pot is marked as exposed to rain: measured precipitation of at least 2 mm over the last 24 hours creates one inferred environment event through the Care service, as the system actor, with the amount and hours covered. At most one per plant per local date; a repeat sync creates none. It is never a soil reading, never a watering and never a care entry; the engine uses it to postpone watering advice and ask for a check.
- A forecast creates no record. A revised forecast changes what forecast queries return and nothing else.

### 9. Outdoor alerts

Pure functions returning alert DTOs with a dedupe key (plant, kind, local date of the event). Species temperature limits are passed in by the caller. Thresholds:

- **Frost:** the forecast minimum within 36 hours is at or below the species minimum + 2 °C. Urgent when the first hour at or below that value is within 12 hours.
- **Heat:** an hour within 36 hours with temperature ≥ 30 °C in which DNI ≥ 600 W/m² and the beam reaches the plant (T11's outdoor-point visibility at that hour's sun positions).
- **Gusts:** gusts ≥ 16.67 m/s (60 km/h) within 36 hours.

Rain events and alerts are inert until at least one active plant is marked outdoor: no alert, no environment event, no extra request.

### 10. Heating season, dark months, summary

- Heating-season flag: the mean of the last 120 measured hourly outdoor temperatures is below 12 °C.
- `dark_months(location)`: months whose mean outdoor daily global light in the archive is under 40% of the brightest month's.
- One-line weather summary for a local date: a condition word from mean daytime cloud cover (clear under 25%, partly cloudy under 70%, overcast from 70%), the maximum temperature, and "low-light day" when the day's global light is under 50% of the archive mean for that month.

### 11. Attribution

`attributions()` returns exactly two texts for the Help screen: "Weather data by Open-Meteo.com" and "Generated using Copernicus Climate Change Service information".

### 12. Registration

`weather/__init__.py` exports `register(container)`, which binds the Weather implementation, subscribes to the location and outdoor-flag events, and registers on the container's job registry the three-hourly sync and the archive fetch and resume. It then calls `weather.pipeline.register(container)` when that sub-package exists, using the sub-module discovery in `app.md`, and otherwise does nothing more. Expose `sync_now()` so the engine's morning order (weather sync, then light for yesterday, then evaluation at 06:00) can call it first.

## Acceptance criteria

All tests run with sockets blocked, from recorded fixtures shaped like Open-Meteo's documented responses.

1. Every recorded request asks for UTC and Unix timestamps; a test fails if any request carries `timezone=auto` or a zone name.
2. A household in Europe/Berlin across 29 March 2026: stored hours are consecutive UTC hours with no gap or duplicate, and that local date has 23 hours; 25 October 2026 has 25.
3. A value stamped 12:00 UTC is stored as the interval 11:00–12:00 UTC.
4. The sync request names all eleven variables in Build 4; a second sync within three hours makes no request.
5. An hour with 0.05 m snow depth gets albedo 0.6, one with 0.019 m gets 0.2, and `hourly_inputs` returns them.
6. Geocoding an ambiguous name returns at least two candidates and stores nothing; the confirmed candidate's coordinates are rounded to 0.01°. With the city step skipped, every query returns "not available" and no request is made.
7. The archive holds three complete years of dated hourly rows, one request per year. After a simulated failure in year two, the resume fetches years two and three only. A roll-forward after 15 January changes the revision and emits the event once.
8. Sun positions are computed once per location and year: a spy on T11's solar function sees one call per location-year across repeated reads.
9. Rain: 3 mm measured on an exposed outdoor pot creates exactly one environment event through the Care fake, as the system actor; a repeat sync creates none; 1.5 mm creates none; a sheltered pot creates none; no soil reading or care entry is ever written (asserted on the fake). A 10 mm rain forecast that later disappears leaves no record anywhere.
10. Frost, with a species minimum of 5 °C: a forecast minimum of 7.0 °C within 36 h alerts and 7.1 °C does not; the cold hour at 11 h is urgent, at 13 h not urgent, at 37 h no alert. Heat: 30.0 °C with DNI 600 and the beam reaching the plant alerts; 29.9 °C, DNI 599, or the beam blocked by the horizon mask does not. Gusts: 16.67 m/s alerts and 16.6 m/s does not.
11. An all-indoor household with frost, heat, gust and rain fixtures produces no alert, no environment event and no extra request.
12. Heating season: a 120-hour mean of 11.9 °C is true and 12.0 °C is false.
13. `dark_months` on a synthetic archive returns exactly the months under 40% of the brightest month's mean. The summary words switch at 25% and 70% cloud cover and at 50% of the month's mean light.
14. `attributions()` returns both texts exactly as in Build 11.
15. The Weather conformance suite (including geocoding) from `tests/contracts/` passes against the real implementation, wired from `tests/weather/`.
16. `register(container)` binds Weather, subscribes to both events and registers both jobs (asserted with a fake container and job registry), and calls `weather.pipeline.register` only when that sub-package exists (tested with and without a stub).
17. `make check-scope PKG=weather` passes.

## Out of scope

Light tables, daily and monthly light, verdicts, the outlook and heatmaps (T27); the light calculations themselves (T11, T15); deciding when to water; species profiles; drawing charts.

# Light track status

Track Lead session in `../plantnurse-light` on `track/light`. Owns `light/`, `weather/`, `render/`, `art/` and their tests (`PLAN.md` §13.3).

Order: T11 → T15 and T20 together → T27 → T32 and T43 together.

**All six light-track tasks are ready to merge** (2026-12-03). Scoped checks on `track/light` at the end: `light` green (147 passed, 53 warnings in 5.26s), `weather` green (235 passed, 355 warnings in 180.01s (0:03:00)), `render` green (126 passed, 1 skipped, 1 warning in 11.08s), `art` green (85 passed, 1 deselected in 18.06s).

Main merged into `track/light` before T32/T43 (merge 7240a51) and before T27 (main 899cbb5): Chief merged T11, T11 follow-up and T15; contract change for light-001 in.

## Tasks

| Task | Dev agent | Dispatched | Report | Review | Ready to merge | Integrated against |
|---|---|---|---|---|---|---|
| T11 Light geometry | dev-sun (a31410c618cd29af5) | 2026-12-03 12:45 UTC | 2026-12-03 13:00 UTC; fix round 1 13:04 UTC | PASS (after 1 round: comment, `window_from_spec` test, total window sort key) | **yes**, commits 0b2583f, f934833 (register stub test fix after T15 added `light.integration`) | none: pure functions; reuses `plantnurse.domain` frame helpers, validators, presets, `WindowSpec` |
| T15 Light integration | dev-sun (a6ab31c5ace82363e) | 2026-12-03 13:06 UTC | 2026-12-03 13:18 UTC | PASS (first round) | **yes**, commit 495b2ac | T11 real code; `config.DEFAULTS`; no fakes |
| T20 Weather | dev-sun (a9756b5b982196db6) | 2026-12-03 13:06 UTC | 2026-12-03 13:27 UTC | PASS after 2 rounds (round 1: rain clipped to placement, archive holes ≤ 1% stored as gaps, retry backoff 15 min → 24 h; round 2: clip to the start of the unbroken outdoor run) | **yes**, commits 14c9c26, 1c454db (pipeline stub test fix after T27 added `weather.pipeline`) | Household, Inventory, Care: fakes; T11 real; foundation DB, events, state real |
| T27 Light pipeline | dev-sun (adcc1b144f1c5ae27) | 2026-12-03 13:45 UTC (paused 14:05–17:30 UTC on a usage limit, resumed same agent) | 2026-12-03 17:40 UTC | PASS after 1 round (failed heatmap run keeps its queued rerun; trigger behaviour tests; heatmap ORM moved into `store.py`) | **yes**, commit 1f81eaa | T11, T15, T20 real; Inventory, Household: fakes; DB, events real |
| T32 Image renderers | dev-sun (a74e743f2ff23be96) | 2026-12-03 18:09 UTC | 2026-12-03 18:29 UTC | PASS after 1 round (outdoor strip sizing and marker fit with spec tests; one legend-cap source; render files 600, dirs 700; `map-2`) | **yes**, commit b17e91e | Services, Engine, CareAdvisor, Light, ArtLibrary: fakes; render_cache real |
| T43 Generated art | dev-sun (aadae396b5223929c) | 2026-12-03 18:09 UTC | 2026-12-03 18:23 UTC | PASS (first round) | **yes**, commits aa0f5ec, a3996bc (live test network override; no-key tests hermetic; Lead-reviewed diff) | Household, Inventory: fakes; DB, outbox real; Meta via recorded-shape fixtures |

## Manifests

### T11 (commit 0b2583f)

- `src/plantnurse/light/__init__.py`
- `src/plantnurse/light/constants.py`
- `src/plantnurse/light/frame.py`
- `src/plantnurse/light/solar.py`
- `src/plantnurse/light/glazing.py`
- `src/plantnurse/light/visibility.py`
- `src/plantnurse/light/viewfactor.py`
- `src/plantnurse/light/reflection.py`
- `src/plantnurse/light/keys.py`
- `src/plantnurse/light/tables.py`
- `src/plantnurse/light/outdoor.py`
- `tests/light/__init__.py`
- `tests/light/_helpers.py`
- `tests/light/test_frame.py`
- `tests/light/test_solar.py`
- `tests/light/test_fixture_east_west.py`
- `tests/light/test_visibility.py`
- `tests/light/test_glazing.py`
- `tests/light/test_viewfactor.py`
- `tests/light/test_reflection.py`
- `tests/light/test_outdoor.py`
- `tests/light/test_tables_keys.py`
- `tests/light/test_register.py`

### T11 follow-up (commit f934833)

- `tests/light/test_register.py`

### T15 (commit 495b2ac)

- `src/plantnurse/light/integration/__init__.py`
- `src/plantnurse/light/integration/constants.py`
- `src/plantnurse/light/integration/radiation.py`
- `src/plantnurse/light/integration/localtime.py`
- `src/plantnurse/light/integration/daily.py`
- `src/plantnurse/light/integration/verdict.py`
- `src/plantnurse/light/integration/points.py`
- `tests/light/integration/__init__.py`
- `tests/light/integration/_data.py`
- `tests/light/integration/_synth.py`
- `tests/light/integration/test_constants.py`
- `tests/light/integration/test_daily.py`
- `tests/light/integration/test_points.py`
- `tests/light/integration/test_radiation.py`
- `tests/light/integration/test_sill.py`
- `tests/light/integration/test_verdict.py`

### T20 (commit 14c9c26)

- `src/plantnurse/weather/__init__.py`
- `src/plantnurse/weather/client.py`
- `src/plantnurse/weather/constants.py`
- `src/plantnurse/weather/outdoor.py`
- `src/plantnurse/weather/parse.py`
- `src/plantnurse/weather/rules.py`
- `src/plantnurse/weather/service.py`
- `src/plantnurse/weather/store.py`
- `src/plantnurse/weather/sun.py`
- `src/plantnurse/weather/sunpos.py`
- `tests/weather/__init__.py`
- `tests/weather/arrange.py`
- `tests/weather/conftest.py`
- `tests/weather/fixtures/archive_two_days.json`
- `tests/weather/fixtures/forecast_2026_03_dst.json`
- `tests/weather/fixtures/forecast_2026_10_dst.json`
- `tests/weather/fixtures/geocoding_berlin.json`
- `tests/weather/fixtures/geocoding_none.json`
- `tests/weather/openmeteo.py`
- `tests/weather/test_alerts.py`
- `tests/weather/test_archive.py`
- `tests/weather/test_client.py`
- `tests/weather/test_conformance.py`
- `tests/weather/test_geocoding.py`
- `tests/weather/test_outdoor.py`
- `tests/weather/test_parse.py`
- `tests/weather/test_rain.py`
- `tests/weather/test_register.py`
- `tests/weather/test_rules.py`
- `tests/weather/test_sunpos.py`
- `tests/weather/test_sync.py`

### T20 follow-up (commit 1c454db)

- `tests/weather/test_register.py`

### T27 (commit 1f81eaa)

- `src/plantnurse/weather/pipeline/__init__.py`
- `src/plantnurse/weather/pipeline/constants.py`
- `src/plantnurse/weather/pipeline/geometry.py`
- `src/plantnurse/weather/pipeline/heatmaps.py`
- `src/plantnurse/weather/pipeline/profiles.py`
- `src/plantnurse/weather/pipeline/radiation.py`
- `src/plantnurse/weather/pipeline/service.py`
- `src/plantnurse/weather/pipeline/store.py`
- `src/plantnurse/weather/pipeline/sunpath.py`
- `src/plantnurse/weather/pipeline/tables.py`
- `src/plantnurse/weather/pipeline/verdicts.py`
- `tests/weather/pipeline/__init__.py`
- `tests/weather/pipeline/arrange.py`
- `tests/weather/pipeline/conftest.py`
- `tests/weather/pipeline/support.py`
- `tests/weather/pipeline/test_conformance.py`
- `tests/weather/pipeline/test_daily.py`
- `tests/weather/pipeline/test_heatmap.py`
- `tests/weather/pipeline/test_profile.py`
- `tests/weather/pipeline/test_register.py`
- `tests/weather/pipeline/test_tables.py`
- `tests/weather/pipeline/test_triggers.py`
- `tests/weather/pipeline/test_verdicts.py`

### T43 (commit aa0f5ec)

- `src/plantnurse/art/__init__.py`
- `src/plantnurse/art/constants.py`
- `src/plantnurse/art/files.py`
- `src/plantnurse/art/imagecheck.py`
- `src/plantnurse/art/portrait.py`
- `src/plantnurse/art/probe.py`
- `src/plantnurse/art/prompts.py`
- `src/plantnurse/art/provider.py`
- `src/plantnurse/art/service.py`
- `tests/art/__init__.py`
- `tests/art/arrange.py`
- `tests/art/conftest.py`
- `tests/art/fixtures/error_auth.json`
- `tests/art/fixtures/error_content_policy.json`
- `tests/art/fixtures/error_rate_limit.json`
- `tests/art/fixtures/error_unavailable.json`
- `tests/art/fixtures/generations_bad_base64.json`
- `tests/art/fixtures/generations_no_image.json`
- `tests/art/fixtures/generations_ok.json`
- `tests/art/fixtures/models_ok.json`
- `tests/art/images.py`
- `tests/art/test_conformance.py`
- `tests/art/test_imagecheck.py`
- `tests/art/test_library.py`
- `tests/art/test_live.py`
- `tests/art/test_meta_provider.py`
- `tests/art/test_portrait.py`
- `tests/art/test_probe.py`
- `tests/art/test_prompts.py`
- `tests/art/test_register.py`

### T32 (commit b17e91e)

- `src/plantnurse/render/__init__.py`
- `src/plantnurse/render/card.py`
- `src/plantnurse/render/chart.py`
- `src/plantnurse/render/constants.py`
- `src/plantnurse/render/fonts/DejaVuSans-Bold.ttf`
- `src/plantnurse/render/fonts/DejaVuSans.ttf`
- `src/plantnurse/render/fonts/LICENSE_DEJAVU`
- `src/plantnurse/render/layout.py`
- `src/plantnurse/render/raster.py`
- `src/plantnurse/render/resolve.py`
- `src/plantnurse/render/roommap.py`
- `src/plantnurse/render/service.py`
- `src/plantnurse/render/store.py`
- `src/plantnurse/render/theme.py`
- `src/plantnurse/render/timeline.py`
- `tests/render/__init__.py`
- `tests/render/conftest.py`
- `tests/render/factories.py`
- `tests/render/test_cache.py`
- `tests/render/test_card.py`
- `tests/render/test_chart.py`
- `tests/render/test_conformance.py`
- `tests/render/test_layout_edges.py`
- `tests/render/test_roommap.py`
- `tests/render/test_samples.py`
- `tests/render/test_timeline.py`

## Starting values chosen by devs

### T11 (`light/constants.py`)

| Constant | Value | Note |
|---|---|---|
| `VIEW_GRID_CELLS` | 40 | Cells per axis on each of two view-factor grids (above and below horizon), asinh-spaced |
| `VIEW_MIN_DISTANCE_M` | 1e-3 | Receiver distance floor for view factors |
| `VIEW_ON_WALL_M` | 1e-6 | Receiver treated as on the wall line |
| `OVERHANG_Z_SAMPLES` | 64 | Samples over the band an overhang can block |
| `OVERHANG_SIDE_MARGIN_M` | 0.0 | Overhang spans the window width exactly (contract); raise for wider awnings |
| `DIFFUSE_DIRECTION_STEP_DEG` | 2.0 | Direction step for diffuse sampling |
| `BEAM_EPS` | 1e-9 | Numerical tolerance |
| `CANOPY_SPREAD_DIVISOR` | 3.0 | Canopy samples at ±width/3 (brief) |
| `OUTDOOR_QUADRATURE_STEP_DEG` | 1.0 | Outdoor hemisphere quadrature |

### T15 (`light/integration/constants.py`)

| Constant | Value | Note |
|---|---|---|
| Photon conversion | 2.0 beam, 2.35 diffuse µmol/J | PLAN §18 |
| Anisotropy cut-off | 5° | Brief |
| Sun-hour DNI | 120 W/m² | PLAN §18 |
| Exceedance thresholds | 300, 500, 800 µmol/m²/s | PLAN §18 |
| Scorch | ≥ 1.0 h/day; move ≤ 21 days; spring rise after < 0.5 h/day last month | PLAN §18 |
| Growing season | 6 brightest months | PLAN §6 |
| Flux classes per octave | 4 | Dev's choice: exceedance in `evaluate_points` approximate to about 10% in flux |
| Chunk size | 96 points | Dev's choice: `evaluate_points` memory chunking |

Class thresholds and the 3× very-bright factor are read from `config.DEFAULTS` (contract §3.4), not repeated in the constants module.

### T20 (`weather/constants.py`)

| Constant | Value | Note |
|---|---|---|
| User-Agent | `weather-client/1.0` | Generic, no contact details |
| Timeouts | 10 s connect, 30 s read | Brief |
| Retries | 3, backoff 1/2/4 s | Brief (count); backoff dev's choice |
| Geocoding language | `en` | |
| Archive retry | 15 min doubling per consecutive failure, cap 24 h, reset on success | Lead's choice |
| Archive gap allowance | ≤ 1% of a year's hours with null radiation; stored as gaps, never filled | Lead's choice |
| Sync window | `past_days=5`, `forecast_days=3` | Contract (5 days) over brief (2) |
| Rain window | 24 h, ≥ 2 mm | PLAN §18 |
| Gusts | 16.67 m/s | PLAN §18 (60 km/h) |

### T27 (`weather/pipeline/constants.py`)

| Constant | Value | Note |
|---|---|---|
| Heatmap grid and spots | grid 0.25 m, wall band 0.75 m, heights 0.3/0.8/1.2 m, sill spot 0.15 m in and 0.2 m above sill | PLAN §18 and brief; coordinates rounded to 4 decimals |
| "Brightest spot" margin | 1.10 | Dev's choice |
| `recent_light` | up to 31 days | Dev's choice |
| Outlook | 12 months | Brief |
| `compute_yesterday` | looks back 5 days; job daily 05:30 | Dev's choice; before the 06:00 evaluation |
| Geometry interval padding | 2 days | Dev's choice |
| Spot evaluation day | 21st of the month | Dev's choice |
| In-memory caches | 24 tables, 8 heatmaps | Dev's choice |
| Job names | `light.yesterday`, `light.heatmaps` | |

Measured heatmap time: 1.08–1.09 s end to end (4 × 5 m room, two windows, three plants, 559 spots, three-year archive; limit 5 s).

### T43 (`art/constants.py`)

| Constant | Value | Note |
|---|---|---|
| `STYLE_VERSION` | `house-1` | Style prompt and subject texts are starting values |
| `OUTPUT_FORMAT` | `png` | |
| Timeouts | 10 s connect, 180 s read | Dev's choice |
| Retries | 3, backoff 2 s doubling, `RETRY_AFTER_CAP_S` 60 | Retries all 5xx per contract |
| `CLIENT_NAME` | `art-client/1.0` | Generic |
| File and dir modes | 0o600, 0o700 | `app.md` |
| `PORTRAIT_SIZE` | 1024 × 1024 | Path shut while `PORTRAIT_TERMS` is `None` |

### T32 (`render/constants.py`)

| Constant | Value | Note |
|---|---|---|
| `THEME_VERSION` | `theme-1` | Renderer versions `card-1`, `map-2`, `chart-1`, `timeline-1` |
| `SUPERSAMPLE` | 2 | |
| PNG compress level | 6 | |
| `LINE_HEIGHT` | 1.2 | |
| `RENDER_CONCURRENCY` | 1 | Fixed temp-file name is safe only at 1 |
| Cache prune | 30 days, daily 03:45 | |
| `CARD_PHOTO_LOOKBACK` | 20 | |
| Timeline | max 9 photos, fetch limit 200, 1–365 days | |
| `CARD_RISKS_SHOWN` | 3 | Brief |
| File and dir modes | 0o600, 0o700 | Lead's choice (cards hold photo crops) |
| Room-map legend | indoor 11 rows × 3 columns (33 slots), outdoor up to 2 columns | Layout values live in `roommap.py` |

Fonts: DejaVu Sans regular and bold with `LICENSE_DEJAVU` in `render/fonts/` (contract path). Samples: `/tmp/claude-1000/s/524502383438/scratchpad/render-samples/` (not in the repo; regenerate with `RENDER_SAMPLES_DIR=<dir> uv run pytest tests/render/test_samples.py`).

## Meta findings for the owner (T43, read 2026-12-03)

- API: base `https://api.meta.ai/v1`, model `muse-image-1.0`, `Authorization: Bearer <key>`, `POST /images/generations` (`model`, `prompt`, `n`, `size` as aspect ratio only, `output_format`), reply `data[].b64_json`. $0.01 per image; failed or safety-filtered images not billed; 150 requests/min per team.
- Training: "Meta does not use your Content from Standard Services to train Meta Models." (`https://dev.meta.ai/legal/commitments`, undated).
- Retention: "Meta will retain your Content as described in the Terms and Privacy Policy." and "You can view and delete your Content through your Account." (same page). No retention period stated; the Terms and Privacy Policy were not read.
- Flagged requests: Meta "may retain the associated inputs and outputs for up to 2 years" (`https://dev.meta.ai/help/policies-and-privacy/zero-data-retention`, undated); ZDR "isn't part of standard usage and can't be turned on from the web UI".
- `PORTRAIT_TERMS` stays `None`: the plant-portrait option needs the owner's decision (PLAN §13.7).
- **Hold**: do not run `generate_missing` until light-004 is decided. If Meta's native size differs from `ART_SIZES`, each attempt is billed and discarded (bounded to about $0.06 per `generate_missing` by the 3-failure stop; `regenerate` is not bounded beyond 2 calls per call). Live size check, needs owner approval ($0.01): `META_API_KEY=<key> uv run pytest tests/art/test_live.py --run-live -s`.

## Notes for the Chief and later tasks

- T11: `model_key()` is in `light/constants.py` and returns `m<MODEL_VERSION>.c<CONSTANTS_VERSION>`; `table_key(geometry_hash)` returns `(geometry_hash, model_key)`.
- T11: overhang follows `light-weather.md` §3.2 (reaches `depth_m` from the wall line, over the window width; brief said outer face and wider). Unglazed openings transmit 1.0 with no maintenance factor (`domain.md`).
- T11: `make_room` sorts windows into a total canonical order; window indices (`dominant_window`) refer to that order, not input order.
- T11: `point_irradiance` takes `sun_direction` as (compass azimuth, apparent elevation) in degrees; `room=None` for outdoor. The outdoor tilted plane equals the level plane.
- T11: `Room` and `Window` can be built directly without validation; use `make_room`.
- T15: the contract puts `SUN_HOUR_DNI_WM2` and other integration constants in `light.integration.constants` but they bump the shared `CONSTANTS_VERSION`; T15 needs its own pinned-fingerprint test.

- T15 → T20/T27: `daily_light` returns edge days with `complete=False`; store only complete days. Duplicate or unsorted `hour_end` inputs are not validated and would double count; NaN input raises `ValueError`, so Open-Meteo nulls must become gaps before reaching T15. `build_month_bins(hours, sun_positions, tz)` takes the zone. Sun hours use `direct > 0` in the float16 table.
- T15: a change to `config.DEFAULTS` light thresholds does not change `model_key()`; it only changes verdicts computed on read.

- T20: subscribes to `placement_changed` as well as `location_changed` (acceptance 16; the contract has no separate outdoor-flag event). An outdoor placement triggers `sync()`, which makes no request within 3 h of the last.
- T20: `register` also binds `WeatherService` as a container key for T27; not in the contract.
- T20: `hourly_inputs(session, location_id, start, end, *, source="recent"|"archive", include_forecast)` differs from the contract's `hourly_inputs(location, start, end)`; hours without beam or diffuse are left out.
- T20: archive's newest complete year is Y−2 until 15 January (household date), then Y−1. Today it holds 2023–2025.
- T20: rain counts only after the start of the plant's unbroken outdoor run; the hour of arrival counts in full.

- T27: monthly profiles are built lazily on first read (emitting `light_updated` then), not in the event handler; event handlers rebuild tables and queue heatmaps only.
- T27: a day is stored only when all its hours are measured and the plant has a position; hours are never filled.
- T27: heatmap heights above the room height are dropped.
- T27: `archive_state` counts years held, relying on T20 to keep them the newest contiguous three.
- T27: conformance arrange suppresses room and plant creation events and stores `monthly_dli` as the profile row; see light-003.

- T43: with a key and art off, the service refuses (`art_off`) before the provider (art.md rule 15); `NullProvider` only when no key. `generate_missing` is one long awaited call (worst case over 20 min per key): T50 should run it in the background and poll `usage()`. `check_meta_key` calls `GET /v1/models` (assumed free, not stated by Meta).

- T32: draws with Pillow only; next action from `Engine.guarded_advice` (Tasks not consumed); tested against `FakeLight`, not the real T27 Light, so the first real wiring check is in the end-to-end work. Cosmetic leftovers: two-digit legend numbers fill their indoor marker; `_write_atomic` assumes `DATA_DIR` exists. Real T43 art behind the card's panel has not been seen.

- 2026-12-04: owner ran the live Meta test ($0.01): key accepted; 4:5 request returned 1408×1760 (exact ratio, larger than 1024×1280), so the exact-size rule rejects every image. Recorded in light-004 with a recommendation to accept ratio-matching larger images and resize. Do not run `generate_missing` until the Chief decides.
- 2026-12-04: main merged (fast-forward to 940d5c4): light-003..006 all answered; Chief's art resize (54b6723), render key libraries (c1f3a46) and network guard (d0a821f) in. Scoped checks green: light 147, weather 235, render 126 + 1 skipped, art 91 + 1 deselected. `tests/art/test_live.py` now runs Meta's result through `check_image` and `fit_to_size` and drops the local network override (2448aa4, Lead-reviewed diff). Live rerun optional ($0.01); portraits stay off pending the owner.

## Lead decisions

- T15 versioning: follow the brief (`INTEGRATION_VERSION` in `light/integration/constants.py` with its own pinned test; `model_key()` there extends T11's `m.c` key with `.i<INTEGRATION_VERSION>`), not the contract wording that would bump T11's `CONSTANTS_VERSION`. Same invalidation effect; filed as light-001.
- T20: devs read Open-Meteo docs but never call the live API; fixtures are hand-built in the documented shapes.

- T32: font is DejaVu Sans copied from the pinned matplotlib package with `LICENSE_DEJAVU` (open licence, no download); sample renders go to the session scratchpad, not the repo.
- T43: devs read Meta's docs but never call the live API or spend credit; `PORTRAIT_TERMS` stays `None` (owner's decision, PLAN §13.7).

## Splits

None.

## Requests filed

| Request | Subject | Workaround | Status |
|---|---|---|---|
| [light-001](../requests/light-001.md) | Contract wording: integration constants bump `INTEGRATION_VERSION`; `model_key()` joins three versions | T15 follows its brief; `light.integration.constants.model_key()` keys daily, monthly, heatmaps | accepted by Chief (e368fbe) |
| [light-002](../requests/light-002.md) | Contract: `Inventory.placements(since=)` returns the placement current at `since` (as `room_placements`) | T20 relies on this rule; the fake and the real T10 Inventory both follow it | accepted by Chief (c9600dc) |
| [light-003](../requests/light-003.md) | Light suite vs contract: fresh-room heatmap lifecycle; `monthly_dli` in a real wiring | T27 arrange suppresses creation events and stores `monthly_dli` as the profile row | accepted by Chief (446c670) |
| [light-004](../requests/light-004.md) | Meta `size` is aspect-only; `ART_SIZES` exact-size rule (set native sizes, or resize after an aspect check) | T43 fails closed on a size mismatch; renderers use the flat style | option (b) accepted by Chief (54b6723); live result 1408×1760 recorded |
| [light-005](../requests/light-005.md) | `render.md` rule 3: `LIBRARY_VERSIONS` lists matplotlib; T32 uses Pillow only (optionally add FreeType/raqm) | `LIBRARY_VERSIONS = {"pillow": ...}` | accepted by Chief with FreeType/raqm (c1f3a46) |
| [light-006](../requests/light-006.md) | `tests/conftest.py` `_no_network` blocks live tests too (affects ai live tests) | `tests/art/test_live.py` overrides `_no_network` locally | accepted by Chief (d0a821f); local override removed |

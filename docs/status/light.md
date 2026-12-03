# Light track status

Track Lead session in `../plantnurse-light` on `track/light`. Owns `light/`, `weather/`, `render/`, `art/` and their tests (`PLAN.md` §13.3).

Order: T11 → T15 and T20 together → T27 → T32 and T43 together.

## Tasks

| Task | Dev agent | Dispatched | Report | Review | Ready to merge | Integrated against |
|---|---|---|---|---|---|---|
| T11 Light geometry | dev-sun (a31410c618cd29af5) | 2026-12-03 12:45 UTC | 2026-12-03 13:00 UTC; fix round 1 13:04 UTC | PASS (after 1 round: comment, `window_from_spec` test, total window sort key) | **yes**, commit 0b2583f | none: pure functions; reuses `plantnurse.domain` frame helpers, validators, presets, `WindowSpec` |
| T15 Light integration | dev-sun (a6ab31c5ace82363e) | 2026-12-03 13:06 UTC | pending | — | no | — |
| T20 Weather | dev-sun (a9756b5b982196db6) | 2026-12-03 13:06 UTC | pending | — | no | — |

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

## Notes for the Chief and later tasks

- T11: `model_key()` is in `light/constants.py` and returns `m<MODEL_VERSION>.c<CONSTANTS_VERSION>`; `table_key(geometry_hash)` returns `(geometry_hash, model_key)`.
- T11: overhang follows `light-weather.md` §3.2 (reaches `depth_m` from the wall line, over the window width; brief said outer face and wider). Unglazed openings transmit 1.0 with no maintenance factor (`domain.md`).
- T11: `make_room` sorts windows into a total canonical order; window indices (`dominant_window`) refer to that order, not input order.
- T11: `point_irradiance` takes `sun_direction` as (compass azimuth, apparent elevation) in degrees; `room=None` for outdoor. The outdoor tilted plane equals the level plane.
- T11: `Room` and `Window` can be built directly without validation; use `make_room`.
- T15: the contract puts `SUN_HOUR_DNI_WM2` and other integration constants in `light.integration.constants` but they bump the shared `CONSTANTS_VERSION`; T15 needs its own pinned-fingerprint test.

## Lead decisions

- T15 versioning: follow the brief (`INTEGRATION_VERSION` in `light/integration/constants.py` with its own pinned test; `model_key()` there extends T11's `m.c` key with `.i<INTEGRATION_VERSION>`), not the contract wording that would bump T11's `CONSTANTS_VERSION`. Same invalidation effect; filed as light-001.
- T20: devs read Open-Meteo docs but never call the live API; fixtures are hand-built in the documented shapes.

## Splits

None.

## Requests filed

| Request | Subject | Workaround | Status |
|---|---|---|---|
| [light-001](../requests/light-001.md) | Contract wording: integration constants bump `INTEGRATION_VERSION`; `model_key()` joins three versions | T15 follows its brief; `light.integration.constants.model_key()` keys daily, monthly, heatmaps | open |

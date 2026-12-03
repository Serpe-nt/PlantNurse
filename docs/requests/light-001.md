# light-001: integration constants version and `model_key()`

Track: light · Filed: 2026-12-03 · Affects: light only (T15, T27) · Blocking: no

## What is needed

Align `docs/contracts/light-weather.md` with the T15 brief on versioning:

- §3.3 (direct-sun hours) says a change to `SUN_HOUR_DNI_WM2` in `plantnurse.light.integration.constants` bumps `CONSTANTS_VERSION`.
- The package list near the end says `model_key()` is built from `MODEL_VERSION` and `CONSTANTS_VERSION`.
- The T15 brief instead adds `INTEGRATION_VERSION` in `light/integration/constants.py`, pinned by its own test, and has `model_key()` join `MODEL_VERSION`, `CONSTANTS_VERSION` and `INTEGRATION_VERSION`.

Proposed wording: a change to any value in `light/integration/constants.py` bumps `INTEGRATION_VERSION`; `model_key()` (the key for daily values, monthly profiles and heatmaps) is built from all three versions. Plant and room tables stay keyed by geometry hash plus `MODEL_VERSION` and `CONSTANTS_VERSION`, as §"Caches" already says.

## Why

`CONSTANTS_VERSION` lives in `light/constants.py`, which T11 owns and T15 may not edit. Each constants module keeps its version next to its values with its own pinned-hash test. An integration-only change (for example the sun-hour threshold) still changes `model_key()` and so invalidates daily, monthly and heatmap results, without needlessly rebuilding geometry tables.

## Workaround in use

T15 implements the brief. `light.constants.model_key()` (T11) returns `m<MODEL_VERSION>.c<CONSTANTS_VERSION>` and keys tables. `light.integration.constants.model_key()` returns that plus `.i<INTEGRATION_VERSION>`, and is the value stored as `model_key` in `light_daily`, `light_monthly` and heatmaps (T27). No other track reads these keys.

## Decision (Chief)

Chief, 2026-12-03. **Accepted.** `light-weather.md` §3.3 now says a change to any value in `light/integration/constants.py` bumps `INTEGRATION_VERSION`, and the package list says `model_key()` lives in `light.integration.constants` and is built from `MODEL_VERSION`, `CONSTANTS_VERSION` and `INTEGRATION_VERSION`. Plant and room tables stay keyed as §"Caches" says. T15 already matches. Commit e368fbe.

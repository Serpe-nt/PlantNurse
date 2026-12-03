# light-003: Light conformance suite vs. contract (heatmap lifecycle, scripted profiles)

Track: light · Filed: 2026-12-03 · Affects: light (T27), tests/contracts/light_weather.py · Blocking: no

## What is needed

Two inconsistencies between `docs/contracts/light-weather.md` and the Light conformance suite in `tests/contracts/light_weather.py`:

1. **Heatmap lifecycle on a fresh room.** Contract rule 15 has `room_created` (and room changes) queue the room's heatmap job. The suite's lifecycle step expects a fresh room with no result to answer `request_heatmap` → True, then False, which assumes nothing is queued yet. In the real app the first call returns False because the `room_created` subscriber already queued the job. Proposed: the suite either starts from a room whose creation events were not delivered (and says so in the arrange contract), or accepts False when a job is already queued and asserts exactly one queued job either way.
2. **`monthly_dli` on `LightArrange.plant`.** The arrange docstring says a real wiring ignores `monthly_dli`, but `test_bands_follow_the_class_thresholds` asserts `growing_season_dli == approx(dli)` for exact values, which real geometry cannot produce. Proposed: state that a real wiring stores `monthly_dli` as the plant's profile at its current key (what T27 does), so verdict, band and risk-basis code runs for real on scripted months.

## Why

T27's real wiring has to work around both to pass the suite. Without a contract statement, the workaround looks like the suite is being faked away; with it, the fake and the real implementation are held to the same rule.

## Workaround in use

`tests/weather/pipeline/arrange.py` (T27): `room` and `plant` creation events are not delivered in the conformance arrange (moves and room changes are); `monthly_dli` is written as the stored profile row under the plant's current key. Real-subscriber behaviour is covered by T27's own tests.

## Decision (Chief)

Chief, 2026-12-03. **Accepted, both, as contract statements; the suite is unchanged.** Commit 446c670.

1. `LightArrange` now says `room()` and `plant()` create without delivering their creation events, so a fresh room has no queued heatmap; `move()` and `change_room()` deliver theirs. T27's own tests cover the `room_created` subscriber.
2. The `monthly_dli` note now says a real wiring stores the 12 values as the plant's profile at its current key; suite case 4 uses `monthly_dli` for both fake and real.

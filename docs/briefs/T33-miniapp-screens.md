# T33 — Mini App screens II: dashboard, plant detail, sun chart, heatmap, timeline, care logging

Track: web-ops · Agent: dev-web · Order: 3 · Needs merged: T24 · Builds against fakes of: services, engine, care advisor, light and weather

## Goal

Make the Mini App the place to see what is due, understand a plant's light through the year, find better spots in a room, follow a plant's recovery, and log care under exactly the same rules as the Telegram chat.

## You own

Backend:
- `src/plantnurse/web/api/dashboard.py`, `web/api/plant_detail.py`, `web/api/light.py`, `web/api/heatmap.py`, `web/api/timeline.py`, `web/api/care.py`, `web/screen_models.py`
- `tests/web/test_dashboard_api.py`, `tests/web/test_plant_detail_api.py`, `tests/web/test_light_api.py`, `tests/web/test_heatmap_api.py`, `tests/web/test_timeline_api.py`, `tests/web/test_care_api.py`, `tests/web/screen_fixtures.py`

Frontend:
- `webapp/src/screens/dashboard/**`, `webapp/src/screens/plant/**`, `webapp/src/screens/sun-chart/**`, `webapp/src/screens/heatmap/**`, `webapp/src/screens/timeline/**`
- `webapp/src/care/**`, `webapp/src/charts/**`

Nothing else. T23's files (registration, authentication, `web/api/__init__.py`, `tests/web/conftest.py`, `webapp/package.json`, `routes.ts`, the shell, the API client, `ui/`) and T24's files (`webapp/src/geometry/**`, the editor, rooms and outdoor screens) are used, not edited. T23's router discovery includes any `web/api/` module that defines `router`, and its route discovery picks up any `webapp/src/screens/*/route.ts`, so adding your files is enough. The web package owns no database tables and computes no light, advice or care rules itself: everything comes through the protocols named below. Changes you need elsewhere go under "Requests" in your report.

## Read first

- `CLAUDE.md`.
- `docs/contracts/web-api.md`: endpoints and the authentication header (T23 built the header authentication; keep using it for every new route and image).
- `docs/contracts/services.md`: Inventory, Care, Health, Tasks, Photos, Notes; the `Actor` rule and role matrix.
- `docs/contracts/engine.md`: `guarded_advice`, `can_complete`, Upcoming, the decision store.
- `docs/contracts/care-advisor.md`: standing risks, best-spot advice, check wording, technique.
- `docs/contracts/light-weather.md`: the Light protocol (monthly light per plant, `request_heatmap(room)` and the cached heatmap result) and the Weather protocol (weather line).
- `docs/contracts/care-rules.md`: the care cycle, task responses, undo and snooze.
- `docs/contracts/domain.md`: enums for light verdicts, task kinds and growing media.

## Build

**Split line.** Backend items 1–6 with the backend criteria form one part; frontend items 7–14 with the frontend criteria form the other. If your Lead splits this task, it splits exactly there, backend first.

### Backend

1. **Dashboard endpoint.** What is due now (open task occurrences whose window includes today, each with its kind, plant, room and the responses it allows); **Upcoming** for the next two weeks from the engine (the next care day and each plant's next expected action with its date); a weather line; plants needing attention ordered by severity.

2. **Plant detail endpoint.** Facts (species and confidence, room and spot, canopy height, pot, growing medium, status); the light verdict; **standing risks** and **best-spot advice** from the CareAdvisor protocol, in its words; current guarded advice from `guarded_advice` with the evidence and which parts are estimates; recent care and readings; the latest decision and its reason.

3. **Monthly light endpoint** for a plant: per month the daily light (mol/m²/day) on the **level plane** at canopy height, the tilted-plane value as extra information, direct-sun hours, and the species' **survival** and **good-growth** thresholds for its light class. Whether thresholds come from an unreviewed species profile, and whether the height was entered or estimated, are returned as flags.

4. **Heatmap endpoint** for a room and month. The heatmap is computed by the light track's background job per room (all twelve months; candidate spots on window sills with the canopy 0.2 m above the sill, plus a 0.75 m band along the walls and existing plant positions at the three fixed heights 0.3, 0.8 and 1.2 m) and cached. The endpoint only reads that cached result through the Light protocol. If no result exists for the current geometry, it calls the Light protocol's `request_heatmap(room)` to queue the job and returns `202` with `{"state": "preparing"}` immediately. It never computes on the request.

5. **Timeline endpoint**: dated photos (IDs, not URLs with credentials), status changes and care events, ordered by when they happened.

6. **Care logging and task completion.**
   - Every action goes through the same services and the same guard check as Telegram. A completion request carries the task occurrence ID, the **care-state revision the screen showed**, the chosen response and a client-generated operation ID. The handler calls `can_complete(occurrence, seen_revision)`, which answers one of: fine; already resolved (by whom); or advice changed (with the evidence).
   - **Fine:** complete through the Tasks service, which writes exactly one care entry linked to the occurrence. A replayed request with the same operation ID records nothing new and returns the original result.
   - **Already resolved:** respond with who resolved it and when, and offer "I watered it too" (watering only), which logs a second real watering.
   - **Advice changed:** respond with the current position and its evidence, and offer **"I already watered it"**, which records the watering as care that happened. Real care is never refused; guards limit advice, never records.
   - **Each kind of task offers only its own responses:**

     | Task | Responses | What is recorded |
     |---|---|---|
     | Watering | Watered · Not yet: still moist · Not yet: wet · I'll water this · Snooze (only where the engine allows it) | Watered: a watering. Not yet: a reading, and the task is re-dated by the engine. |
     | Check (stressed, critical, new or calibrating plants) | The three readings worded for the species class and medium (table below) | A reading only. A ready reading opens a must-do watering for today and the screen then offers Watered. |
     | Rotate, clean leaves, feed | Done · Snooze | That kind of care |
     | Pest check, repot check | Nothing found · Found something | The check; "Found something" tells the user to send a photo in the chat for a diagnosis |
     | Follow-up, rescue checkpoint | The observation it asks for, including "new growth" and "symptom gone" | That observation |
     | Photo request | "Send it in the chat" · Not now | Nothing here; photos arrive through the chat |
     | Alert | Acknowledge, or the relevant action | The acknowledgement or action |

   - **Readings worded by species class and growing medium** (the wording comes from the CareAdvisor check-wording protocol; this is what it must produce):

     | Medium and class | The check | Ready to water when |
     |---|---|---|
     | Soil, moisture-loving | Top 2 cm: dry · still moist · wet | Top 2 cm dry |
     | Soil, average | A finger deep (top third): dry · moist · wet | Dry at that depth |
     | Soil, drought-tolerant | Whole pot, by skewer or by lifting: dry through · moist below · wet | Dry through |
     | Bark | Pot weight and root colour: light and silvery · still heavy or green · wet | Light and silvery |
     | Clay pebbles with a reservoir | Reservoir: empty · low · fine | Empty or low |
     | Water culture | Not checked; the task is a water change or top-up | — |

   - Care logged from plant detail without a task (water, feed, mist, rotate, clean, new growth, and a reading) goes through the Care service; the service resolves any matching open task, and a logged watering also resolves an open check for that plant.
   - **Undo** is offered for ten minutes after any completion or reading, by the same member or the admin, through the service's undo.
   - **Claim** ("I'll water this") goes through the Tasks service and is shown as "<name> is on it" on every screen.
   - Helpers may log care, readings and completions; inventory changes stay admin-only, enforced by the services through the `Actor`.

### Frontend

7. **Dashboard.** Due now with one-tap responses per task kind; the Upcoming strip for two weeks; weather line; attention list by severity. When nothing is due: "Nothing to do today. Next care day: Thursday (6 plants)." from Upcoming.

8. **Plant detail.** Facts; the light verdict in words (Too dark, Low, Good, Very bright, plus a separate Scorch risk flag) with the numbers behind it; a note that low light is judged on the mean of the six brightest months, so winter alone never makes a plant "too dark"; standing risks each with its one-time fix; best-spot advice; current advice with its evidence; care history; quick care logging with the reading wording for this plant.

9. **Sun chart.** Monthly bars of daily light on the level plane against two horizontal lines, survival minimum and good-growth minimum, each labelled in text; direct-sun hours per month (an hour counts when the beam reaches the plant and DNI is at least 120 W/m²); the current month marked; tap a month for its values including the tilted-plane value.

10. **Room heatmap.** A canvas over the room drawn with T24's `webapp/src/geometry/frame.ts` (no other coordinate code), with a month slider, a height selector (0.3, 0.8, 1.2 m) and a legend. Sill spots are always shown, labelled "on the sill" (canopy 0.2 m above the sill); the height selector applies only to wall-band and plant positions. Selecting a plant highlights candidate spots whose light lies at or above its species' good-growth minimum and marks the plant's current spot. While the job runs it shows "Light map is being prepared" and polls with back-off (2 s, then 5 s, then every 15 s, stopping after 5 minutes with a retry button).

11. **Timeline.** Dated photo strip, status ribbon and a two-photo compare slider. Every photo is loaded with T23's `loadImage`, which fetches with the `Authorization` header and returns a blob URL.

12. **Estimates labelled.** Wherever advice or light is shown, facts and estimates are told apart: "Soil reported wet today at 07:55 by Anna" is a fact; "probably dry by Thursday" is an estimate. Thresholds from an unreviewed species profile and a height nobody entered are marked "estimate".

13. **Copernicus acknowledgement.** The sun chart and heatmap screens show, in small text: "Generated using Copernicus Climate Change Service information".

14. Deep links (`plant_<id>`, `room_<id>`) open the right screen. Loading, empty and error states for every screen in both themes.

## Acceptance criteria

### Backend (API tests)

- API tests for every new endpoint with role checks: a helper can log care, readings and completions; a helper's inventory change is refused by the service layer.
- The heatmap endpoint, with the fake reporting no cached result, returns 202 `preparing` and calls `request_heatmap(room)` exactly once, and never calls a compute function (the fake fails the test if it is called); with a cached result it returns the grid. Two requests while preparing call `request_heatmap` at most once each and the fake queues one job.
- After a ready reading, a watering logged through the API leaves the plant with no current reading (a new care cycle starts), and completing a task resolves the same occurrence a Telegram button would (shared fakes, same service calls).
- Stale screen: a dashboard holding revision N, then another member records a wet reading. Tapping Watered returns "advice changed" with the wet reading as evidence and offers "I already watered it"; choosing it records one watering. The rotation task on the same screen still completes.
- Already resolved: completing a watering someone else completed returns who and when, and "I watered it too" records a second watering.
- Replay: a rotation completion sent twice with one operation ID records one rotation and no watering.
- Responses per kind: a test per task kind asserts the endpoint offers exactly the responses in the table and rejects any other response with 422; snooze is absent where the engine says it is not allowed.
- Reading wording: tests for a fern (moisture-loving soil), a cactus (drought-tolerant), an orchid (bark) and a reservoir plant show the wording and ready condition from the table.
- Undo within ten minutes voids the entry; after ten minutes the undo is refused (injected clock).
- No photo or thumbnail URL in API responses carries a credential.

### Frontend (vitest and stated manual checks)

- Vitest: sun chart scales, the two threshold lines and their labels; the heatmap colour mapping and legend; good-spot selection against a species' good-growth minimum; sill spots always shown and labelled "on the sill" whatever the height selector says, while wall-band and plant spots follow the selector; the preparing state and back-off schedule; estimate labels shown when the flags are set; the Copernicus line present on both screens.
- No information is carried by colour alone: verdicts, threshold lines and heatmap bands carry text labels or patterns. Contrast is acceptable in both Telegram themes (stated manual check).
- Tap targets at least 44 px; every screen usable at 360 px width (stated manual check in device emulation).
- Opening the app from a plant card or room view button, and from a `startapp` link, lands on that plant or room.
- Vitest: no photo URL in the frontend carries a credential; photos render through `loadImage` blob URLs.
### Both

- `make check-scope PKG=web` and `make check-web` pass. Report the gzipped bundle size; target still under 200 KB.

## Out of scope

Computing light, heatmaps, advice or risks (other tracks, behind protocols). Server-side PNG rendering. The room editor and outdoor form (T24). Photo upload and diagnosis (the chat). Meter-number readings. Bulk completion. Docker and Nginx (T41).

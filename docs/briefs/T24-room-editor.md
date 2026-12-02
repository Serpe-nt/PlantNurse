# T24 — Mini App room editor

Track: web-ops · Agent: dev-web · Order: 2 · Needs merged: T23 · Builds against fakes of: services, light and weather

## Goal

A room editor in the Mini App where the admin sets real geometry: room size and compass rotation, windows with their reveal and glazing, each plant's floor position and canopy, and the details of balcony and outdoor spots. The light model computes from exactly what this editor saves, so the room frame and window-offset convention below must be followed to the letter; the light engine uses the same one.

## You own

Backend:
- `src/plantnurse/web/api/rooms.py`, `web/api/placements.py`, `web/api/outdoor.py`, `web/geometry_models.py`
- `tests/web/test_rooms_api.py`, `tests/web/test_placements_api.py`, `tests/web/test_outdoor_api.py`, `tests/web/room_fixtures.py`

Frontend:
- `webapp/src/geometry/**`, `webapp/src/editor/**`, `webapp/src/drafts/**`
- `webapp/src/screens/rooms/**`, `webapp/src/screens/room-editor/**`, `webapp/src/screens/outdoor-spot/**`

Nothing else. T23 owns `web/__init__.py`, `web/api/__init__.py`, `tests/web/conftest.py`, `webapp/package.json`, `webapp/src/routes.ts`, `webapp/src/shell/**`, `webapp/src/api/**` and `webapp/src/ui/**`; use them, do not edit them. T23's router discovery includes any module in `web/api/` that defines `router`, and its route discovery picks up any `webapp/src/screens/*/route.ts`, so adding your files is enough. Fixtures you need go in `tests/web/room_fixtures.py`. A new npm dependency, a T23 change or a contract change goes under "Requests" in your report. The web package owns no database tables.

## Read first

- `CLAUDE.md`.
- `docs/contracts/light-weather.md`: the room frame, origin and window-offset convention, and the Light protocol.
- `docs/contracts/fixtures/room_frame_east_west.json`: the shared east/west fixture.
- `docs/contracts/domain.md`: room, window, plant placement and outdoor point DTOs; glazing, wall-reflectance, obstruction and railing presets.
- `docs/contracts/services.md`: the Inventory protocol (rooms, windows, plants, dated placements), the `Actor` rule and role matrix.
- `docs/contracts/web-api.md`: the room, placement and outdoor endpoints.
- T23's code: the API client, the shell helpers (swipes, BackButton, MainButton, haptics) and the shared UI pieces.

Where a contract and this brief differ, the contract wins; say so in your report.

## Room frame and window-offset convention (identical to the light engine)

- A room is a rectangle of width W (along +x), depth D (along +y) and height H, in metres. **The origin is the floor corner where walls C and D meet**, so the floor spans x ∈ [0, W], y ∈ [0, D], and z is up.
- The room's **rotation** r is the compass azimuth of its +y axis. **The +x axis is +y turned 90° clockwise seen from above.** Azimuth is compass degrees clockwise from north everywhere.
- Walls are named by outward normal: **A** at y = D (normal +y, azimuth r), **B** at x = W (+x, r + 90°), **C** at y = 0 (−y, r + 180°), **D** at x = 0 (−x, r + 270°), all modulo 360.
- Room-local to East-North-Up: E = x·cos r + y·sin r, N = −x·sin r + y·cos r, U = z. Inverse: x = E·cos r − N·sin r, y = E·sin r + N·cos r.
- **Window offset convention.** A window's `offset` is the distance along its wall from the wall's start corner to the window's near edge, and the window extends from `offset` to `offset + width`:
  - walls A and C: measured along +x from x = 0, so the window spans x ∈ [offset, offset + width];
  - walls B and D: measured along +y from y = 0, so the window spans y ∈ [offset, offset + width].
  - Vertically every opening spans z ∈ [sill, sill + height].
  - A window must fit its wall: 0 ≤ offset, offset + width ≤ the wall's length, sill + height ≤ H; anything else is rejected with a typed error.
  - Example: a 4 m × 5 m room; a 1.2 m window on wall A with offset 1.0 spans x 1.0–2.2 at y = 5; the same window on wall B spans y 1.0–2.2 at x = 4.
- Worked examples, each a vitest:

  | Rotation | A faces | B faces | C faces | D faces | Room-local +x in ENU | Room-local +y in ENU |
  |---|---|---|---|---|---|---|
  | 0° | 0° (N) | 90° (E) | 180° (S) | 270° (W) | (1, 0) east | (0, 1) north |
  | 30° | 30° | 120° | 210° | 300° | (0.866, −0.5) | (0.5, 0.866) |
  | 90° | 90° (E) | 180° (S) | 270° (W) | 0° (N) | (0, −1) south | (1, 0) east |
  | 270° | 270° (W) | 0° (N) | 90° (E) | 180° (S) | (0, 1) north | (−1, 0) west |

- **Screen mapping.** Screen y runs down. The editor draws the room unrotated with wall A at the top and wall B on the right: `screen_x = pad + x · scale`, `screen_y = pad + (D − y) · scale`, and the exact inverse for pointer input. So on screen, a window offset on walls A and C runs left to right, and on walls B and D bottom to top. A compass rose shows north at the angle the rotation implies, and each wall and window is labelled with its compass direction (for example "B · E 90°").
- All of this lives in one module, `webapp/src/geometry/frame.ts`. No other code converts coordinates; T33's heatmap will import it.
- **Shared fixture.** `docs/contracts/fixtures/room_frame_east_west.json` (written by the Chief Lead; the light engine tests the same file in Python) holds a room with an east window and a west window. Your vitest reads that file, never a copy, and asserts: each window's outward azimuth from `frame.ts` equals the fixture's expected azimuth (east 90°, west 270°); each window is drawn on the screen side the fixture's wall implies; and room → screen → room returns the same coordinates within 1 mm. In Python, the light engine proves from the same file that the east window gets beam only before solar noon and the west only after.

## Build

### Backend (`web/api/`)

1. **Rooms** (`rooms.py`): list rooms; read one room with its windows and plant placements; save room geometry and windows in one request carrying the expected room revision. A stale revision gets 409 with the current state. Read for every member; write for the admin only, enforced by the Inventory service through the `Actor`.
2. **Placements** (`placements.py`): save a plant's floor position, canopy height (preset or exact) and canopy width. Each move goes through the Inventory protocol as a new dated placement; the earlier one stays in history.
3. **Outdoor spot** (`outdoor.py`): read and save the outdoor point of a plant marked outdoor (fields below), through the Inventory protocol.
4. **Validation** in `geometry_models.py` (pydantic): positive sizes; rotation in [0, 360); windows inside their wall and not overlapping on one wall; sill + height ≤ H; reveal depth 0–1 m; plants inside the floor; canopy height 0–H; numbers stored in metres to the millimetre. Invalid input gets 422 naming the field.

### Room editor (frontend)

5. **Rooms list** (`screens/rooms/`): rooms with plant counts, opening the editor; outdoor plants listed separately, opening the outdoor form.
6. **Room** (SVG, top-down): width, depth and ceiling height; rotation by a compass dial or a typed degree value; wall reflectance preset (light 0.6, medium 0.4, dark 0.2).
7. **Windows:** add on a wall, drag along it or type the offset; width, height and sill height; **reveal depth** (wall thickness, default 0.2 m); **glazing preset** (single 0.88, double 0.78, low-e double 0.70, triple 0.62; default double); **glazed fraction**, the share of the opening that is glass, labelled "Glass share of the opening (default 0.75)"; **opens for airing** (yes/no, default no); obstruction profile preset; optional overhang (depth outward, height above the floor). The constraints of item 4 are enforced while dragging.
8. **Plants:** drag on the floor with a 5 cm snap, or type x and y; **canopy height** as a preset (floor, sill, shelf, table) or an exact value; **canopy width**. A height nobody entered is shown as an estimate ("about 0.8 m, estimated"). Two plants may share a floor position at different heights.
9. **Numeric entry everywhere:** every value that can be dragged can also be typed in a sheet. Undo for the session; save.
10. **Outdoor spot form** (`screens/outdoor-spot/`), refining what the chat collected:
    - **Which way it faces:** eight compass buttons or a typed azimuth; this is the azimuth of the building wall's outward normal, and the building behind the plant blocks the opposite half of the horizon.
    - Distance of the plant from the building wall, and canopy height.
    - **Slab or balcony above:** yes or no; if yes, its depth outward from the wall and its height above the floor.
    - **Railing:** none, solid, glass or open; its height and its distance from the wall. The railing's transmittance comes from the railing preset in `domain.md`; the form shows the type, never a number.
    - Plain form, no drawing needed; admin edits, helpers view.
11. **Gestures and swipes.** Pointer events for drag; two-finger pinch to zoom and pan. Disable Telegram's vertical swipes (T23's helper) on entering the editor and re-enable them on leaving, so a downward drag does not close the app.
12. **Unsaved edits** (`drafts/`): written on every change to `localStorage` (wrapped in try/catch; Telegram `DeviceStorage` where the client supports it), keyed by user, room and the room revision the edit started from. On reopening that room after the session was closed or `initData` expired, the editor offers "Restore unsaved changes from <time>?". If the server revision has moved on, it says so before restoring. A 401 on save keeps the draft. A successful save clears it.
13. **Roles:** admin edits; helpers get a read-only view with editing controls absent.
14. **Phone width:** works at 360 px with touch; sheets fit the screen; tap targets at least 44 px; both themes.

## Acceptance criteria

- Vitest, `frame.ts`: the four worked examples for wall azimuths and both axis vectors, within 1e-9; the ENU transform and its inverse round-trip; window offset direction on each wall; the 4 m × 5 m example (a 1.2 m window at offset 1.0 spans x 1.0–2.2 at y = 5 on wall A and y 1.0–2.2 at x = 4 on wall B, and is drawn at the matching screen positions); a window with offset + width beyond its wall is rejected; wall A drawn at the top and B on the right; screen ↔ room round trip within 1 mm at rotations 0, 30, 90, 210 and 359.
- Vitest, shared fixture: reads `docs/contracts/fixtures/room_frame_east_west.json` and passes the three assertions above. If the file is missing, the test fails with a clear message naming the path and you report it; it never substitutes a copy.
- Vitest: 5 cm snapping; window constraints while dragging; pinch scale and pan from two pointer tracks; the draft store saves on change, restores after a simulated reload, warns on a newer server revision, keeps the draft on 401, clears on save, and survives `localStorage` throwing; entering the editor disables vertical swipes and leaving re-enables them.
- API: geometry round trip, what the editor saves is what the API returns to the millimetre after rotating the room, including reveal depth, glazing, glazed fraction, opens-for-airing, overhang, canopy height and width; a stale room revision gets 409 with the current state; invalid geometry gets 422 naming the field.
- API: moving a plant adds a dated placement and leaves the earlier one in history; two plants at one floor position keep different heights.
- API: the outdoor spot round-trips facing, distance, slab, railing type, height and distance.
- API: a helper's room, window, placement or outdoor write is refused by the service layer (the fake raises the role error), and the router does not pre-empt it.
- Manual check, stated in the report: in browser device emulation at 360 × 740 with touch, in `dev` mode with sample data and in both themes, drag a plant, pinch to zoom, edit a window numerically, close and reopen the app and restore the draft, and fill the outdoor form.
- `make check-scope PKG=web` and `make check-web` pass. Report the gzipped bundle size; the whole app's target is under 200 KB.

## Out of scope

Computing light from the geometry (the light track). Dashboard, plant detail, sun chart, heatmap, timeline and care logging (T33). Rain exposure per pot (set in the chat). Authentication, headers and the shell (T23).

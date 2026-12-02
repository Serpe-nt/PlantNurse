# T32 — Image renderers

Track: light · Agent: dev-sun · Order: 4 (together with T43) · Needs merged: T27 · Builds against fakes of: inventory, photos, care, tasks, care advisor, art library

## Goal

Four good-looking, deterministic images the bot and the Mini App can send or show: plant card, room map, sun chart and health timeline. Each is cached so nothing is drawn or uploaded twice, and a cached image whose file has gone missing is drawn again on read. This package implements the **Render** protocol.

## You own

- `src/plantnurse/render/` and every file in it, including `render/__init__.py`, and the bundled font files and their licence under `render/assets/`.
- `tests/render/` and every file in it, including `tests/render/__init__.py` (if the test layout uses one) and `tests/render/conftest.py`.

You are the only package that reads or writes the `render_cache` table. If you need a column that does not exist, keep the data in `package_state` through the state API and say so in your report.

## Read first

- `CLAUDE.md`.
- `docs/contracts/render.md`: the Render protocol and the input DTOs.
- `docs/contracts/art.md`: the ArtLibrary protocol. Use its fake; the real library is built in parallel by T43.
- `docs/contracts/light-weather.md`: the room frame, the Light protocol's monthly profile, verdict and "not available" DTOs. The real Light implementation (T27) is merged; use it.
- `docs/contracts/domain.md`: the light-verdict enum, the light classes, plant status, and the `render_cache` table.
- `docs/contracts/services.md` (Inventory, Photos, Care, Tasks) and `docs/contracts/care-advisor.md` (standing risks).
- `docs/contracts/app.md`.

## Build

### 1. Theme

One module: palette, type scale, spacing, corner radius, and the status and light-verdict colours, each paired with an icon or a word so colour is never the only signal. One open-licence font family (for example Inter under the SIL Open Font License) bundled with its licence file. A theme version string that takes part in every cache key.

### 2. Layout specs

Each renderer first builds a plain layout spec (every text item with its string and box, every shape, every image slot with its source) and then rasterises it with matplotlib and Pillow. Tests assert on the spec; the rasteriser has no logic of its own. This is how text content, labels and overlap are tested.

### 3. Plant card

- Latest household photo, cropped well. Without one: the species illustration from the art library if it returns one, otherwise a built-in placeholder.
- Name, species (marked "not identified" or "estimate" as the DTO says), status badge, light verdict, scorch warning if flagged, open standing risks (up to three, then "+N more"), next action, last watering as a fact with date and member ("Watered Tue 1 Dec by Anna").
- Light verdict words are exactly the four verdicts: too dark, low, good, very bright. Scorch risk is a separate warning, never a fifth band. Every light value on the card is labelled as an estimate.
- Reads well as a Telegram photo on a phone: 1080 × 1350 px.

### 4. Room map

- Top-down room drawn in the room frame: width W along +x, depth D along +y, origin at the corner of walls C and D. Image y runs downward, so room point (x, y) is drawn at pixel (x·s, (D − y)·s) with scale s. Wall A is at the top, B on the right, C at the bottom, D on the left.
- A compass rose whose north arrow is rotated counter-clockwise from "up" by the room's rotation r (up on the image is the room's +y, which points to azimuth r). Each window is labelled with its facing direction (N, NE, E … from its wall azimuth: A = r, B = r + 90°, C = r + 180°, D = r + 270°).
- Plants as labelled markers, coloured and iconed by light verdict. Today's sun path as an arc of the sun's azimuth while it is above the horizon, drawn in the same frame.
- Outdoor plants are listed in a separate "Outdoor" strip with their verdicts, not placed inside the room.

### 5. Sun chart

- Twelve bars of mean daily light per month (mol/m²/day) on the **level plane at canopy height**, from the plant's monthly profile.
- Two horizontal lines at the species class's **survival** and **good-growth** thresholds on the level plane (the DTO carries both numbers). The legend names the plane: "Level plane at canopy height (1.2 m)".
- Direct-sun hours as a second series. The current month is marked. The six brightest months, on which the verdict is judged, are marked as the growing season.
- The tilted-plane value may appear as a small marker labelled "facing the window"; it is never the bars and never the basis of the verdict.
- **Estimates are labelled:** a footer "Light values are estimates" always; "Thresholds from an unreviewed species profile (estimate)" when the DTO says the profile is unreviewed; "Height not entered (estimate)" when the canopy height is a default.
- With no location set, the chart renders a short "Light not available: set your city in Settings" card instead.

### 6. Health timeline

A strip of dated photo thumbnails with a status ribbon and ticks for care events. Real household photos only: an image whose source is not a household photo is rejected with an error, so generated or edited images can never appear.

### 7. Composition and art

- Art library images are backdrops or illustrations only. All text and numbers are drawn by your code on top.
- Use only what the art library's `get()` returns; the library returns only assets the admin has approved. Never call any generation method.
- There is no renderer for care-message banners. Care messages carry no image.

### 8. Render cache

- Key: SHA-256 of the input DTO's canonical JSON (sorted keys, stable ordering) plus the theme version and the renderer's version. Files under the data directory's `render/` folder; one row per key in `render_cache` with the path and, once known, the Telegram file ID.
- A hit returns the stored path and file ID without drawing.
- **Missing files are regenerated on read:** if the row exists but the file does not (for example after a restore), draw it again from the DTO, write it to the same path, and keep the row. `forget_file_id(key)` clears a Telegram file ID the bot reports as invalid, so the next send uploads again.

### 9. API and registration

- One function per image taking a DTO and returning a path and an optional file ID, plus a small resolver that builds DTOs from IDs through Inventory, Photos, Care (last watering and care-event ticks), Tasks, Light, CareAdvisor and ArtLibrary, so callers pass only IDs.
- `render/__init__.py` exports `register(container)`, which binds the Render implementation.

## Acceptance criteria

1. The same DTO renders to a byte-identical file; any changed value, the theme version or the renderer version changes the key and the file.
2. A cache hit performs no drawing (asserted with a spy) and returns the stored path and file ID.
3. Deleting a cached file and requesting it again draws it once, writes a byte-identical file at the same path, and keeps the row. `forget_file_id` clears only the file ID.
4. Edge cases render without overflow or overlap (asserted on the layout spec: no text box leaves the canvas, no two text boxes intersect): no photo, a 40-character name, a room with no windows, 30 plants in one room, a plant with unknown species, all-zero light, five standing risks.
5. Room map orientation: with rotation 0 a window on wall B is drawn on the right edge and labelled E; with rotation 90 a window on wall A is drawn on the top edge and labelled E and the north arrow points left; with rotation 30 a window on wall C is labelled SW (210°).
6. Sun chart for a "Medium" class plant: the spec has lines at 1 and 3 mol/m²/day, the legend contains "Level plane at canopy height", the six brightest months are the ones marked, and the current month is marked. An unreviewed profile and a default height each add their estimate label; a reviewed profile with an entered height shows only the general footer.
7. Light verdict labels come only from {too dark, low, good, very bright}, and a scorch flag adds a separate warning on the plant card.
8. Text never comes from art: with the art-library fake returning nothing and returning an image, the text items in the spec are identical. With the fake holding only a pending (unapproved) asset for the species, the card uses the built-in placeholder.
9. The timeline rejects an image whose source is not a household photo.
10. No public function renders a care-message banner (asserted by inspecting the Render protocol implementation).
11. With no location, the sun chart renders the "not available" card and raises nothing.
12. Each renderer finishes in under 1.5 seconds on one core at its output size (state measured times).
13. The Render conformance suite from `tests/contracts/` passes against the real implementation, wired from `tests/render/`.
14. Sample outputs for the canonical sample household are written to a folder named in your report so the Lead and the owner can look at them. The font licence file is present. `make check-scope PKG=render` passes.

## Out of scope

Generating art (T43), sending images in Telegram and storing their file IDs from the bot side (T40, T50), interactive charts in the Mini App (T33), thumbnails of uploaded photos (the Photos service regenerates those).

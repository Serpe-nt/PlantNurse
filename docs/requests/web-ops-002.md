# web-ops-002: moving a plant turns an estimated height into an entered one

Filed by the web-ops Track Lead on 2026-12-03, from the T24 dev report.

**Needed.** A way to move a plant without restating its canopy height, so a height nobody entered stays `HeightSource.default` (an estimate). For example `PlacementInput.height_preset: HeightPreset | None = None` in `services.md`, where `None` keeps the current height, preset and source, with the same option on `PlacementIn` (`web-api.md` §10.9). The outdoor form has the same gap: `OutdoorSpotIn.canopy_height_m` is required (§10.10), so saving the facing or the distance of a plant whose height is an estimate cannot leave it an estimate; `canopy_height_m: float | None` (None keeps it) would close it.

**Why.** `PlacementInput` requires `height_preset`, and `Inventory.place` records the height it is given with source `preset` or `entered`. Dragging a plant in the room editor therefore records "a person entered this height" when nobody did, and every later surface (the light verdict, the sun chart, the plant card) stops labelling it as an estimate. `CLAUDE.md` and PLAN.md section 5.3 require estimates to stay labelled ("a height nobody entered" is an estimate). This changes what users see, so it may need the owner (PLAN.md section 13.7).

**Workaround in use.** T24 sends the height the editor shows. A plant whose height was an estimate is stored as entered after its first move. The editor shows "about 0.8 m, estimated" until then.

## Answer

Chief, 2026-12-03. **Accepted.** Settled by CLAUDE.md ("label estimates as estimates") and PLAN.md 5.3, so no owner question is needed. Commit c9600dc:
- `services.md`: `PlacementInput.height_preset: HeightPreset | None = None`; `place` with None keeps the current canopy height, preset and `height_source`, and validates the kept height like a given one.
- `web-api.md` §10.9: `PlacementIn.height_preset` is optional with the same meaning. §10.10: `OutdoorSpotIn.canopy_height_m: float | None = None`; None keeps the current height and source, and validation uses the current height.
- The domain type, the fake, `InventoryConformance` and the real `Inventory.place` are updated on `main`.
- Web-ops: after merging `main`, send `height_preset` only when the member changed the height, and make the outdoor form's height optional the same way.

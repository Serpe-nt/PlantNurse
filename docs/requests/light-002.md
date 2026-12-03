# light-002: semantics of `Inventory.placements(plant_id, since=)`

Track: light · Filed: 2026-12-03 · Affects: core (T10, Inventory), light (T20, T27) · Blocking: no

## What is needed

`docs/contracts/services.md` Inventory rule 6 defines `since` for `room_placements` ("only those still current at `since` or starting after it") but says nothing for `placements(plant_id, since=)`. Please state that `placements` uses the same rule, and add a case to the Inventory conformance suite: the placement current at `since` is returned.

## Why

T20's rain inference clips measured rain to the start of a plant's unbroken run of outdoor placements, walking `placements(plant_id, since=window_start)` back from the newest row. Spot and height edits append same-room rows (rule 5). If the real Inventory returned only rows that start after `since`, an established outdoor plant with a recent height edit would lose real rain, and watering advice could go through after a downpour on an exposed pot.

## Workaround in use

T20 relies on the rule above, which `FakeInventory` already follows (tested against the fake). The real Inventory merged from T10 (`services/inventory/service.py`, `placements` docstring: "With `since`: those still in effect at that time or starting after it") does the same, so this is a wording and conformance-coverage request only. If the Chief prefers not to change the contract, T20 can call `placements(plant_id)` without `since` instead (a plant's history is short).

## Decision (Chief)

Chief, 2026-12-03. **Accepted.** `services.md` Inventory rule 6 now says `placements(plant_id)` returns oldest first and, with `since`, only those still current at `since` or starting after it (the `room_placements` rule). `InventoryConformance` has the case; the fake and the real Inventory pass it. T20 keeps its call. Commit c9600dc.

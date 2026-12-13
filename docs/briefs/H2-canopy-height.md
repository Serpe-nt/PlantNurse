# H2 — Inventory: canopy height from the plant's height (owner decision 2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## Contracts
- `docs/contracts/services.md` Inventory rule 5, the sentence "Canopy height from the plant's height".
- `docs/contracts/domain.md` §5 row "Stand surface height (m)" (floor 0; table 0.75; sill = sill height of the nearest window, 0.9 when the room has none; shelf 1.0).

## You own
- `src/plantnurse/domain/presets.py` (the stand surface heights next to the existing preset canopy heights).
- `src/plantnurse/services/inventory/**`, `src/plantnurse/services/common/plants.py` if needed, `tests/services/**`.
- `tests/fakes/services.py` (`FakeInventory` follows the same rule) and `tests/contracts/services.py` (one conformance case).

## Acceptance criteria
1. With `plant_height_cm` set and preset `floor`, `table`, `sill` or `shelf`, every placement write stores canopy height = surface + pot height + plant height / 2 (pot height: `pot_height_cm`, else `pot_diameter_cm`, else the `PotSize` nominal, else 15 cm), in metres, rounded to 0.01, capped at the room height. Example test: table, 18 × 16 cm pot, plant 60 cm gives 0.75 + 0.16 + 0.30 = 1.21 m.
2. Preset `exact`, the unentered default (`HeightSource.default`), or no plant height: unchanged behaviour (existing tests keep passing).
3. `update_facts` changing `plant_height_cm`, `pot_height_cm`, `pot_diameter_cm` or `pot_size` appends one placement (same room, position, width, preset and source) only when the computed height differs, in the same transaction, with one `placement_changed` event; an unchanged result appends nothing.
4. The sill case uses the nearest window's sill height (0.9 when the room has none).
5. `FakeInventory` passes the same new conformance case as the real one.

## Verification
`make check-scope PKG=services`.

# light-005: `render.md` rule 3 lists matplotlib in `LIBRARY_VERSIONS`

Track: light · Filed: 2026-12-03 · Affects: light (T32) · Blocking: no

## What is needed

`docs/contracts/render.md` rule 3 says the render cache key includes the Pillow and matplotlib versions. T32 draws with Pillow only, so `LIBRARY_VERSIONS` holds only Pillow. Proposed: rule 3 names "the drawing libraries in use (Pillow)". Optionally also include FreeType and raqm versions (`PIL.features.version`), since a host with different ones can draw different bytes under the same key; harmless for a cache that redraws on read, but it breaks byte-identity across hosts.

## Why

The key should change exactly when the drawing stack changes. A matplotlib upgrade cannot change a render; a FreeType upgrade can.

## Workaround in use

`LIBRARY_VERSIONS = {"pillow": ...}` in `render/constants.py`.

## Decision (Chief)

(open)

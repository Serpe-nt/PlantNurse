# light-004: Meta image size is aspect-only; `ART_SIZES` exact-size rule

Track: light · Filed: 2026-12-03 · Affects: light (T43), `domain/art.py`, `docs/contracts/art.md` · Blocking: no (generation fails closed)

## What is needed

`docs/contracts/art.md` (rules 11 and 12) requires every provider result to match `ART_SIZES[kind]` exactly, and `ART_SIZES` lives in `domain/art.py`. Meta's image API documentation (read 2026-12-03, `https://dev.meta.ai/docs/api-reference/images/schemas`) says the `size` parameter is "converted into an aspect ratio only"; the image comes back at the generator's own resolution, which the docs do not state.

Proposed: either (a) set `ART_SIZES` to Meta's native sizes once the owner-approved live test (below) reports them, or (b) allow the art package to accept any result with the right aspect ratio (±1%) and at least the target size, then resize deterministically (Pillow, Lanczos) to `ART_SIZES[kind]` before the output check and storage. (b) keeps the renderers' layouts unchanged and survives a provider change.

## Why

With the current rule, if Meta's native size differs, every generation is recorded as failed and art never appears. Nothing breaks: renderers fall back to the built-in flat style.

## Workaround in use

T43 follows the contract and fails closed on a size mismatch. No resizing is done.

## Live check (needs the owner's approval: spends $0.01)

```
META_API_KEY=<key> uv run pytest tests/art/test_live.py --run-live -s
```

It generates one `backdrop:1` image, prints the requested and returned size, stores nothing, and fails if they differ.

## Decision (Chief)

Chief, 2026-12-03. **Option (b), accepted.** Commit 54b6723.

- `art.md` rule 11: a result is rejected when its aspect ratio is more than 1 % off that of `ART_SIZES[kind]` or it is smaller in either dimension.
- Rule 12: a result already at size is stored as the provider's bytes; any other accepted result is centre-cropped to the exact ratio, resized with Lanczos to `ART_SIZES[kind]` and stored as PNG (deterministic).
- The real art package, the fake (new "large" and "small" outcomes; "wrong_size" now has a wrong ratio) and `ArtLibraryConformance` changed together on `main`.
- The live check was not run: it spends money and needs the owner's approval. With option (b) no native size needs to be known first.

# Q5-render: QA round 5 fixes

Track: render. Every finding below was confirmed by an independent verifier (QA round 5, 2026-12-16). Fix each at its root, in the narrowest responsible place.

## You own
- `src/plantnurse/render/**`
- `tests/render/**`

## Read
`CLAUDE.md`, and the contracts each finding names (docs/contracts/). Contract lines marked "(QA round 5, 2026-12-16)" are new rulings for this round.

## Do
1. For each finding: reproduce it, fix it, and add a permanent regression test in your own tests folder that fails before the fix. A scratch test named below may be copied and adapted; the scratch folder `tests/e2e/qa5/` is deleted after this round, so nothing may import from it.
2. If you think a finding is wrong or its suggested fix breaks a contract, do not fix it: say so under Deviations, with the contract line.
3. Other agents fix other packages at the same time in this tree. Touch nothing outside your owned paths, and run only your package's checks.

## Acceptance
- Every finding below: fixed with a regression test, or argued under Deviations.
- `make check-scope PKG=render` passes.

## Findings
### render-1 (medium): Room map legend drops plant names and overlaps markers for 30 plants when light is unknown and scorch is set

File: src/plantnurse/render/roommap.py:244 · Contract: docs/contracts/render.md rule 13 (no two text boxes intersect, including 30 plants in one room) and rule 5 of Room map (legend lists number, name, verdict word)

What happens: In _legend, the name budget is avail = col_w - 2*r - 22 - text_width(suffix, size), where suffix is ' · <band word>' plus ' · scorch'. When the band is unknown ('light not available') and the plant has scorch set, the suffix alone is wider than the column, so ellipsize() is given max(avail, width of '…') and returns just '…'. Every such legend row then reads '… · light not available · scorch' with no plant name, so the user cannot tell which numbered marker is which plant. The legend text boxes also overlap the two-digit marker numbers of neighbouring rows. Only the scorch case was reproduced; the no-scorch unknown-light variant was not run.

Repro: Run tests/e2e/qa5/render/test_qa5_render_4.py (30 plants named 'Fern i', band None, scorch True, 6.0 x 5.0 m room). Also tests/e2e/qa5/render/test_qa5_render_3.py: 30 plants with valid positions, same band/scorch mix, room 6.0x5.0 and 3.0x2.5 m, fails on overlaps.

Scratch test (reference only; the folder tests/e2e/qa5/ is deleted after this round): tests/e2e/qa5/render/test_qa5_render_4.py

Finder's evidence: LEGEND_ENTRIES 30 COLS 3 ROWS 11; ENTRY '… · light not available · scorch' (x4 shown); NAMES_SHOWN 0; PROBLEMS ["overlap: '… · light not available · scorch' and '12'", "overlap: '… · light not available · scorch' and '13'", ...]. With band good and no scorch the same 30 plants show 'Fern 0 · good' and all 30 names, with no problems.

Verifier: I reproduced it. With 30 plants, band None and scorch, every legend row reads '… · light not available · scorch' and no name is shown. The suffix is wider than the column, so ellipsize returns only '…'. That breaks Room map rule 5 (the legend lists number, name and verdict word) and the no-overlap rule 13.

Verifier's evidence: Ran tests/e2e/qa5/render/test_qa5_render_4.py. It failed with 'assert 0 == 30' on names shown, and the entries were '… · light not available · scorch'. Cause: roommap.py:244 `avail = col_w - 2*r - 22 - text_width(suffix, size)`.

Suggested fix: Budget the name first, with a minimum width of several characters. Shorten the suffix when it does not fit: use a short band word, put 'scorch' as a marker glyph, or drop to one column when avail is below a minimum. Use fewer or wider columns for dense rooms. Then re-check the overlap problems with the 30-plant spec.

# I1-render: images drawn in the reader's language

Track: render (dev-sun). Part of the language work. Read `docs/briefs/I1-common.md` first: it holds the two-stage method and the rules that apply to this brief.

## You own
- `src/plantnurse/render/**`
- `tests/render/**`

## Read
`CLAUDE.md`, `docs/briefs/I1-common.md`, `docs/contracts/i18n.md` (all of it), `docs/contracts/render.md`.

## Do
1. Every `Render` method takes `lang: Language = Language.en` and draws every word of the image in it: labels, legends, titles, axis names, month and weekday names, "no data", verdict words, units words. The texts live in `render/theme.py` (`MONTHS`, `WEEKDAYS`, `VERDICT_WORD` and more), `card.py`, `roommap.py`, `chart.py`, `timeline.py`; find them all.
2. The language is part of the render input, so of the cache key, but the canonical input leaves the field out when it is `en`: every English cache key and every pinned hash stays the same (`i18n.md` §4 rule 4). Texts you get from other packages (risk texts, advice) you ask for in `lang` (`CareAdvisor` methods take `lang`).
3. Remove the logic on displayed text: `chart.py` compares `label == "Good growth"` and `roommap.py` does `.replace("Light ", "Sun path ", 1)`. Use codes instead.
4. Ukrainian runs 15–30% longer: every text still fits its box (wrap or shrink as the layout already does; no clipped or overlapping words). The fonts cover Cyrillic (DejaVu, checked).
5. A Ukrainian image is drawn once and cached under its own key.

## Baseline
Before you start (2026-12-16, after the Chief's foundation), your package's suite fails only where the foundation added something for you to implement. Existing tests allowed to change: none. Check yourself before you report: `git diff --numstat -- tests webapp` lists every test file you changed; a line count in the second column is a deleted or edited line.

## Acceptance
- Stage 1: the whole render suite passes with no existing assertion or pinned hash edited.
- Stage 2: each of the four images drawn in Ukrainian at its sizes; a test that every Ukrainian text fits its box; the sweep on the drawn words; English and Ukrainian keys differ for the same input; the English key equals the old one.
- `make check-scope PKG=render` passes.

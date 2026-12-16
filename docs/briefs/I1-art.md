# I1-art: The art disclosure in the reader's language

Track: sun. Part of the language work. Read `docs/briefs/I1-common.md` first: it holds the two-stage method and the rules that apply to this brief.

## You own
- `src/plantnurse/art/**`
- `tests/art/**`

## Read
`CLAUDE.md`, `docs/briefs/I1-common.md`, `docs/contracts/i18n.md` (all of it), docs/contracts/art.md (rule 17, conformance 14),docs/contracts/i18n.md (sections 1 to 4).


## Do
1. `ArtLibrary.disclosure` now takes `*, lang: Language = Language.en` (domain/art.py). Implement it in `art/service.py`: return `DISCLOSURE_TEXT[lang]` under the same condition as today. English output is unchanged.
2. Wire nothing else; the bot calls it.

## Baseline
`make check-scope PKG=art` passes at the start except the art conformance test `test_disclosure_and_portrait`, which now also asks for Ukrainian. Existing tests allowed to change: none.

## Acceptance
- The art conformance suite passes against the real service, including the Ukrainian disclosure.
- `make check-scope PKG=art` passes.

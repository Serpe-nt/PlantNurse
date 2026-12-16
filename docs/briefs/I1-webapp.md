# I1-webapp: Mini App screens in the member's language

Track: webapp (dev-web). Part of the language work. Read `docs/briefs/I1-common.md` first: it holds the two-stage method and the rules that apply to this brief.

## You own
- `webapp/**`

## Read
`CLAUDE.md`, `docs/briefs/I1-common.md`, `docs/contracts/i18n.md` (all of it), `docs/contracts/web-api.md` (§10.1 `MeOut`, §13 frontend rules).

## Do
1. A catalog module with the same keys in English and Ukrainian and a `t(key, params)` function, plus plural forms (`Intl.PluralRules` with `uk`: one, few, many). A vitest test checks key, placeholder and plural parity.
2. Every text in the Mini App's own code goes through `t`: about 330 strings in 27 files (`care/labels.ts` alone has about 100). English output stays the same.
3. The language comes from `/api/me` (`language`); there is no language switch in the Mini App. Dates and numbers through `Intl` with `en-GB` or `uk-UA`.
4. Server texts are shown as sent (the server composes them in the member's language).
5. Refusal codes shown as sentences (`webapp` error messages) are in the catalog too.
6. Ukrainian runs longer: check that buttons and labels still fit (wrap, no clipped text) at the narrow Telegram width.

## Baseline
Before you start (2026-12-16, after the Chief's foundation), your package's suite fails only where the foundation added something for you to implement. Existing tests allowed to change: none. Check yourself before you report: `git diff --numstat -- tests webapp` lists every test file you changed; a line count in the second column is a deleted or edited line.

## Acceptance
- Stage 1: every existing vitest passes with no existing assertion edited.
- Stage 2: tests rendering the main screens in Ukrainian; a sweep over the Ukrainian catalog for Latin words (except units and codes); the parity test.
- `make check-web` passes.

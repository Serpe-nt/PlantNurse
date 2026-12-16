# I1-web: Mini App API in the member's language

Track: web (dev-web). Part of the language work. Read `docs/briefs/I1-common.md` first: it holds the two-stage method and the rules that apply to this brief.

## You own
- `src/plantnurse/web/**`
- `tests/web/**`

## Read
`CLAUDE.md`, `docs/briefs/I1-common.md`, `docs/contracts/i18n.md` (all of it), `docs/contracts/web-api.md` (§10.1 `MeOut`, and each endpoint you touch).

## Do
1. `MeOut.language`: the member's language (`web-api.md` §10.1).
2. Every text the API returns that the server composes is in the requesting member's language: pass `lang` to `Engine.guarded_advice`, the `CareAdvisor` methods and the `Render` methods; any sentence the web package writes itself goes into a catalog.
3. Stored model-written texts the API returns (`i18n.md` §5 rule 6: diagnosis content, plan wording, decision reasons, comparison evidence, species notes and the rest) go through `Translations.show` for a Ukrainian member. Get `Translations` from the container like the other protocols.
4. Codes, ids and user-written text are returned as they are.
5. The webapp (`webapp/**`) has its own brief; do not edit it.

## Notes
- Call `Translations.show` only on text you read directly from `Health`, `DecisionStore`, `Inventory`, `Photos` or the AI protocols. Text from a `lang` method (engine, care, render) is already in the reader's language (`i18n.md` §5 rule 6, "Who calls show").
- With the fakes, engine and care texts come back marked "[uk] " in English. Your Ukrainian sweep may skip text carrying that mark, and only that.

## Baseline
Before you start (2026-12-16, after the Chief's foundation), your package's suite fails only where the foundation added something for you to implement. Existing tests allowed to change: none. Check yourself before you report: `git diff --numstat -- tests webapp` lists every test file you changed; a line count in the second column is a deleted or edited line.

## Acceptance
- Stage 1: the whole web suite passes with no existing assertion edited.
- Stage 2: for a Ukrainian member, each endpoint that returns composed text returns it in Ukrainian (with the fakes: the "[uk] " mark; `FakeTranslations` with a stored translation); `/api/me` returns the language; an English member's responses are unchanged.
- `make check-scope PKG=web` passes.

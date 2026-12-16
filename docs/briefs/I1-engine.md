# I1-engine: engine texts in the reader's language

Track: engine (dev-core). Part of the language work. Read `docs/briefs/I1-common.md` first: it holds the two-stage method and the rules that apply to this brief.

## You own
- `src/plantnurse/engine/**`
- `tests/engine/**`

## Read
`CLAUDE.md`, `docs/briefs/I1-common.md`, `docs/contracts/i18n.md` (all of it), `docs/contracts/engine.md` (§1 DTOs, the Engine protocol).

## Do
1. `Engine.guarded_advice(plant_id, *, lang=Language.en)` composes every display text of `GuardedAdvice` in `lang`: `Evidence.summary`, `Hold.reason`, `AdviceAlert.summary`, the amount and technique texts, and any other text in it. The texts live today in `engine/guards/wording.py`, `rules.py`, `advice.py` (`EVIDENCE_LEVEL_WORDS`) and nearby; find them all.
2. Texts that name a member keep the name standing alone in Ukrainian (for example "Ґрунт мокрий, сьогодні о 07:55 — Анна"); English stays exactly as now ("Soil reported wet today at 07:55 by Anna").
3. Leave stored text English and unchanged: `decisions.reason` and `guard_overrides` (`evaluation/decide.py`). The bot and the web show a stored reason through `Translations` (`i18n.md` §5 rule 6); nothing to do here for them.
4. Every caller inside the engine that feeds the AI prompt, a hash or a stored row keeps English (the default).
5. "day(s)" and every other count go through `Catalog.n`. Dates through `i18n.fmt_date`.

## Passing the language on
Where your code calls another package's method that takes `lang`, pass the reader's language on: `GuardedAdvice.technique` is `CareAdvisor.technique_for(plant_id, lang=lang).text`; risk and pest texts the same way. The fakes mark only at their own call, so show it with a test: with the fake, the "[uk] " mark from the callee arrives inside your Ukrainian output.

## Baseline
Before you start (2026-12-16, after the Chief's foundation), your package's suite fails only where the foundation added something for you to implement. Existing tests allowed to change: none. Check yourself before you report: `git diff --numstat -- tests webapp` lists every test file you changed; a line count in the second column is a deleted or edited line.

## Acceptance
- Stage 1: the whole engine suite passes with no existing assertion edited.
- Stage 2: `guarded_advice` in Ukrainian for a plant with a hold, an alert, a fact, an estimate and a member-named evidence line; the sweep finds no Latin word except names and units.
- `make check-scope PKG=engine` passes.

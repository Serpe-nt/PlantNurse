# I1-care: care advisor texts in the reader's language

Track: care (dev-core). Part of the language work. Read `docs/briefs/I1-common.md` first: it holds the two-stage method and the rules that apply to this brief.

## You own
- `src/plantnurse/care/**`
- `tests/care/**`

## Read
`CLAUDE.md`, `docs/briefs/I1-common.md`, `docs/contracts/i18n.md` (all of it), `docs/contracts/care-advisor.md` (§1 the text rule, §4 check wording, §8 report).

## Do
1. Every `CareAdvisor` method with a `lang` keyword (see the protocol in `plantnurse.domain.care_advisor`) composes its texts in `lang`: risk texts, technique, check wording (question, short, answers, method hint, the gnat note), best spot, pest protocol, recovery, upgrade suggestion, plan steps and standing labels, room patterns, the report headline and the report notice line.
2. The texts live in `care/wording.py` (`RISK_TEXT`, check rows, hints, `PATTERN_TEXT`, `REPORT_LINE`), `spots.py`, `technique.py`, `report.py` and nearby; find them all.
3. `latest_report(lang=...)` composes the headline from the report's own fields, not from a stored string (`i18n.md` §5 rule 7). A stored English headline may stay for old rows.
4. Leave untouched what feeds the AI prompt or a stored row: those callers use English (the default).
5. Composed-from-pieces texts must become whole catalog sentences: "{name} window N" (`spots.py`), "brighter"/"dimmer" spliced into a sentence (`spots.py`), month names (use `i18n.fmt_date`).
6. The English check-wording strings are normative (`care-advisor.md` §4): they stay byte-identical.

## Passing the language on
Where your code calls another package's method that takes `lang`, pass the reader's language on (`current_plan` reads `Engine.guarded_advice`: pass `lang`). The fakes mark only at their own call, so show it with a test: with the fake, the "[uk] " mark from the callee arrives inside your Ukrainian output.

## Model-written text inside your answers
A `lang` method returns every text in `lang`, including model-written text it passes on (`i18n.md` §5 rule 6, "Who calls show"): plan step wording and standing instructions from a rescue plan or diagnosis, species-profile notes in a technique, and the like. For a Ukrainian reader, care calls `Translations.show` on them itself. Get `Translations` from the container like your other dependencies (`care/deps.py`); in tests use `FakeTranslations` (`tests/fakes/ai_routes.py`).

## Baseline
Before you start (2026-12-16, after the Chief's foundation), your package's suite fails only where the foundation added something for you to implement. Existing tests allowed to change: none. Check yourself before you report: `git diff --numstat -- tests webapp` lists every test file you changed; a line count in the second column is a deleted or edited line.

## Acceptance
- Stage 1: the whole care suite and `CareAdvisorConformance` pass with no existing assertion edited.
- Stage 2: every method above in Ukrainian; the sweep finds no Latin word except names and units.
- `make check-scope PKG=care` passes.

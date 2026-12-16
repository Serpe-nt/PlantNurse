# I1: languages, rules for every brief

Owner decision 2026-12-16: every member picks English or Ukrainian; the bot and the Mini App follow it. The contract is `docs/contracts/i18n.md`; read all of it. Read `CLAUDE.md`, this file, your brief, and the contracts your brief names.

The foundation is in place (Chief): `plantnurse.i18n` (`Catalog`, `plural_category`, `fmt_date`, `fmt_number`, `labelled_estimate`), `Language` (`plantnurse.domain.enums`), `Member.language`, `Users.set_language`, `ScreenContext.lang`, `BotDeps.translations`, the `Translations` protocol (`domain/ai.py`), the `lang` keyword on the `Engine.guarded_advice`, `CareAdvisor` and `Render` methods, migration `0004` (`users.language`, `translations`), and the fakes. Fakes answer in English; asked for another language they prefix every display text with "[uk] " (`tests/fakes/lang.py`), so your tests can see that you passed the reader's language. `FakeTranslations` returns the English text unless a test stored a translation (`ai.translations.stored[(Language.uk, english)] = ...`).

Other agents change other packages in this tree at the same time. Until they finish, `make check` and some other packages fail; run only your own scope.

## How to work: two stages, in this order

**Stage 1: English only, nothing changes.**
1. Move every text a member reads that your package composes into a `Catalog` that your package owns: one `copy.py` per sub-package, or one per package (your choice; say which in the report). A catalog key is a stable dotted name. At this stage `uk` is a copy of `en`.
2. Every function that composes such text takes the reader's language (`lang: Language`) and gets the text from the catalog. Dates go through `i18n.fmt_date`, decimals through `i18n.fmt_number`, counts through `Catalog.n` (no hand-made "s"), the estimate label through `i18n.labelled_estimate`.
3. Run your package's whole test suite. **Every existing assertion and snapshot passes without being edited.** This proves English is byte-identical (`i18n.md` rule 3.2). If one cannot pass unchanged, stop and explain under Deviations; your brief may name the few that are allowed to change.

**Stage 2: Ukrainian.**
1. Write the Ukrainian side of every catalog. Use the glossary (`i18n.md` §7) for the core terms. Write natural, plain Ukrainian for a household, in the polite plural ("ви"), not word-for-word English. Plurals need `one`, `few` and `many`.
2. Names are never inflected (`i18n.md` rule 3.4): a member's or plant's name stands alone ("Анна: …", "— Анна", or in parentheses), never as the subject of a gendered verb, never in a grammatical case.
3. Tests, in your own tests folder:
   - each surface your package draws, drawn once in Ukrainian;
   - a sweep: every text your package draws in Ukrainian contains no word in Latin letters, except names, units, "OK", and codes your brief allows;
   - the reader's language reaches the parts you call (with the fakes: the "[uk] " mark shows up);
   - where your package has length limits, the limits tests in Ukrainian too.

## Rules
- English output is byte-identical. What goes into an AI prompt, a hash, a cache key or a stored row stays English (`i18n.md` rule 3.8).
- Draw in the reader's language, never the actor's.
- No logic on displayed text: never compare, search or edit a composed text (`i18n.md` rule 3.6). Where your package does this today, your brief names it; change it to codes.
- Callback data and identifiers never carry text.
- Logging is unchanged: identifiers and types only.
- Ruff accepts Cyrillic letters (`allowed-confusables` in `pyproject.toml`).
- Report in the format of `CLAUDE.md`. Under Result, give the number of catalog keys and say which modules still hold member-visible English, if any, and why.

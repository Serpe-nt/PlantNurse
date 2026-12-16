# I1-bot-core: bot plumbing, language setting, framework, screens, flows and insights

Track: bot (dev-bot). Part of the language work. Read `docs/briefs/I1-common.md` first: it holds the two-stage method and the rules that apply to this brief.

## You own
- `src/plantnurse/bot/ui/**`
- `src/plantnurse/bot/screens/**`
- `src/plantnurse/bot/flows/**`
- `src/plantnurse/bot/insights/**`
- `src/plantnurse/bot/middlewares/**`
- `src/plantnurse/bot/container.py`
- `src/plantnurse/bot/runner.py`
- `src/plantnurse/bot/registry.py`
- `src/plantnurse/bot/__init__.py`
- `tests/bot/framework/**`
- `tests/bot/screens/**`
- `tests/bot/flows/**`
- `tests/bot/insights/**`
- `tests/bot/middlewares/**`
- `tests/bot/snapshots/**`
- `tests/bot/conftest.py`

## Read
`CLAUDE.md`, `docs/briefs/I1-common.md`, `docs/contracts/i18n.md` (all of it), `docs/contracts/bot-framework.md` (§3 `ScreenContext`, §7, §9 helpers, §10 core screens).

This brief comes first among the bot briefs. Two more bot agents start after you finish (plants and chat; nudges); they use the shared vocabulary you add to `bot/ui`.

## Do
1. **Plumbing.** `ScreenContext.lang` is the language of the member the screen is drawn for: set it where the context is built (`bot/container.py` `screen_context`). Anything the bot draws for a member who is not the actor (another member's copy) is drawn in that member's language.
2. **Settings → Language** (`i18n.md` §6 rule 1): each member's own settings screen shows "Language: English" or "Мова: Українська"; the picker lists "English" and "Українська"; choosing calls `Users.set_language` and redraws settings in the new language.
3. **Commands and menu button** (`i18n.md` §6 rule 2): read the official Bot API docs (`core.telegram.org/bots/api`, setMyCommands with `BotCommandScopeChat`, setChatMenuButton with `chat_id`) and aiogram 3.34 docs before coding; do not rely on memory. After a language change, and at startup for every member whose language is not English, set that member's chat commands and menu button text in their language. English members keep the bot-wide ones (`runner.py`).
4. **Shared vocabulary in `bot/ui`.** Turn the shared words of `bot/ui` (`theme.py` task words, labels, `ESTIMATE_WORD`, button labels such as Back, Home, Done; `constants.py`; `nav.py`, `paging.py`, `out.py` texts) into catalog lookups with `lang`, as functions next to the existing names (for example `task_word(lang, kind)`). Keep every existing public English name working, unchanged, so the other bot sub-packages still build until their own agents move them. Write a short list of the new functions in your report; the next two bot briefs will use it.
5. Replace `labelled_estimate`'s text test (`theme.py`, `ESTIMATE_WORD in text.lower()`) with a flag the caller passes, or `i18n.labelled_estimate`; `fmt_date` callers in your paths use `i18n.fmt_date(lang, d)`.
6. Stages 1 and 2 of the common brief for `ui`, `screens`, `flows`, `insights`, `middlewares` (the stale-button line and the like) and `runner.py`. Texts from other packages are asked for in `ctx.lang` (`guarded_advice`, `CareAdvisor` methods, `Render` methods). Stored model-written texts you show (`i18n.md` §5 rule 6) go through `deps.translations.show`.
7. Limits (`tests/bot/snapshots/test_limits.py`): the same limits hold in Ukrainian; add the Ukrainian run for the screens you own.
8. The plants, chat and nudges sub-packages are not yours; do not edit them, even where they use `ui`.

## Notes
- Call `Translations.show` only on text you read directly from `Health`, `DecisionStore`, `Inventory`, `Photos` or the AI protocols. Text from a `lang` method (engine, care, render) is already in the reader's language (`i18n.md` §5 rule 6, "Who calls show").
- With the fakes, engine and care texts come back marked "[uk] " in English. Your Ukrainian sweep may skip text carrying that mark, and only that.

## Baseline
Before you start (2026-12-16, after the Chief's foundation), your package's suite fails only where the foundation added something for you to implement. Existing tests allowed to change: the four method stubs that mypy now rejects because the fakes' methods take `lang` (`tests/bot/insights/scenes.py` lines 79 and 148, `tests/bot/insights/test_card.py` line 84, `tests/bot/screens/test_screens.py` line 335) may change their signatures only. Check yourself before you report: `git diff --numstat -- tests webapp` lists every test file you changed; a line count in the second column is a deleted or edited line.

## Acceptance
- Stage 1: the whole bot suite passes with no existing assertion or snapshot edited.
- Stage 2: the settings picker test (choose Ukrainian, screen redraws in Ukrainian, `member_updated`); commands and menu button set per chat on a change (recorded by the fake transport); each core screen, flow and insights screen drawn in Ukrainian with the sweep; the "[uk] " mark reaches your calls to engine, care and render; limits in Ukrainian; a second member's copy drawn in that member's language.
- `make check-scope PKG=bot` passes.

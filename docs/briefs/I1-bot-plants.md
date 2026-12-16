# I1-bot-plants: plants and plant chat in the reader's language

Track: bot (dev-bot). Part of the language work. Read `docs/briefs/I1-common.md` first: it holds the two-stage method and the rules that apply to this brief.

## You own
- `src/plantnurse/bot/plants/**`
- `src/plantnurse/bot/chat/**`
- `tests/bot/plants/**`
- `tests/bot/chat/**`

## Read
`CLAUDE.md`, `docs/briefs/I1-common.md`, `docs/contracts/i18n.md` (all of it), `docs/contracts/bot-framework.md` (§9 helpers, §13), `docs/contracts/ai-routes.md` (Chat, what the bot shows).

I1-bot-core has finished: `ScreenContext.lang` is set, and `bot/ui` has the shared vocabulary with `lang` (its list is at the end of this brief). Use it; do not edit `bot/ui`. Another bot agent does `bot/nudges` at the same time.

## Do
1. Stages 1 and 2 of the common brief for `bot/plants/**` (about 150 texts; the biggest are `lazy.py`, `triage.py`, `intake.py`, `photos.py`, `edit.py`, `common.py`) and `bot/chat/**` (about 50, `chat/constants.py` and the chat screens).
2. Hand-made plurals (`photos.py` and the "N ..." sites) go through `Catalog.n`.
3. `plants/common.py` matches the literal "(estimate)" in text: change it to a flag or code (`i18n.md` rule 3.6).
4. Texts from other packages are asked for in `ctx.lang`. Stored model-written texts you show (diagnosis content, plan wording read from `Health`, decision reasons from `DecisionStore`, comparison evidence, species notes, identification results) go through `deps.translations.show` for a Ukrainian reader, and only those (`i18n.md` §5 rule 6).
5. Chat answers are written by the model in the asker's language already (the `ai` package); the bot's own chat texts (buttons, hints, suggestion cards, refusal and outage messages) come from your catalog.
6. Limits: the plant card, triage and chat screens stay within Telegram limits in Ukrainian; add the Ukrainian cases to your tests.

## Notes
- Call `Translations.show` only on text read directly from `Health`, `DecisionStore`, `Inventory`, `Photos` or the AI protocols.
- With the fakes, engine and care texts come back marked "[uk] " in English. Your Ukrainian sweep may skip text carrying that mark, and only that.

## Baseline
Your sub-packages' tests pass at the start. Existing tests allowed to change: none. Check yourself before you report: `git diff --numstat -- tests` lists every test file you changed.

## Acceptance
- Stage 1: the whole bot suite passes with no existing assertion or snapshot edited.
- Stage 2: every plants and chat screen and flow step drawn in Ukrainian, with the sweep; the "[uk] " mark reaches your engine and care calls; a stored AI text shown through `FakeTranslations` with a stored translation; limits in Ukrainian.
- `make check-scope PKG=bot` passes.


## Stored task texts

The care-composed English stored in task payloads (`risk_fix`, `photo_request` and `seasonal_advice` text, checkpoint wording) and the rescue wording copied into payloads is stored English (i18n.md §5 rule 6). Show it to a Ukrainian member through `deps.translations.show`. The Ukrainian apostrophe is ʼ (U+02BC); `Catalog` refuses any other.


## Shared bot vocabulary (from I1-bot-core; read, do not edit)

- Reader's language: `ctx.lang` in screens, or `rt.language(actor)` in handlers and jobs.
- These shared helpers take `lang` (default English): `cancel_button`, `page_row`, `chores_line`, `facing`, `next_action_text`, `tour_view`, `question_view`.
- Words already in `bot.ui.copy`: `line`, `task_word`, `task_in_sentence`, `waiting_for`, `status_word`, `light_word`, `action_word`, `chore_word`, `cadence_word`, `estimate_word`, `no_room_word`, `on_off`. Use them; do not repeat these words in your catalog.
- Slot entry labels (Home menu, card actions, room actions, Today actions, settings sections) go through `bot.ui.labels.slot_label`.
- The estimate label: `plantnurse.i18n.labelled_estimate(lang, text)`. The older `theme.labelled_estimate(text)` is English only; move your calls off it.
- A language change goes through `apply_member_menu(rt, chat_id, lang)` (already done by the Language screen).
- Your catalog is one `copy.py` per sub-package you own (`Catalog("bot.plants", …)` and so on).

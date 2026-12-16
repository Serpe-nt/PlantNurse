# I1-bot-nudges: care messages, reminders and alerts in each reader's language

Track: bot (dev-bot). Part of the language work. Read `docs/briefs/I1-common.md` first: it holds the two-stage method and the rules that apply to this brief.

## You own
- `src/plantnurse/bot/nudges/**`
- `tests/bot/nudges/**`

## Read
`CLAUDE.md`, `docs/briefs/I1-common.md`, `docs/contracts/i18n.md` (all of it), `docs/contracts/nudges.md` (§3 content, rule 7 report line, §4 pages, §6 paging), `docs/contracts/bot-framework.md` (§13 nudge sink).

I1-bot-core has finished: `ScreenContext.lang` is set, and `bot/ui` has the shared vocabulary with `lang` (its list is at the end of this brief). Use it; do not edit `bot/ui`. Another bot agent does `bot/plants` and `bot/chat` at the same time.

## Do
1. Stages 1 and 2 of the common brief for `bot/nudges/**` (about 100 texts: `render.py`, `sheets.py`, `singles.py`, `handlers.py`, `photo.py`, `constants.py`).
2. **Each copy in its reader's language.** A care message, evening reminder, urgent alert, admin notice and every sheet is drawn for each recipient in that member's language (`Users.member(...).language`), also when another member's tap redraws it. A Done by a Ukrainian member shows in English on an English member's copy, and the other way round.
3. **Report line** (`nudges.md` §3 rule 7, amended): draw it from `report_month` in the reader's language; never show the stored English `report_line`.
4. **Page sizing** (`i18n.md` §5 rule 10): pages are sized per reader in their language. A stored model-written text with no translation yet counts at 1.5 times its English length plus 40 units.
5. Composed-from-pieces texts become whole catalog sentences: `WAITING_FOR` inside "...since {date}" (`singles.py`), `CADENCE_ASK` and `CADENCE_ANSWERED` after a task name, the hand-made plurals (`render.py` `plural()`, "N more tasks", "Mark N waterings", `handlers.py`, `singles.py`).
6. Texts from other packages in the reader's language (`guarded_advice`, `check_wording`, `report_ready` and the rest take `lang`); stored model-written texts through `deps.translations.show`, and only those (`i18n.md` §5 rule 6).

## Notes
- With the fakes, engine and care texts come back marked "[uk] " in English. Your Ukrainian sweep may skip text carrying that mark, and only that.

## Baseline
Your sub-package's tests pass at the start. Existing tests allowed to change: none. Check yourself before you report: `git diff --numstat -- tests` lists every test file you changed.

## Acceptance
- Stage 1: the whole bot suite passes with no existing assertion or snapshot edited.
- Stage 2: a household with one English and one Ukrainian member: each gets the care message, evening reminder and an urgent alert in their own language; a tap by one member redraws the other's copy in the other's language; the report line in Ukrainian; paging and the limits in Ukrainian, including the worst case of rule 4; the sweep.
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

# Ukrainian: impact map (scout, 2026-12-16)

Read-only survey made before the language contract was written. Counts come from a scan and are approximate.

About 1,500 user-visible strings need translating. All counts below come from an AST/regex scan, so treat them as ±20%.

## 1. Bot strings

- **Where they live.** About 890 strings in about 50 modules. Only about 120 sit in the copy modules: `bot/ui/theme.py` (about 59 words), `bot/ui/constants.py` 12, `bot/chat/constants.py` 22, `bot/nudges/constants.py` 19, `bot/insights/constants.py` 17, `bot/plants/constants.py` 8.
- **The rest are inline**, and about 240 are f-strings. Largest modules: `plants/lazy.py` 67, `flows/settings.py` 38, `flows/rooms.py` 37, `nudges/sheets.py` 37, `plants/triage.py` 35, `nudges/render.py` 34, `insights/help.py` 33, `nudges/singles.py` 32, `plants/intake.py` 31.
- **Composed from pieces.** Word order and Ukrainian case will break these:
  - `WAITING_FOR` noun phrase inside "...since {date}" (`singles.py:92`)
  - `CADENCE_ASK` and `CADENCE_ANSWERED` appended after a task name
  - `ASSET_WORDS` "picture of {}"
  - `labelled_estimate`
  - engine's "{verb} {when} by {who}" (needs the instrumental case of a member name)
  - `SIDE_WORDS + " side"` (`plant_card.py:200`)
  - "{name} window N" (`care/spots.py:107`)
  - "brighter"/"dimmer" spliced into a sentence (`spots.py:331`)
  
  Recommendation: write it as "{who}: …" so names never need to be inflected.
- **Plurals.**
  - 8 hand-rolled `'s'` sites: `nudges/render.py:120` `plural()`, plus `:387` and `:413/415` ("N more tasks"), `screens/today.py:158`, `nudges/singles.py:140`, `nudges/handlers.py:436`, `plants/photos.py:80`, `screens/rooms.py:37`.
  - About 16 number+noun sites with no handling at all, e.g. `handlers.py:401` and `render.py:746` ("Mark N waterings"), `plants/__init__.py:99`, `plant_card.py:300`, `lazy.py:394`, `intake.py:135`, `engine/evaluation/decide.py:152` ("day(s)").
  - All of them need one/few/many forms.
- **Dates.** `fmt_date` (`theme.py:139`) uses strftime `%a`/`%b`, which are English names. The same logic is copied in:
  - `care/wording.py:108` and `month_name` (`%B`)
  - `engine/guards/wording.py:22`, `decide.py:84`
  - `insights/stats.py:72`, `insights/health_report.py:64`, `nudges/singles.py:128` and `:216`
  - `render/theme.py` (its own `MONTHS`/`WEEKDAYS`)
  
  Ukrainian needs two month forms: genitive in "1 грудня" and nominative in "грудень 2026".
- **Numbers and units.** 34 format specs (`:g`, `:.1f`, `:.2f`), plus ml, cm, mm, m/s, C, mol/m²/day and `$`. The decimal comma is a contract decision. Babel/ICU is not installed.
- **Escape and length.** `esc()` (`html.escape`) needs no change. `rendered_length` counts UTF-16 units, and Cyrillic is 1 unit per character, so no change there either. Ukrainian runs about 15–30% longer than English, so the page budgets must be measured with the member's language: `WALK_PAGE_CHARS` 3000, `NOTICE_RESERVE` 240, `CARE_LINE_MAX_UNITS` 200, `ITEMS_PER_PAGE`. `tests/bot/snapshots/test_limits.py` needs a Ukrainian run.
- **Callback data and text matching.** Callback data is codes only, so Cyrillic is never in it and the 64-byte limit is safe. No handler matches displayed button or message text. These spots do compare or edit displayed text:
  - `bot/ui/theme.py:136` `ESTIMATE_WORD in text.lower()`
  - `render/chart.py:198` `label == "Good growth"`
  - `render/roommap.py:354` `.replace("Light ", "Sun path ", 1)`
  - `plants/common.py:152` literal "(estimate)"
  - `triage.py:671` matches by emoji prefix, which is safe
- **Telegram-wide text.** `BOT_COMMANDS` (`domain/bot_framework.py:247`, Chief-owned), the menu button "Open app" (`bot/runner.py:208`) and `scripts/set_bot_profile.py`. These are per bot, not per member. I did not check per-language or per-chat scope in Bot API 10.5.

## 2. Other packages

- **engine, about 46 strings.** `Evidence.summary`, `Hold.reason` and `AdviceAlert.summary` are built in English (`engine/guards/wording.py`, `rules.py`, `advice.py`, `EVIDENCE_LEVEL_WORDS`). They contain member names and times. They go to the bot, to the web as raw `GuardedAdvice` (`web/screen_models.py:161`) and into the AI prompt's facts section (G). `decisions.reason` and `guard_overrides` store engine text, but neither bot nor web displays them. This text is outside the hashes: `state_hash` drops `guards`, and diagnose `facts_hash` uses only action, feed and hold kinds. The contract must choose:
  - **(a)** code plus parameters, rendered at the edge, or
  - **(b)** a text per language.
- **care, about 116 strings.** `care/wording.py` holds 77: `RISK_TEXT` (11 kinds × 2 texts), check rows, hints, `PATTERN_TEXT`, `REPORT_LINE`. Some are normative in care-advisor.md §4. Also `spots.py` 17 and `technique.py` 10. Risk text is looked up from the kind when read (`care/store.py:63`), which is good. `CheckWording` labels become bot buttons and are copied verbatim by web. `REPORT_LINE` is stored in the shared `nudges.content.report_line` row; render it from `report_month` instead.
- **render, about 97 strings.** `render/theme.py` 62, plus card, roommap, chart and timeline. **Fonts are fine:** DejaVuSans and Bold cover all 256 Cyrillic code points, including Є І Ї Ґ ґ and both apostrophes (checked with fontTools).
- **light** has docstrings only. **weather** verdicts are enums. LightBand words exist in three copies: `LIGHT_WORD`, render `VERDICT_WORD`, webapp `BAND_LABEL`.
- **nudges** content is codes, except `report_line`. It is rendered per recipient, so a per-member language works.
- **services** has about 4 strings, all error codes. **art/constants.py** has 26, on admin-only screens.
- **ai code text that members read:** `WATER_CORRECTION` and `FEED_CORRECTION` (`ai/guard_check.py:25-26`), appended to chat answers.

## 3. Mini App

- No i18n library (Preact only). About 330 strings in 27 files:
  - `care/labels.ts`, about 100 entries; its wording differs from the bot's `TASK_WORD`
  - `editor/messages.ts`, 40 reason and field codes
  - inline in `PlantDetail.tsx` 26, `editor/sheets.tsx` 23, `care/actions.ts` 20, `OutdoorSpot.tsx` 19
- **Dates.** `care/time.ts` pins `'en-GB'`, while `shell/format.ts` uses the device locale. Switch both to the member's language. `Intl` `uk-UA` handles genitive months, and `Intl.PluralRules('uk')` can replace `plural()`.
- **Server sends ready text:** `GuardedAdvice` text, `CheckWording` and `ResponseOption` labels (`screen_models.py:63-77`), risk texts, diagnosis, plan and review AI text, spot advice, heatmap bin labels (web-api.md:718) and the report headline.
- **Server sends codes:** status, kinds, bands, alert kinds, unavailable reasons and 422 `{field, reason}`.
- **Language source:** add `language` to `MeOut` in `web/api/me.py`. API responses have no ETag or Vary and the client fetches with `no-store`, so no HTTP cache needs a language key.

## 4. AI routes

| Route | Read by | Text fields | Cache |
|---|---|---|---|
| chat, general_chat | one member | streamed answer, summary | conversation per member (Chat rule 2) |
| identify | intake member | `common_name`, `health_observations`, `photo_advice` | analyses by image hash only, shared across members |
| species_profile | everyone | `watering_method`, `amount_guidance`, notes, signs, `toxicity.note` | `species_profiles` table, versioned, not in analyses |
| diagnose | everyone | summary, causes, actions, `do_not`, `what_to_look_for` | analyses; becomes tasks |
| rescue_plan (Opus) | everyone | summary, stage wording, `standing_instructions` | analyses |
| daily_decision | everyone | reason, `technique_hint`, question, `extra_tasks.note` | engine `input_hash` |
| photo_compare | everyone | evidence, `retake_hint` | analyses |
| weekly_review | everyone | working, change, `health_digest` | analyses |

- **Chat language.** `shared_v1.md:23` says "Answer in the language the person used". The requirement is the member's setting. The shared prompt (A) must stay byte-identical, so put the language in G or in the input. A session snapshot keeps its opening G, so a language change takes effect through a change note or at the next session.
- **Schema.** `wire_schema` forces `additionalProperties: false` with every property required, so a dict will not work. Use a fixed `Localized{en: str, uk: str | null}` model.
- **Keep English on every row.** `health_digest`, `standing_instructions`, the open diagnosis and hold reasons flow back into the dossier (B) and G. Feeding them back in English stops the dossier `text_hash` from forking.
- **Cache keys.** The household's language set must enter the analyses `cache_key` (§5.1) and the decision `input_hash`. A schema change moves `schema_hash`, so every cached row misses once.
- **Prompts and snapshots.** Seven R prompts say "Write in English": identify, species, diagnose, rescue, compare, decision_v2, review. Each needs a new version file. The route-table test and 12 `tests/ai/snapshots/wire_*.json` files change, plus 6 feature snapshot folders.
- **Cost.** Nothing changes while the household is English-only. With two languages, output tokens on diagnose, rescue and review rise roughly 60–90%. Existing species profiles need a backfill rule: regenerate lazily, or fall back to English.
- **Input bug.** `ai/species.py:60` folds names to ASCII via NFKD, so "Монстера" becomes empty and raises `ValidationFailed`. PlantNet `LANGUAGE="en"` and `GEOCODE_LANGUAGE="en"` are also English-only.

## 5. Data

- **Storage:** `UserRow` (`db/models/services.py:27`), with migration `0004` adding `language TEXT NOT NULL DEFAULT 'en'` as a plain ADD COLUMN, the way `0003` did.
- **Plumbing:** a `Language` enum, the `Member` DTO, a `Users.set_language`, member-settings writes in `services/people/service.py:280`, and the event at `domain/events.py:136`.
- **Household languages:** derive them from active members; no new column needed.
- **Telegram's language_code** is available in two places: `data["event_from_user"].language_code` in `bot/middlewares/actor.py`, and the initData `user` field in `web/auth.py`. Neither is needed, since new members start in English. `ScreenContext` (`domain/bot_framework.py:116`) needs a `lang` field.
- **Keys that must include language:**
  - render: add `language` to each `*Input` DTO; `cache_key` (`render/service.py:59`) and the stored `file_id` follow on their own
  - analyses key and decision `input_hash`: add the language set
- **Keys that need no change:** `nudge_pages` stores occurrence IDs and re-renders per member, and the dossier stays English.

## 6. Tests

- 3,325 Python test functions. About 1,364 assert lines contain English phrases: bot 572 in 70 files, ai 283, e2e 192, web 107, render 38, care 31.
- 8 bot screen snapshot files. 28 webapp test files with about 252 text checks. 34 test files import copy constants by name. `Member(` appears 7 times.
- **What stays valid:** if English is the default and the English catalogue is byte-identical, text assertions hold and a defaulted field keeps the `Member(` calls working.
- **What breaks anyway:** wire snapshots, the route table, scripted fakes (output models go from `str` to `Localized`), and the contract suites for Engine, CareAdvisor and Render if their signatures change.

## Proposed briefs

1. **Chief: foundation and contract (L).**
   - `Language` enum, migration `0004`, `Member.language`, `Users.set_language`, `ScreenContext.lang`, `MeOut.language`.
   - `plantnurse/i18n.py`: plurals (en, and uk one/few/many), dates with both month forms, numbers.
   - Rule: each package keeps its copy module, keyed by language.
   - Choose (a) or (b) for engine and care text, `Localized`, the AI cache keys, render input language, and the `report_line` code.
   - Update fakes and `BOT_COMMANDS`.
2. **bot (XL, split into 3):**
   - ui, theme, settings language picker, help and flows
   - plants and insights
   - nudges and chat, including the page budgets and a Ukrainian limits run
3. **web (S):** server text in the member's language, `/api/me`.
4. **webapp (M):** catalogue and `t()`, labels, messages, about 330 strings, `Intl` uk-UA.
5. **ai (L):**
   - new prompt versions, `Localized` outputs, keys including the language set, chat language in G
   - corrections, Cyrillic species input, the species backfill, snapshots
6. **render (S):** about 97 strings, the language input, fix the two text comparisons, check overflow.
7. **care (S–M):** about 116 strings. The Ukrainian wording of the normative §4 strings belongs in the contract.
8. **engine (S–M):** about 46 strings, Evidence/Hold/Alert, the decision hash.

A native speaker has to review about 1,500 strings; nobody owns that yet.

I did not check: the Bot API per-chat command scope, whether Cyrillic city search works with geocoding, and whether render layouts wrap or clip longer text. Risk: the ASCII folding of species names makes the AI path fail for Ukrainian plant names even before any translation work.

### Critical Files for Implementation
- /home/vaka/projects/plantnurse/docs/contracts/ai-routes.md
- /home/vaka/projects/plantnurse/src/plantnurse/bot/ui/theme.py
- /home/vaka/projects/plantnurse/src/plantnurse/engine/guards/wording.py
- /home/vaka/projects/plantnurse/src/plantnurse/db/models/services.py
- /home/vaka/projects/plantnurse/webapp/src/care/labels.ts
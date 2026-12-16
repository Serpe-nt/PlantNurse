# I1-ai: translate once, cached; chat in the asker's language

Track: ai (dev-ai). Part of the language work. Read `docs/briefs/I1-common.md` first: it holds the two-stage method and the rules that apply to this brief.

## You own
- `src/plantnurse/ai/**`
- `tests/ai/**`

## Read
`CLAUDE.md`, `docs/briefs/I1-common.md`, `docs/contracts/i18n.md` (all of it), `docs/contracts/ai-routes.md` (route table, §3 wire rules, §4 prices, Chat, §12 jobs), and load the `claude-api` skill before writing SDK code.

## Do
1. **Route `translate`** (`i18n.md` §5 rule 3), the thirteenth `ROUTES` entry (`Route.translate` exists in `domain/enums.py`): model `claude-haiku-5-5`, effort `low`, structured output, no cache marker, no `fallbacks`, a new prompt file `translate_v1.md` whose first line is `# route: translate`. The glossary (`i18n.md` §7) is in the prompt. Input items `{id, text}`; output items `{id, text}`. All the validation of rule 3: batch limits, whole-batch rejection, the per-item length and token checks, retry once alone, at most 3 tries per batch. Ledger and spend checks as for every route. Wire snapshot for the new route.
2. **`Translations`** (`domain/ai.py`), provided on the container by `ai.register`: `show` and `request` as in rule 5; the table `translations` (rule 4; migration `0004` made it; the row model `TranslationRow` is in `db/models/ai.py`); `GLOSSARY_VERSION` constant; a job `ai.translate` that sends queued texts in batches and does nothing (no API call) when the queue is empty.
3. **Eager queue** (rule 5): when the `ai` package stores or returns a model-written text listed in rule 6 and the household has an active member whose language is Ukrainian (`Users.members()`), queue it at once.
4. **Chat** (rule 1): for a Ukrainian asker, the opening G gets the line "Reply in Ukrainian."; the session snapshot records the language; when the member's language differs from the snapshot, the next request carries a change note with "Reply in Ukrainian." or "Reply in English." The byte-prefix rule holds. Rolling summaries stay English.
5. `WATER_CORRECTION` and `FEED_CORRECTION` (`ai/guard_check.py`) come from a catalog in the asker's language.
6. **English-only households are untouched:** every existing wire snapshot stays byte-identical; no `translate` call; `general_chat`, `chat` and every other request unchanged for an English asker.
7. The arrange hooks `store_translation` and `queued_translations` for the real implementation, and `TranslationsConformance` (`tests/contracts/ai_routes.py`) wired against it in your tests.

## Baseline
Before you start (2026-12-16, after the Chief's foundation), your package's suite fails only where the foundation added something for you to implement. Existing tests allowed to change: `tests/ai/audit/test_all_routes.py` (driver table), `tests/ai/test_gateway_routes.py`, `tests/ai/test_structured.py`, `tests/ai/test_fence_untrusted_input.py` and `tests/ai/test_wire_snapshots.py` may gain the `translate` route; nothing else in them changes, and no existing snapshot file changes. Check yourself before you report: `git diff --numstat -- tests webapp` lists every test file you changed; a line count in the second column is a deleted or edited line.

## Acceptance
- `TranslationsConformance` passes against the real implementation.
- Tests for each rejection case of rule 3 (missing, repeated or unknown id; bad `stop_reason`; empty or over-long item; placeholder or number mismatch), the retry-once-alone, the 3-try cap, the glossary version change, the eager queue (only with a Ukrainian member), the empty-queue job making no call, the Ukrainian chat line and change note, and the corrections in Ukrainian.
- Every existing wire snapshot passes unedited; one new snapshot for `translate`.
- `make check-scope PKG=ai` passes. Do not run `live` tests.

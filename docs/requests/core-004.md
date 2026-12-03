# core-004: nudges.md planning prerequisite wording (T37)

Filed by the core Track Lead on 2026-12-03, from the T37 review. Wording only; no behaviour change requested.

## Needed

`nudges.md` §2 rule 2 says planning for a date checks `DecisionStore.all_covered`. T37 instead treats a date's evaluation as complete when the engine's `completed:<date>` key exists in `package_state` (namespace `engine`). Please let the contract say "after `evaluation_completed` for that date (the engine's completed marker)", or confirm the current wording stands.

## Why

T30's `complete_if_covered` writes that key with `set_if_absent` and emits `evaluation_completed` in the same transaction, only after the date's `engine.evaluate` run has started and `all_covered` first holds (`engine.md` §3 rule 6). So the key means exactly "evaluation completed for that date", and a handler of the event always sees it. Re-checking `all_covered` on every planning event recomputed every plant's input hash and made planning slow (the onboarding simulation took minutes). Both are inside the engine package; no other package reads the key.

## Workaround in use

T37 reads the key (`plantnurse.engine.constants.COMPLETED_KEY_PREFIX`). A plant added after completion is evaluated at once by T30 and does not reopen the date.

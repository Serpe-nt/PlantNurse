# Q7-care-queue: queue care's stored payload text for translation at once

You own: `src/plantnurse/care/deps.py`, `tests/care/test_q7_queue.py` (new).

Read: `docs/contracts/i18n.md` §5 rules 4 to 6 and rule 8.

## Problem
care stores English text in task payloads (`payload["text"]`): `risk_fix` (care/risks.py), `seasonal_advice` (care/spots.py), `photo_request` (care/recovery.py). All three are created through `Deps.occurrence` in `care/deps.py`. The bot now shows that text through `Translations.show`. Nobody queues it when it is written, so a Ukrainian member's first sheet shows English, and `tests/e2e/test_i1_sweep.py::test_every_state_in_one_household_reads_in_ukrainian` fails with Latin words ("Check whether the pot is too small…") on risk-fix sheets. The `ai` package already queues its model-written texts at once (`ai/wiring/translation.py` `queue_at_once`), and i18n.md §5 rule 5 now says care does the same for payload text when it creates the task.

## Fix
In `Deps.occurrence`, after the task is created: when the payload has a non-empty string `"text"`, call `Translations.request(lang, [text])` for every language other than English that a member of the household reads (`Users.members()`, each member's `language`). Do nothing when no `Translations` or no `Users` is registered, or when every member reads English (rule 8: an English-only household makes no translate calls). A repeat create (same idempotency key) may queue again; `request` ignores texts that already have a row. `request` only writes a queue row and never calls a model; let its errors propagate as other writes do. Do not use a bare except.

## Addendum (Chief, after the first round)
The sweep sets the members' language after the first daily run, so the risk-fix tasks made then were never queued; a member who switches language in real use hits the same gap. i18n.md §5 rule 5 now also says: on `member_updated`, care queues the payload texts of the open tasks in that member's language when it is not English. Add a care subscriber for `MemberUpdatedEvent` (register it in care's `register`): read the member through `Users` (a removed or unknown member, or English: nothing), collect the open occurrences of every active plant through `Inventory` and `Tasks.open_for_plant`, take each non-empty string `payload["text"]`, and call `Translations.request(lang, texts)` once. Tolerate a repeat. You now also own care's `register` module and the subscriber's module.

## Acceptance criteria
0. A member switching to Ukrainian queues the payload texts of tasks that were open before the switch (test). Switching to English queues nothing.
1. A Ukrainian member in the household: creating a risk-fix (or seasonal) task queues its payload text for Ukrainian. Test with the real `SqlTranslations` or the fake in tests/fakes, whichever the care tests already wire; assert a queued row or a recorded request.
2. English-only household: no request.
3. `uv run pytest -q tests/e2e/test_i1_sweep.py` passes (it is slow, about 3 minutes; run it once at the end).
4. `make check-scope PKG=care` passes.

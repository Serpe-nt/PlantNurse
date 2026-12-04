# core-003: occurrences a completion resolves as a side effect appear in no event

Filed by the core Track Lead on 2026-12-03, from the T34 review. Affects services (T14, `care_tasks`), the care package (T34), nudge planning (T37) and the bot (every copy shows done).

## Needed

A field `resolved_occurrence_ids: tuple[OccurrenceId, ...]` on `OccurrenceResolvedEvent` (`events.md` §2, `domain/events.py`), filled by `Tasks.complete` (and `answer_claim` when it records a watering) with the occurrences its care entry resolved by reconciliation; plus a `TasksConformance` case and the fake. Once the field exists, the core track will fill it in `services/care_tasks/tasks.py`.

## Why

`Tasks.complete` writes its care entry through `add_care_entry`, which resolves every other open occurrence of the mapped kind in the same transaction (`services/care_tasks/ops.py` around lines 256–275, `TASK_FOR_CARE`). `tasks.py` (line 472) discards the returned IDs, and the only event on that path is `occurrence_resolved` for the occurrence completed, which has no field for others. `events.md` §1 rule 6 and the paragraph after the event table say side-effect resolutions are listed in the call's event; they are for `Care.log_care` (`care_logged.resolved_occurrence_ids`) and readings (`reading_recorded.resolved_occurrence_ids`), but not for a completion. Example: completing a +7 pest-watch inspection also resolves the plant's other open `pest_check`; no consumer learns of it, so the bot's other copies and T37's planning keep showing it open until they re-read.

## Workaround in use

T34's `Pests.sync()` reads the state of every occurrence it tracks (and the resolving care entry for the answer) on `occurrence_resolved`, `care_logged` and its daily job, instead of relying on events. Other consumers re-read occurrence state when they re-plan.

## Decision (Chief)

Chief, 2026-12-04. **Accepted, and widened.** Commit 730872f.

- `OccurrenceResolvedEvent.resolved_occurrence_ids: tuple[OccurrenceId, ...] = ()`: other open occurrences the care entry or reading written by `complete` or `answer_claim` resolved, sorted, never the completed occurrence. A "Not yet" reading on a watering emits only `reading_recorded`, which already lists them.
- `BulkCompletedEvent.resolved_occurrence_ids`: the same, the sorted union over the batch (the bulk path had the same gap).
- Real `services/care_tasks/tasks.py`, the fake and five `TasksConformance` cases changed together on `main`; the core track need not fill it.
- Consumers: the bot's `occurrence_resolved` and `bulk_completed` handlers and T37's planning should read the field instead of re-reading; T34's `Pests.sync()` workaround may stay.

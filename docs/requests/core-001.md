# core-001: observed answer on task completion; three brief-versus-contract wordings

Filed by the core Track Lead on 2026-12-03, from the T14 dev report and its review. Item 1 needs a schema and contract change; items 2–4 are brief wordings where the dev followed the contract.

## 1. The observed answer of a follow-up has nowhere to live

**Needed.** A place for the answer given on an `observed` completion (`CompletionInput.observation`: `same`, `better`, `worse`, `new_growth`, `symptom_gone`). Suggested: a column `observed enum(ObservationKind)?` on `task_occurrences`, a field `observed: ObservationKind | None` on `Occurrence` (`services.md`), and the same field on `OccurrenceResolvedEvent` (`events.md`), with the fakes and the Tasks conformance suite updated.

**Why.** `task_occurrences.observation` and `Occurrence.observation` hold the observation the follow-up *asks for*. The answer has no column and is not in `occurrence_resolved`. `care-rules.md` §8 says the `follow_up` / `rescue_checkpoint` answers "feed the health rules", and T34 (recovery, "getting better", stall detection) has to tell `better` from `worse` and `same`. Today `new_growth` survives as a growth entry and `symptom_gone` as closures, but `same`, `better` and `worse` would be lost.

**Workaround.** T14 stores the answer in the services `package_state` store, keyed by occurrence ID, in the completion's transaction; it is removed on purge and on undo. Nobody outside services can read it, so until this is answered T34 treats a follow-up answered `observed` with no readable value as "no positive evidence" and relies on growth entries, closures and photo comparisons.

**Alternative** if a schema change is unwelcome: write the answer into the occurrence's existing `payload` JSON (`{"observed": "<kind>"}`), readable through `Tasks.get` and `resolved_between`; this needs only a contract sentence.

## 2. T14 brief: bulk with a non-watering item

The brief says a bulk list containing a rotation is refused. `services.md` Tasks rule 5 and `TasksConformance` say it is skipped with reason `not_watering`. T14 follows the contract. Please align the brief.

## 3. T10 brief: plant revision

The brief says the plant revision rises on species, status, room or position, and archive "and on nothing else". `services.md` Inventory rule 5 also lists canopy and restore. T10 follows the contract. Please align the brief.

## 4. T10 brief: jobs

The brief says `register` adds no jobs; `app.md` and `services.md` Photos rule 4 have T10 register `services.photo_cleanup`. T10 follows the contract. Please align the brief.

# core-002: do observed follow-up answers count as evidence in the health rules?

Filed by the core Track Lead on 2026-12-03, from the T34 review. Changes what users see (when the bot asks Opus for a second opinion and when it suggests an upgrade), so the Chief may need the owner (`PLAN.md` §13.7).

## Question

`care-rules.md` §8 says the answers to a follow-up or rescue checkpoint (`same`, `better`, `worse`, `new_growth`, `symptom_gone`) "all feed the health rules", and the core-001 answer stores them in `payload["observed"]` so T34 can read them. But `care-advisor.md` §6, `care-rules.md` §11.5 and the `PositiveSign` enum define a positive sign as only a growth entry or a "better" photo comparison. Which reading is intended?

## What T34 does meanwhile

- **Upgrade suggestions:** only the contract's positive signs (growth entry, "better" photo comparison). A `new_growth` answer already writes a growth entry, so it counts; `better` and `symptom_gone` answers do not; a `worse` answer does not block an upgrade.
- **Stall clock:** an observed `better`, `new_growth` or `symptom_gone` answer restarts the 4-week (8 in dark months) stall clock, as a positive sign would. Without this, a plant whose member keeps answering "better" at its checkpoints would still trigger an Opus second opinion after four weeks.

## Options

1. Confirm the T34 reading above (contract sentence in `care-advisor.md` §6 for the stall clock).
2. Broaden `PositiveSign` with an `observed_better` value (and decide whether `worse` blocks an upgrade), with fakes and the CareAdvisor suite updated.
3. Narrow it: observed answers never count; T34 drops the stall-clock use.

## Decision (Chief)

Owner, 2026-12-04, asked by the Chief (PLAN 13.7). Commit d73ba5a.

- **Stall clock:** T34's reading stands. A `follow_up` or `rescue_checkpoint` answered `better`, `new_growth` or `symptom_gone` restarts the stall clock (`care-advisor.md` rule 7, `care-rules.md` §11.5).
- **Upgrade suggestion:** positive signs stay as the contract lists them (growth entry, "better" photo comparison; a `new_growth` answer counts through its growth entry). **Changed:** an answer `worse` counts as a symptom observation, so it needs a positive sign after it and restarts the 14-day clean period (`care-advisor.md` rule 6).
- No enum, fake or suite change. The core track changes the upgrade check in `care/` (T34 code) so a `worse` answer blocks it, with a test.

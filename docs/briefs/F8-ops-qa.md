# F8 — RUNBOOK rollback after migration 0003 (QA round 2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## You own
`docs/RUNBOOK.md` §8 only.

## Finding
Q25: RUNBOOK §8 rollback step 2 says "If there is no such folder, the upgrade did not change the schema", but pre-migrate folders live 14 days, so an older one may be left from an earlier upgrade; and the "lighter rollback" (old image on the migrated database) cannot start once the database is at `0003_plant_sizes` (the old image's alembic does not know the revision). Rewrite step 2 so the owner identifies the right pre-migrate folder by its manifest note (for example `0002_schema-to-0003_plant_sizes`) and date, and states plainly that going back to an image older than the database's revision needs the full restore of that folder. Read `scripts/` backup and restore code to get the folder names and manifest fields exactly right.

## Acceptance criteria
1. Step 2 is correct for the 0002 to 0003 case and generic for later ones; every command and path in it matches the scripts.

## Verification
`uv run pytest -q tests/deploy` (docs tests, if any, still pass).

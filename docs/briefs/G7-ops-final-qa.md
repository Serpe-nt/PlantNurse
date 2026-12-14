# G7 — RUNBOOK §8 wording, final QA round (2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## You own
`docs/RUNBOOK.md` §8 only.

## Finding
W4: §8 step 2. The listing command's grep shows only `created_at` and `note`, but the Success line asks the owner to check `"reason": "pre-migrate"`: add `reason` to the pattern. "created_at … minutes or hours ago, not days" misleads when a problem is noticed days later: say the folder made at the time of the section 7 step 5 `docker compose up -d`. With no `-pre-migrate` folder the glob stays literal and grep prints "No such file": make the command print a clear "no pre-migrate folders" line instead (or say what that output means). Keep every path and name matching `src/plantnurse/db/backup.py`, `migrate.py` and `scripts/restore.py`.

## Verification
`uv run pytest -q tests/deploy`.

# web-ops-001: backup function gaps found by T41

Filed by the web-ops Track Lead on 2026-12-03, from the T41 dev report. All items are in Chief-only files or another track's package; T41 changes none of them.

## 1. Backup sub-directories are not mode 700

**Needed.** `plantnurse.db.backup.create_backup` sets mode 700 on every directory it creates inside a backup.

**Why.** `target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)` (`src/plantnurse/db/backup.py` line 123) applies the mode only to the last directory; `photos/` and `art/` inside a backup come out 755. PLAN.md section 12 and the T41 brief say directories 700. The backup's top directory is 700, so nothing is reachable by other users today.

**Workaround.** None needed for safety. `tests/deploy/test_backup.py::test_every_directory_in_a_backup_is_mode_700` is `xfail(strict=True)` and will start failing, as a reminder, once this is fixed.

## 2. A file that vanishes during a backup fails the whole backup

**Needed.** `create_backup` skips a blob that disappears between listing `photos/` or `art/` and hard-linking it, instead of raising `FileNotFoundError`. Alternatively, the core track's photo store (T10) and the light track's art store (T43) write temporary files outside `photos/` and `art/`, and the contract says so.

**Why.** A temporary file renamed into place while the nightly backup runs makes that night's backup fail. The release acceptance (PLAN.md section 16, item 4) takes a backup while a photo is being added.

**Workaround.** `tests/deploy/test_backup.py::test_a_file_that_vanishes_while_the_backup_runs_does_not_fail_it` is `xfail(strict=True)`.

## 3. Blob file mode (for the core and light tracks)

**Needed.** The photo store (T10) and the art store (T43) create blob files with mode 600.

**Why.** A hard link shares its inode's mode, so a backup's hard-linked blob is only 600 if the live blob is. `create_backup` also calls `os.chmod(target, 0o600)` on the link, which changes the live file's mode too; harmless if the store already uses 600.

**Workaround.** T41's test helper writes blobs with 600.

## 4. `PLANTNURSE_TAG` default disagrees

**Needed.** One default for the image tag. The T41 brief says `compose.yaml` uses `${PLANTNURSE_TAG:-current}`; `docs/contracts/config.md` and `.env.example` say `latest`.

**Workaround.** `compose.yaml` follows the brief (`current`); `.env` copied from `.env.example` sets `latest`, so a normal deploy uses `latest`, and the runbook is written for that. Rollback with `PLANTNURSE_TAG=previous docker compose ...` works either way.

## Answer

Chief, 2026-12-03. All four settled in commit 9953961 on `main`.

1. **Accepted.** `create_backup` now makes every directory inside a backup mode 700 (`app.md` §9 rule 2). After merging `main`, remove the `xfail(strict=True)` marker from `test_every_directory_in_a_backup_is_mode_700`: it passes now, so a strict xfail fails.
2. **Accepted.** A file that disappears between listing and linking is skipped and not counted (`app.md` §9 rule 2). Remove the `xfail` marker from `test_a_file_that_vanishes_while_the_backup_runs_does_not_fail_it` too.
3. **Accepted as a contract rule.** The data-directory section of `app.md` now says the photo and art stores write their files with mode 600. The core track (T10) and the light track (T43) follow it. `create_backup` does not chmod hard links, so it never changes a live file's mode.
4. **`latest`**, as `config.md` and `.env.example` say; the contract wins. The T41 brief now reads `plantnurse:${PLANTNURSE_TAG:-latest}`. Change `compose.yaml` to match.

# Backup cron backs up its own stack (2026-12-19)

**What shipped:** `scripts/backup_cron.sh` now works out its stack from where it lives instead of the hard-coded `/opt/luran`. Branch `fix/backup-cron-deploy-dir`.

**Why:** CD installs the same script and a 02:00 cron on each environment (`cd.yml`, both deploy jobs). The staging copy lives in `/opt/luran-staging/scripts/` but read `/opt/luran/.env` and dumped container `luran_db`, so on a host holding both stacks it backed up the production database a second time and the staging database (`luran_staging_db`) was never backed up. Found 2026-12-19 while deploying the renderer.

**How:**
| Change | Effect |
|---|---|
| `DEPLOY_DIR` = directory above `scripts/` (override: `LURAN_DEPLOY_DIR`) | the copy in `/opt/luran` is unchanged (still production); the copy in `/opt/luran-staging` reads staging's `.env` and dumps `luran_staging_db` into `/opt/luran-staging/backups` |
| file prefix = `COMPOSE_PROJECT_NAME` unless it is `luran` | production files keep the name `luran_backup_*.sql.gz`; staging files are `luran_staging_backup_*.sql.gz`, so dumps never mix in a shared cloud folder and retention (30 days) and the summary count only touch the stack's own files |

**Verification:** `bash -n`; run from a temp stack dir with no `.env` -> error names that dir's `.env`; with a staging `.env` -> targets `luran_staging_db` (docker stubbed out by its absence). CI.

**Operate / roll back:** takes effect on staging at its next deploy (CD copies the script), on production at the next promotion. Nothing to run by hand. Check on the VPS next morning: `ls -lt /opt/luran-staging/backups | head` and `tail /opt/luran-staging/backups/backup.log`. Revert the PR to go back.

**Follow-ups:** staging's cloud upload follows its own `.env` (`ENABLE_CLOUD_BACKUP`); decide whether staging should upload at all. Old production-named files in `/opt/luran/backups` are untouched.

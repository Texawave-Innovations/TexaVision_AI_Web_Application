# Database backup and restore

## Backup (read-only on the database)
```powershell
powershell -File scripts\backup-db.ps1            # -> backups\texavision_<timestamp>.dump (custom format); keeps the newest 14
```
Reads `DATABASE_URL_SYNC` from `backend\.env` (never printed). Schedule it with Windows Task Scheduler (daily). `backups\` is git-ignored: copy dumps off the machine. Also back up `backend\.env` (secrets, `CREDENTIAL_ENCRYPTION_KEY` - without that key stored camera passwords cannot be decrypted) and `backend\data\snapshots`.

## Restore (never overwrites the live database)
```powershell
powershell -File scripts\restore-db.ps1 -Dump backups\texavision_<timestamp>.dump -TargetDb texavision_restore
```
The script refuses to restore over the live database name. The DB role needs `CREATEDB` (or create the empty target database as the postgres admin first). Verify the copy (it prints the organizations row count), then either point `DATABASE_URL`/`DATABASE_URL_SYNC` at it, or: stop the app, rename databases as the postgres admin (`ALTER DATABASE texavision RENAME TO texavision_old; ALTER DATABASE texavision_restore RENAME TO texavision;`), start the app, check `/api/v1/health/ready`.
After restoring an older dump run `alembic upgrade head`.

## Verified on this machine (2026-12-04)
Backup of the live database succeeded (dump ~115 KB). Restore into the scratch database `texavision_test` succeeded (28 organizations, matching the source). Creating a brand-new target database failed because the `texavision` role lacks `CREATEDB` - the script now reports this clearly; create the target as admin first.

Fresh-database restore WAS then verified on an isolated throwaway PostgreSQL 16 instance (separate data directory and port, the live server untouched): a new dump (`backups\\texavision_<timestamp>.dump`) was restored into a brand-new database and all 24 table row counts matched the live database, `alembic_version` 0007.

## Scheduling and verification (added)
`scripts\backup-db.ps1` now lists the archive after writing it and fails if it is unreadable. Daily automatic backups: `powershell -File scripts\schedule-backup.ps1 -Time 02:30 -Keep 14` (add `-WhatIf` to preview, `-Remove` to delete the task). The script prunes only `texavision_*.dump` files beyond `-Keep`.

# db-backup-runner

## Purpose
Take a verified backup of a SQLite or PostgreSQL database, then keep only the newest copies so the
backup folder doesn't grow forever. It always shows its plan first and only creates or deletes
anything when you add `--apply`.

## Install
No dependencies beyond Python 3.11+. PostgreSQL backups need `pg_dump` and `pg_restore` (they come
with the PostgreSQL client tools).

## Usage
```
python db_backup_runner.py --sqlite shop.db --dest backups --keep 7                # plan only
python db_backup_runner.py --sqlite shop.db --dest backups --keep 7 --apply
python db_backup_runner.py --sqlite shop.db --dest backups --compress --max-age-days 30 --apply
python db_backup_runner.py --postgres shop --dest /var/backups/pg --keep 14 --apply
python db_backup_runner.py --postgres shop --pg-host db.example.com --pg-user backup --dest ...
```

- **SQLite:** uses SQLite's own backup feature, so it is safe while the database is in use. The
  source is opened read-only, and the copy is checked with `PRAGMA integrity_check` before it counts.
  `--compress` gzips it.
- **PostgreSQL:** runs `pg_dump --format=custom` (already compressed) and checks the dump can be
  read back with `pg_restore --list`. The password is never an option: use the `PGPASSWORD`
  environment variable or `~/.pgpass`.
- Files are named `NAME-YYYYmmdd-HHMMSS.db` (or `.db.gz`, `.dump`). **Retention** looks at that
  stamp, not the file's modification time: `--keep N` keeps the N newest and `--max-age-days D`
  also removes anything older. Only files that match this database's own name pattern are ever
  deleted; anything else in the folder is left alone.
- A new backup never overwrites an existing file. If the backup fails, nothing is deleted and no
  partial file is left behind, so a bad run can't cost you your older backups.
- Run it from cron or Task Scheduler (see `task-scheduler-helper`) for automatic backups.

## Example
`--sqlite shop.db --dest backups-out --keep 3 --stamp 20261128-120000`

```
Backup:  shop.db (sqlite) -> backups-out\shop-20261128-120000.db
Delete:  nothing (within the retention rules)

Plan only. Add --apply to create the backup and delete the old ones.
```

## Notes
- Backups are plain copies of your data. Keep the backup folder as private as the database, and copy
  it somewhere else too: a backup on the same disk doesn't survive that disk failing.
- Test a restore now and then. A backup you have never restored is only a hope.
- The browser demo shows the plan; add `--apply` to try it on the sample database.

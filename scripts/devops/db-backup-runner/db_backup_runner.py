"""Back up a SQLite or PostgreSQL database and keep only the newest copies. Plans first."""
import argparse
import gzip
import os
import re
import shutil
import sqlite3
import subprocess  # web-ok: pg_dump only runs for Postgres with --apply; SQLite needs no program
import sys
from datetime import datetime, timedelta
from pathlib import Path

STAMP = re.compile(r"-(\d{8}-\d{6})\.(db|db\.gz|dump)$")


def human(size):
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024


def backup_name(name, stamp, kind, compress):
    return f"{name}-{stamp}." + ("dump" if kind == "postgres" else "db.gz" if compress else "db")


def existing_backups(folder, name):
    """[(stamp, path)] of this database's backups in the folder, oldest first."""
    found = []
    for path in Path(folder).glob(f"{name}-*"):
        match = STAMP.search(path.name)
        if match and path.name[: path.name.rindex("-" + match.group(1))] == name and path.is_file():
            found.append((match.group(1), path))
    return sorted(found)


def to_delete(backups, keep, max_age_days, now):
    """Which of the existing backups fall outside the retention rules."""
    doomed = set()
    if keep is not None:
        doomed |= {path for _, path in backups[:max(0, len(backups) - keep)]}
    if max_age_days is not None:
        cutoff = (now - timedelta(days=max_age_days)).strftime("%Y%m%d-%H%M%S")
        doomed |= {path for stamp, path in backups if stamp < cutoff}
    return sorted(doomed)


def sqlite_backup(source, target, compress):
    """Copy a SQLite database safely (works while it is in use) and verify the copy."""
    reader = sqlite3.connect(f"file:{Path(source).resolve().as_posix()}?mode=ro", uri=True)
    plain = target.with_suffix("") if compress else target
    try:
        writer = sqlite3.connect(plain)
        try:
            reader.backup(writer)
            problems = writer.execute("PRAGMA integrity_check").fetchall()
        finally:
            writer.close()
    finally:
        reader.close()
    if problems != [("ok",)]:
        plain.unlink(missing_ok=True)
        raise ValueError(f"the copy failed its integrity check: {problems[0][0]}")
    if compress:
        with plain.open("rb") as raw, gzip.open(target, "wb") as packed:
            shutil.copyfileobj(raw, packed)
        plain.unlink()
    return target


def postgres_command(database, target, host, port, user):
    command = ["pg_dump", "--format=custom", "--no-password", "--file", str(target)]
    for flag, value in (("--host", host), ("--port", port), ("--username", user)):
        if value:
            command += [flag, str(value)]
    return command + [database]


def postgres_backup(database, target, host, port, user, run=subprocess.run):
    """pg_dump in custom format (already compressed); verified with pg_restore --list."""
    if not shutil.which("pg_dump") and run is subprocess.run:
        raise OSError("pg_dump isn't installed (it comes with the PostgreSQL client tools)")
    done = run(postgres_command(database, target, host, port, user), capture_output=True,
               text=True, timeout=3600, check=False)
    if done.returncode:
        target.unlink(missing_ok=True)
        raise OSError((done.stderr.strip().splitlines() or ["pg_dump failed"])[-1])
    check = run(["pg_restore", "--list", str(target)], capture_output=True, text=True,
                timeout=300, check=False)
    if check.returncode:
        target.unlink(missing_ok=True)
        raise ValueError("the dump couldn't be read back with pg_restore --list")
    return target


def main(argv=None, run=subprocess.run, now=datetime.now):
    parser = argparse.ArgumentParser(description="Back up a SQLite or PostgreSQL database.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--sqlite", type=Path, metavar="FILE", help="the SQLite database file")
    source.add_argument("--postgres", metavar="DBNAME", help="the PostgreSQL database name")
    parser.add_argument("--dest", type=Path, required=True, help="folder to keep backups in")
    parser.add_argument("--name", help="backup name prefix (default: the database name)")
    parser.add_argument("--keep", type=int, help="keep only this many newest backups")
    parser.add_argument("--max-age-days", type=int, help="also delete backups older than this")
    parser.add_argument("--compress", action="store_true", help="gzip a SQLite backup")
    parser.add_argument("--stamp", help="use this YYYYmmdd-HHMMSS instead of the current time")
    parser.add_argument("--pg-host", help="PostgreSQL host (default: the local socket)")
    parser.add_argument("--pg-port", type=int, help="PostgreSQL port")
    parser.add_argument("--pg-user", help="PostgreSQL user; the password comes from $PGPASSWORD "
                                          "or ~/.pgpass, never from an option")
    parser.add_argument("--apply", action="store_true",
                        help="really create the backup and delete old ones (default: plan only)")
    args = parser.parse_args(argv)
    if (args.keep is not None and args.keep < 1) or (args.max_age_days is not None
                                                     and args.max_age_days < 1):
        parser.error("--keep and --max-age-days must be at least 1")
    if args.stamp and not re.fullmatch(r"\d{8}-\d{6}", args.stamp):
        parser.error("--stamp must look like 20261128-120000")
    kind = "sqlite" if args.sqlite else "postgres"
    name = args.name or (args.sqlite.stem if args.sqlite else args.postgres)
    if not re.fullmatch(r"[\w.-]+", name):
        parser.error("--name may only contain letters, digits, '.', '_' and '-'")
    if kind == "sqlite" and not args.sqlite.is_file():
        print(f"Can't find the database {args.sqlite}", file=sys.stderr)
        return 1

    moment = now()
    stamp = args.stamp or moment.strftime("%Y%m%d-%H%M%S")
    target = args.dest / backup_name(name, stamp, kind, args.compress)
    backups = existing_backups(args.dest, name) if args.dest.is_dir() else []
    known = {path for _, path in backups}
    scratch = target.with_suffix("") if args.compress and kind == "sqlite" else None
    if target in known or target.exists() or (scratch and scratch.exists()):
        print(f"{target} already exists; wait a second or choose another --stamp.",
              file=sys.stderr)
        return 1
    planned = sorted(known | {target})
    doomed = to_delete([(STAMP.search(p.name).group(1), p) for p in planned], args.keep,
                       args.max_age_days, moment)
    print(f"Backup:  {args.sqlite or args.postgres} ({kind}) -> {target}")
    for path in doomed:
        print(f"Delete:  {path.name}  ({human(path.stat().st_size) if path.exists() else 'new'})")
    if not doomed:
        print("Delete:  nothing (within the retention rules)")
    if not args.apply:
        print("\nPlan only. Add --apply to create the backup and delete the old ones.")
        return 0
    try:
        args.dest.mkdir(parents=True, exist_ok=True)
        if kind == "sqlite":
            sqlite_backup(args.sqlite, target, args.compress)
        else:
            postgres_backup(args.postgres, target, args.pg_host, args.pg_port, args.pg_user, run)
    except (OSError, ValueError, sqlite3.Error) as err:
        # a partly written copy is no backup; remove only what this run could have created
        for leftover in [target] + ([target.with_suffix("")] if args.compress else []):
            leftover.unlink(missing_ok=True)
        print(f"Backup failed (nothing was deleted): {err}", file=sys.stderr)
        return 1
    print(f"\nCreated {target.name} ({human(target.stat().st_size)}), verified.")
    for path in doomed:
        if path != target:
            os.remove(path)
            print(f"Deleted {path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

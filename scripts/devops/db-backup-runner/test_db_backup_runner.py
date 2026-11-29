import gzip
import sqlite3
from datetime import datetime
from types import SimpleNamespace

import db_backup_runner as dbr
import pytest

NOW = datetime(2026, 11, 28, 12, 0, 0)


def make_db(path, rows=3):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
    conn.executemany("INSERT INTO items (name) VALUES (?)", [(f"item {i}",) for i in range(rows)])
    conn.commit()
    conn.close()
    return path


def touch(folder, name, text="x"):
    path = folder / name
    path.write_text(text)
    return path


def run(args, **kwargs):
    return dbr.main(args, now=lambda: NOW, **kwargs)


def test_names_and_sizes():
    assert dbr.backup_name("shop", "20261128-120000", "sqlite", False) == "shop-20261128-120000.db"
    assert dbr.backup_name("shop", "20261128-120000", "sqlite", True).endswith(".db.gz")
    assert dbr.backup_name("shop", "20261128-120000", "postgres", False).endswith(".dump")
    assert [dbr.human(n) for n in (500, 2048, 5 * 1024**2)] == ["500 B", "2.0 KB", "5.0 MB"]


def test_existing_backups_only_matches_this_databases_files(tmp_path):
    for name in ("shop-20261101-000000.db", "shop-20261102-000000.db.gz",
                 "shop-20261103-000000.dump",
                 "shop-old-20261104-000000.db",  # a different database whose name starts alike
                 "shop-notes.txt", "other-20261105-000000.db", "shop-20261106.db"):
        touch(tmp_path, name)
    (tmp_path / "shop-20261107-000000.db.d").mkdir()
    found = dbr.existing_backups(tmp_path, "shop")
    assert [stamp for stamp, _ in found] == ["20261101-000000", "20261102-000000",
                                             "20261103-000000"]


def test_retention_rules():
    backups = [(f"202611{day:02d}-000000", f"b{day}") for day in range(1, 11)]
    assert dbr.to_delete(backups, 3, None, NOW) == [f"b{d}" for d in range(1, 8)]
    assert dbr.to_delete(backups, 20, None, NOW) == []
    assert dbr.to_delete(backups, None, None, NOW) == []
    # 25 days before Nov 28, 12:00 is Nov 3, 12:00, so b3 (Nov 3, 00:00) is already too old
    assert dbr.to_delete(backups, None, 25, NOW) == ["b1", "b2", "b3"]
    assert dbr.to_delete(backups, 8, 25, NOW) == ["b1", "b2", "b3"]  # both rules, no duplicates
    assert dbr.to_delete(backups, 9, 25, NOW) == ["b1", "b2", "b3"]


def test_sqlite_backup_is_a_working_copy(tmp_path):
    source = make_db(tmp_path / "shop.db", rows=5)
    target = tmp_path / "copy.db"
    dbr.sqlite_backup(source, target, False)
    rows = sqlite3.connect(target).execute("SELECT count(*) FROM items").fetchone()
    assert rows == (5,)


def test_sqlite_backup_compressed(tmp_path):
    source = make_db(tmp_path / "shop.db")
    target = tmp_path / "copy.db.gz"
    dbr.sqlite_backup(source, target, True)
    assert not (tmp_path / "copy.db").exists()  # the uncompressed scratch copy is gone
    restored = tmp_path / "restored.db"
    restored.write_bytes(gzip.decompress(target.read_bytes()))
    assert sqlite3.connect(restored).execute("SELECT count(*) FROM items").fetchone() == (3,)


def test_the_source_is_opened_read_only(tmp_path):
    source = make_db(tmp_path / "shop.db")
    before = source.read_bytes()
    dbr.sqlite_backup(source, tmp_path / "copy.db", False)
    assert source.read_bytes() == before


def test_a_plan_changes_nothing(tmp_path, capsys):
    source = make_db(tmp_path / "shop.db")
    dest = tmp_path / "backups"
    dest.mkdir()
    old = touch(dest, "shop-20261101-000000.db")
    assert run(["--sqlite", str(source), "--dest", str(dest), "--keep", "1"]) == 0
    out = capsys.readouterr().out
    assert "Backup:" in out and "shop-20261128-120000.db" in out
    assert "Delete:  shop-20261101-000000.db" in out and "Plan only" in out
    assert old.exists() and [p.name for p in dest.iterdir()] == [old.name]


def test_apply_creates_verifies_and_prunes(tmp_path, capsys):
    source = make_db(tmp_path / "shop.db")
    dest = tmp_path / "backups"
    dest.mkdir()
    for day in (1, 2, 3):
        touch(dest, f"shop-202611{day:02d}-000000.db")
    keep_me = touch(dest, "notes.txt")
    other = touch(dest, "other-20261101-000000.db")
    assert run(["--sqlite", str(source), "--dest", str(dest), "--keep", "2", "--apply"]) == 0
    out = capsys.readouterr().out
    assert "Created shop-20261128-120000.db" in out and "verified" in out
    assert "Deleted shop-20261101-000000.db" in out and "Deleted shop-20261102-000000.db" in out
    assert sorted(p.name for p in dest.iterdir()) == [
        "notes.txt", "other-20261101-000000.db", "shop-20261103-000000.db",
        "shop-20261128-120000.db"]
    assert keep_me.exists() and other.exists()  # files that aren't this database's are untouched
    copy = dest / "shop-20261128-120000.db"
    assert sqlite3.connect(copy).execute("SELECT count(*) FROM items").fetchone() == (3,)


def test_a_failed_backup_deletes_nothing_and_leaves_no_partial_file(tmp_path, capsys):
    fake = tmp_path / "broken.db"
    fake.write_text("this is not a database")
    dest = tmp_path / "backups"
    dest.mkdir()
    old = touch(dest, "broken-20261101-000000.db")
    assert run(["--sqlite", str(fake), "--dest", str(dest), "--keep", "1", "--apply"]) == 1
    assert "nothing was deleted" in capsys.readouterr().err
    assert [p.name for p in dest.iterdir()] == [old.name]


def test_an_existing_backup_is_never_overwritten(tmp_path, capsys):
    source = make_db(tmp_path / "shop.db")
    dest = tmp_path / "backups"
    dest.mkdir()
    existing = touch(dest, "shop-20261128-120000.db", "precious")
    assert run(["--sqlite", str(source), "--dest", str(dest), "--apply"]) == 1
    assert "already exists" in capsys.readouterr().err and existing.read_text() == "precious"
    assert run(["--sqlite", str(source), "--dest", str(dest), "--apply", "--compress",
                "--stamp", "20261128-120000"]) == 1  # the scratch name would clash too


def test_stamp_override_and_validation(tmp_path):
    source = make_db(tmp_path / "shop.db")
    assert run(["--sqlite", str(source), "--dest", str(tmp_path / "b"), "--stamp",
                "20200101-000000", "--apply"]) == 0
    assert (tmp_path / "b" / "shop-20200101-000000.db").exists()
    for argv in (["--stamp", "yesterday"], ["--keep", "0"], ["--name", "bad name"],
                 ["--max-age-days", "0"]):
        with pytest.raises(SystemExit):
            run(["--sqlite", str(source), "--dest", str(tmp_path / "b"), *argv])


def test_missing_database(tmp_path, capsys):
    assert run(["--sqlite", str(tmp_path / "nope.db"), "--dest", str(tmp_path)]) == 1
    assert "Can't find the database" in capsys.readouterr().err


def test_postgres_command_never_carries_a_password():
    command = dbr.postgres_command("shop", "out.dump", "db.example.com", 5433, "backup")
    assert command == ["pg_dump", "--format=custom", "--no-password", "--file", "out.dump",
                       "--host", "db.example.com", "--port", "5433", "--username", "backup",
                       "shop"]
    assert dbr.postgres_command("shop", "o", None, None, None)[-2:] == ["o", "shop"]
    assert not any("pass" in part.lower() and part != "--no-password" for part in command)


def test_postgres_backup_with_a_fake_pg_dump(tmp_path, capsys):
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command[0])
        if command[0] == "pg_dump":
            (tmp_path / "out" / "shop-20261128-120000.dump").write_bytes(b"PGDMP data")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    (tmp_path / "out").mkdir()
    assert run(["--postgres", "shop", "--dest", str(tmp_path / "out"), "--apply"],
               run=fake_run) == 0
    assert calls == ["pg_dump", "pg_restore"]
    assert "Created shop-20261128-120000.dump" in capsys.readouterr().out


def test_postgres_failures_leave_nothing_behind(tmp_path, capsys):
    (tmp_path / "out").mkdir()

    def failing(command, **kwargs):
        if command[0] == "pg_dump":
            (tmp_path / "out" / "shop-20261128-120000.dump").write_bytes(b"partial")
        return SimpleNamespace(returncode=1, stdout="", stderr='pg_dump: error: connection failed')

    assert run(["--postgres", "shop", "--dest", str(tmp_path / "out"), "--apply"],
               run=failing) == 1
    assert "connection failed" in capsys.readouterr().err
    assert list((tmp_path / "out").iterdir()) == []

    def unreadable(command, **kwargs):
        if command[0] == "pg_dump":
            (tmp_path / "out" / "shop-20261128-120000.dump").write_bytes(b"junk")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        return SimpleNamespace(returncode=1, stdout="", stderr="bad archive")

    assert run(["--postgres", "shop", "--dest", str(tmp_path / "out"), "--apply"],
               run=unreadable) == 1
    assert list((tmp_path / "out").iterdir()) == []

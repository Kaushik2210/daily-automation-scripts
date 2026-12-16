import os
import stat
import time
from pathlib import Path

import pytest
import workspace_cleaner as wc


def write(root, rel, text="x" * 100):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "work"
    write(root, "web/package.json", "{}")
    write(root, "web/node_modules/lib/index.js", "x" * 1000)
    write(root, "web/dist/app.js", "x" * 500)
    write(root, "tool/pyproject.toml", "")
    write(root, "tool/__pycache__/a.pyc", "x" * 200)
    write(root, "tool/.pytest_cache/v", "x" * 50)
    write(root, "tool/build/out.py", "x" * 300)
    write(root, "tool/.venv/pyvenv.cfg", "home = x")
    write(root, "tool/.venv/lib/site.py", "x" * 2000)
    write(root, "rust/Cargo.toml", "")
    write(root, "rust/target/debug/bin", "x" * 4000)
    write(root, "notes/build/plan.md", "not output")  # no project file next to it
    write(root, "notes/dist/x.txt", "not output")
    write(root, "tool/src/pkg/__init__.py", "")
    return root


def names(found, root):
    return sorted(f["path"].relative_to(root).as_posix() for f in found)


def test_classify():
    assert wc.classify(Path("x/__pycache__")) == "cache"
    assert wc.classify(Path("x/node_modules")) == "deps"
    assert wc.classify(Path("x/src")) is None


def test_default_kinds_are_cache_and_build_only(workspace):
    found = wc.scan(workspace, set(wc.DEFAULT_KINDS), 0, set())
    assert names(found, workspace) == ["rust/target", "tool/.pytest_cache", "tool/__pycache__",
                                       "tool/build", "web/dist"]
    assert {f["kind"] for f in found} == {"cache", "build"}


def test_build_folders_need_a_project_file_beside_them(workspace):
    found = names(wc.scan(workspace, set(wc.KINDS), 0, set()), workspace)
    assert "notes/build" not in found and "notes/dist" not in found


def test_a_build_folder_holding_packages_is_source(tmp_path):
    root = tmp_path / "w"
    write(root, "p/pyproject.toml", "")
    write(root, "p/build/__init__.py", "")
    write(root, "p/build/steps.py", "")
    assert wc.scan(root, {"build"}, 0, set()) == []


def test_deps_and_venvs_only_when_asked(workspace):
    found = wc.scan(workspace, {"deps", "venv"}, 0, set())
    assert names(found, workspace) == ["tool/.venv", "web/node_modules"]
    assert {f["kind"] for f in found} == {"deps", "venv"}


def test_a_venv_needs_pyvenv_cfg(tmp_path):
    root = tmp_path / "w"
    write(root, "p/.venv/notes.txt", "just a folder named .venv")
    assert wc.scan(root, {"venv"}, 0, set()) == []


def test_sizes_are_summed_without_following_links(tmp_path):
    root = tmp_path / "w"
    write(root, "a/file1", "x" * 300)
    write(root, "a/sub/file2", "x" * 200)
    outside = write(tmp_path, "outside/big.bin", "x" * 5000)
    try:
        os.symlink(outside.parent, root / "a" / "link", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links aren't available here")
    size, newest = wc.measure(root / "a")
    assert size == 500 and newest > 0


def test_symlinked_cache_folders_are_never_followed(tmp_path):
    root = tmp_path / "w"
    root.mkdir()
    real = write(tmp_path, "elsewhere/data.txt", "precious")
    try:
        os.symlink(real.parent, root / "__pycache__", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links aren't available here")
    assert wc.scan(root, {"cache"}, 0, set()) == []


def test_older_than_uses_the_newest_file_inside(tmp_path):
    root = tmp_path / "w"
    old = write(root, "a/__pycache__/old.pyc")
    new = write(root, "b/__pycache__/new.pyc")
    long_ago = time.time() - 40 * 86400
    os.utime(old, (long_ago, long_ago))
    os.utime(old.parent, (long_ago, long_ago))
    found = wc.scan(root, {"cache"}, 30, set())
    assert names(found, root) == ["a/__pycache__"] and round(found[0]["age_days"]) == 40
    assert new.exists()


def test_ignore_names_are_skipped_entirely(workspace):
    write(workspace, "tool/keep/__pycache__/x.pyc")
    found = names(wc.scan(workspace, {"cache"}, 0, {"keep"}), workspace)
    assert found == ["tool/.pytest_cache", "tool/__pycache__"]


def test_dry_run_reports_and_deletes_nothing(workspace, capsys):
    assert wc.main([str(workspace)]) == 0
    out = capsys.readouterr().out
    assert "rust/target" in out.replace("\\", "/") and "build" in out
    assert "5 folder(s)" in out and "Dry run: nothing was deleted" in out
    assert (workspace / "rust" / "target").exists() and (workspace / "web" / "dist").exists()


def test_apply_deletes_only_the_chosen_kinds(workspace, capsys):
    assert wc.main([str(workspace), "--apply"]) == 0
    out = capsys.readouterr().out
    assert "Deleted 5 folder(s)" in out
    assert not (workspace / "rust" / "target").exists()
    assert not (workspace / "tool" / "__pycache__").exists()
    assert (workspace / "web" / "node_modules").exists()  # deps weren't asked for
    assert (workspace / "tool" / ".venv").exists()
    assert (workspace / "notes" / "build" / "plan.md").exists()
    assert (workspace / "tool" / "src" / "pkg" / "__init__.py").exists()
    assert (workspace / "web" / "package.json").exists()
    assert wc.main([str(workspace)]) == 0
    assert "Nothing to clean" in capsys.readouterr().out


def test_include_and_only(workspace, capsys):
    assert wc.main([str(workspace), "--include", "deps,venv", "--apply"]) == 0
    assert not (workspace / "web" / "node_modules").exists() and not (
        workspace / "tool" / ".venv").exists()
    assert (workspace / "web" / "dist").exists() is False  # cache and build were also cleared
    capsys.readouterr()
    write(workspace, "tool/__pycache__/again.pyc")
    write(workspace, "web/dist/again.js")
    assert wc.main([str(workspace), "--only", "cache", "--apply"]) == 0
    assert not (workspace / "tool" / "__pycache__").exists()
    assert (workspace / "web" / "dist").exists()


def test_readonly_files_can_be_deleted(tmp_path):
    root = tmp_path / "w"
    victim = write(root, "p/__pycache__/locked.pyc")
    victim.chmod(stat.S_IREAD)
    wc.remove(root / "p" / "__pycache__")
    assert not (root / "p" / "__pycache__").exists()


def test_refuses_too_broad_roots(tmp_path, capsys, monkeypatch):
    assert wc.main([str(Path(tmp_path.anchor))]) == 2
    assert "top of a drive" in capsys.readouterr().err
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert wc.main([str(tmp_path)]) == 2
    assert "whole home folder" in capsys.readouterr().err


def test_usage_errors(tmp_path, capsys):
    root = tmp_path / "w"
    root.mkdir()
    assert wc.main([str(tmp_path / "missing")]) == 2
    assert wc.main([str(root), "--include", "stuff"]) == 2
    assert "unknown kind(s): stuff" in capsys.readouterr().err
    assert wc.main([str(root), "--older-than", "-1"]) == 2
    assert wc.main([str(root)]) == 0
    assert wc.human(1536) == "1.5 KB" and wc.human(10) == "10 B"

#!/usr/bin/env python3
"""Find and clear the build caches and leftovers that pile up across your projects.

It walks a workspace folder looking for things that can be rebuilt: Python and tool caches
(__pycache__, .pytest_cache, .ruff_cache ...), build output (dist, build, target ... but only
next to a project file that explains them), and optionally dependency folders (node_modules) and
virtual environments. It shows how much space each takes and deletes nothing without --apply.
"""

from __future__ import annotations

import argparse
import os
import shutil
import stat
import sys
import time
from pathlib import Path

DAY = 86400
CACHE = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox", ".nox",
         ".hypothesis", ".ipynb_checkpoints", ".parcel-cache", ".eslintcache", "htmlcov"}
BUILD = {  # folder name -> project files that must sit next to it
    "dist": {"pyproject.toml", "setup.py", "setup.cfg", "package.json"},
    "build": {"pyproject.toml", "setup.py", "setup.cfg", "package.json", "CMakeLists.txt"},
    "target": {"Cargo.toml", "pom.xml"},
    ".next": {"package.json"}, ".nuxt": {"package.json"}, ".gradle": {"build.gradle",
                                                                       "settings.gradle"},
    "coverage": {"package.json"},
}
KINDS = ("cache", "build", "deps", "venv")
DEFAULT_KINDS = ("cache", "build")
SKIP_DESCENT = {".git", ".hg", ".svn"}


def classify(path: Path) -> str | None:
    """What kind of junk this directory is, or None if it should be left alone."""
    name = path.name
    if name in CACHE:
        return "cache"
    if name == "node_modules":
        return "deps"
    if name in (".venv", "venv", "env") and (path / "pyvenv.cfg").is_file():
        return "venv"
    markers = BUILD.get(name)
    if markers and markers & set(os.listdir(path.parent)):
        # A "build" folder that holds real Python packages is source code, not output.
        if name == "build" and ((path / "__init__.py").exists() or (path / ".git").exists()):
            return None
        return "build"
    return None


def measure(path: Path) -> tuple[int, float]:
    """Total size in bytes and the newest modification time inside, without following links."""
    total, newest = 0, 0.0
    stack = [path]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    newest = max(newest, info.st_mtime)
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(Path(entry.path))
                    elif entry.is_file(follow_symlinks=False):  # links add nothing worth counting
                        total += info.st_size
        except OSError:
            continue
    return total, newest or path.stat().st_mtime


def scan(root: Path, kinds: set[str], older_than: float, ignore: set[str],
         now: float | None = None) -> list[dict]:
    now = time.time() if now is None else now
    found = []
    for current, dirs, _files in os.walk(root, followlinks=False):
        keep = []
        for name in sorted(dirs):
            path = Path(current) / name
            if name in SKIP_DESCENT or name in ignore:
                continue
            kind = None if path.is_symlink() else classify(path)
            if kind is None:
                keep.append(name)
                continue
            if kind not in kinds:
                continue  # a kind that wasn't asked for: leave it and don't look inside
            size, newest = measure(path)
            age = (now - newest) / DAY
            if age >= older_than:
                found.append({"path": path, "kind": kind, "bytes": size, "age_days": age})
        dirs[:] = keep
    return found


def human(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"  # pragma: no cover


def remove(path: Path) -> None:
    def make_writable(func, target, _error):
        os.chmod(target, stat.S_IWRITE)  # read-only files (common on Windows) block deletion
        func(target)

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=make_writable)
    else:
        shutil.rmtree(path, onerror=make_writable)


def too_broad(root: Path) -> str | None:
    resolved = root.resolve()
    if resolved == Path(resolved.anchor):
        return "that is the top of a drive"
    if resolved == Path.home().resolve():
        return "that is your whole home folder; point at a folder of projects instead"
    return None


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Clear build caches and junk across your projects.")
    p.add_argument("root", help="the folder holding your projects")
    p.add_argument("--include", default="", metavar="KINDS",
                   help="also clear these kinds, comma separated: deps (node_modules), venv, "
                        "or all. Default kinds: cache and build")
    p.add_argument("--only", metavar="KINDS",
                   help="clear only these kinds (cache, build, deps, venv)")
    p.add_argument("--older-than", type=float, default=0, metavar="DAYS",
                   help="only things nothing inside has changed for this many days")
    p.add_argument("--ignore", action="append", default=[], metavar="NAME",
                   help="never touch or enter folders with this name (repeatable)")
    p.add_argument("--apply", action="store_true", help="really delete (default: just report)")
    return p.parse_args(argv)


def parse_kinds(text: str) -> set[str]:
    kinds = {k.strip().lower() for k in text.split(",") if k.strip()}
    if "all" in kinds:
        return set(KINDS)
    bad = kinds - set(KINDS)
    if bad:
        raise ValueError(f"unknown kind(s): {', '.join(sorted(bad))} (use {', '.join(KINDS)}, all)")
    return kinds


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    root = Path(args.root)
    if not root.is_dir():
        print(f"{root} isn't a folder.", file=sys.stderr)
        return 2
    broad = too_broad(root)
    if broad:
        print(f"Refusing to scan {root}: {broad}.", file=sys.stderr)
        return 2
    try:
        kinds = parse_kinds(args.only) if args.only else set(DEFAULT_KINDS) | parse_kinds(
            args.include)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    if args.older_than < 0:
        print("--older-than can't be negative.", file=sys.stderr)
        return 2
    found = scan(root, kinds, args.older_than, set(args.ignore))
    if not found:
        print(f"Nothing to clean in {root} ({', '.join(sorted(kinds))}).")
        return 0
    found.sort(key=lambda f: (-f["bytes"], str(f["path"])))
    for f in found:
        rel = f["path"].relative_to(root)
        print(f"{human(f['bytes']):>9}  {f['kind']:<5}  {f['age_days']:5.0f}d  {rel}")
    total = sum(f["bytes"] for f in found)
    if not args.apply:
        print(f"\n{len(found)} folder(s), {human(total)} could be freed. "
              "Dry run: nothing was deleted. Add --apply to delete them.")
        return 0
    freed, failed = 0, 0
    for f in found:
        try:
            remove(f["path"])
            freed += f["bytes"]
        except OSError as exc:
            failed += 1
            print(f"Couldn't delete {f['path']}: {exc}", file=sys.stderr)
    print(f"\nDeleted {len(found) - failed} folder(s), freed {human(freed)}.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

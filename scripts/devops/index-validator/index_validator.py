#!/usr/bin/env python3
"""Check that PLAN.md, the script folders and the README index all agree with each other.

For a repository laid out like this one (PLAN.md with a checklist, scripts/<category>/<name>/
folders, and a README table between INDEX markers) it reports ticked boxes with no script, scripts
with no tick, folders missing a README or tests, a missing requirements.txt, folders the plan
doesn't know about, and rows in the README index that are missing, stale, duplicated or wrong.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

START, END = "<!-- INDEX:START -->", "<!-- INDEX:END -->"
DAY_RE = re.compile(r"^## Day (\d\d) - ")
ITEM_RE = re.compile(r"^- \[([ x])\] (\d\d)\. (\S+) - .+ \(([a-z-]+)\)$")
ROW_RE = re.compile(
    r"^\|\s*(\d\d)\s*\|\s*(\d\d)\s*\|\s*([^|\s]+)\s*\|\s*([^|\s]+)\s*\|\s*(.*?)\s*\|"
    r"\s*(.*?)\s*\|$")
PROGRESS_RE = re.compile(r"\*\*Progress:\s*(\d+)\s*/\s*(\d+)\s+done\*\*")
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]*)\)")
CODES = {
    "plan-format": "a checklist line in PLAN.md that doesn't match the usual shape",
    "plan-duplicate": "the same script name planned twice",
    "plan-numbering": "item numbers within a day that aren't 01, 02, 03 ...",
    "checkbox": "a tick that doesn't match whether the script exists",
    "no-readme": "a script folder without README.md",
    "no-tests": "a script folder without a test_*.py file",
    "no-requirements": "a script imports an add-on package but has no requirements.txt",
    "orphan": "a script folder that PLAN.md doesn't list",
    "index-markers": "the README is missing the INDEX markers",
    "index-progress": "the README's Progress count is wrong",
    "index-missing": "a finished script with no row in the README index",
    "index-stale": "a README row for a script that isn't finished or isn't in the plan",
    "index-duplicate": "the same script listed twice in the README index",
    "index-link": "a README row whose source link points at the wrong folder",
}


def parse_plan(text: str) -> tuple[list[dict], list[tuple[int, str]]]:
    items, malformed, day = [], [], None
    for number, line in enumerate(text.splitlines(), 1):
        m = DAY_RE.match(line)
        if m:
            day = m.group(1)
            continue
        if line.startswith("- ["):
            m = ITEM_RE.match(line)
            if m and day:
                items.append({"line": number, "day": day, "num": m.group(2), "name": m.group(3),
                              "category": m.group(4), "ticked": m.group(1) == "x"})
            else:
                malformed.append((number, line))
    return items, malformed


def snake(name: str) -> str:
    return name.replace("-", "_")


IMPORT_ERRORS = ("ImportError", "ModuleNotFoundError")


def names_import_error(expr: ast.AST | None) -> bool:
    if isinstance(expr, ast.Name):
        return expr.id in IMPORT_ERRORS
    if isinstance(expr, ast.Tuple):
        return any(names_import_error(e) for e in expr.elts)
    return False


def optional_nodes(tree: ast.AST) -> set[int]:
    """Imports guarded by `except ImportError` or `suppress(ImportError)` need no requirement."""
    skip: set[int] = set()
    for node in ast.walk(tree):
        guarded = False
        if isinstance(node, ast.Try):
            guarded = any(names_import_error(h.type) for h in node.handlers)
        elif isinstance(node, ast.With):
            guarded = any(isinstance(i.context_expr, ast.Call) and any(
                names_import_error(a) for a in i.context_expr.args) for i in node.items)
        if guarded:
            skip.update(id(child) for part in node.body for child in ast.walk(part))
    return skip


def third_party_imports(source: str, own: set[str]) -> set[str]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    stdlib = sys.stdlib_module_names
    optional = optional_nodes(tree)
    found = set()
    for node in ast.walk(tree):
        if id(node) in optional:
            continue
        names = []
        if isinstance(node, ast.Import):
            names = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names = [node.module.split(".")[0]]
        found.update(n for n in names if n not in stdlib and n not in own and n != "__future__")
    return found


def check(root: Path, ignore: set[str]) -> list[dict]:
    problems: list[dict] = []

    def add(code: str, where: str, message: str) -> None:
        if code not in ignore:
            problems.append({"code": code, "where": where, "message": message})

    plan_path, readme_path = root / "PLAN.md", root / "README.md"
    if not plan_path.is_file():
        raise FileNotFoundError(f"{plan_path} not found")
    items, malformed = parse_plan(plan_path.read_text(encoding="utf-8"))
    for number, line in malformed:
        add("plan-format", f"PLAN.md:{number}", f"can't read this line: {line[:60]}")
    seen: dict[str, dict] = {}
    by_day: dict[str, list[str]] = {}
    for item in items:
        where = f"PLAN.md:{item['line']}"
        if item["name"] in seen:
            first = seen[item["name"]]["line"]
            add("plan-duplicate", where, f"'{item['name']}' is also on line {first}")
        seen.setdefault(item["name"], item)
        by_day.setdefault(item["day"], []).append(item["num"])
    for day, nums in by_day.items():
        expected = [f"{i:02d}" for i in range(1, len(nums) + 1)]
        if nums != expected:
            add("plan-numbering", f"PLAN.md (day {day})",
                f"numbers are {', '.join(nums)}; expected {', '.join(expected)}")

    done: dict[str, dict] = {}
    base = root / "scripts"
    for item in items:
        folder = base / item["category"] / item["name"]
        script = folder / f"{snake(item['name'])}.py"
        exists = script.is_file()
        where = f"{item['category']}/{item['name']}"
        if item["ticked"] and not exists:
            add("checkbox", where, f"ticked in PLAN.md (line {item['line']}) but {script.name} "
                                   "doesn't exist")
        if exists and not item["ticked"]:
            add("checkbox", where, f"{script.name} exists but PLAN.md line {item['line']} "
                                   "isn't ticked")
        if not exists:
            continue
        done[item["name"]] = item
        if not (folder / "README.md").is_file():
            add("no-readme", where, "README.md is missing")
        if not list(folder.glob("test_*.py")):
            add("no-tests", where, "there is no test_*.py file")
        own = {p.stem for p in folder.glob("*.py")}
        extra = third_party_imports(script.read_text(encoding="utf-8", errors="replace"), own)
        if extra and not (folder / "requirements.txt").is_file():
            add("no-requirements", where, "imports " + ", ".join(sorted(extra))
                + " but has no requirements.txt")

    if base.is_dir():
        planned = {(i["category"], i["name"]) for i in items}
        for category in sorted(p for p in base.iterdir() if p.is_dir()):
            for folder in sorted(p for p in category.iterdir() if p.is_dir()):
                if (folder / f"{snake(folder.name)}.py").is_file() and (
                        category.name, folder.name) not in planned:
                    add("orphan", f"{category.name}/{folder.name}", "not listed in PLAN.md "
                        "(or listed under a different category)")

    text = readme_path.read_text(encoding="utf-8") if readme_path.is_file() else ""
    if START not in text or END not in text:
        add("index-markers", "README.md", f"the {START} / {END} markers are missing")
        return problems
    block = text[text.index(START):text.index(END)]
    progress = PROGRESS_RE.search(block)
    if progress and (int(progress.group(1)), int(progress.group(2))) != (len(done), len(items)):
        add("index-progress", "README.md", f"says {progress.group(1)}/{progress.group(2)} but "
            f"{len(done)}/{len(items)} scripts are finished")
    elif not progress:
        add("index-progress", "README.md", "no '**Progress: N/M done**' line found")
    rows: dict[str, list[tuple[int, str]]] = {}
    offset = text[:text.index(START)].count("\n")
    for i, line in enumerate(block.splitlines()):
        m = ROW_RE.match(line)
        if not m:
            continue
        name = m.group(3)
        rows.setdefault(name, []).append((offset + i + 1, line))
        item = seen.get(name)
        where = f"README.md:{offset + i + 1}"
        if item is None or name not in done:
            add("index-stale", where, f"'{name}' is listed but "
                + ("isn't in PLAN.md" if item is None else "isn't finished"))
        else:
            wanted = f"scripts/{item['category']}/{name}/"
            link = LINK_RE.search(m.group(5))
            if not link or link.group(1) != wanted:
                add("index-link", where, f"the source link should be {wanted}")
    for name, lines in rows.items():
        if len(lines) > 1:
            add("index-duplicate", f"README.md:{lines[1][0]}", f"'{name}' is listed "
                f"{len(lines)} times")
    for name in done:
        if name not in rows:
            add("index-missing", f"{done[name]['category']}/{name}", "finished but has no row "
                "in the README index (run tools/update_index.py)")
    return problems


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Check that PLAN.md, the script folders and the README index agree.")
    p.add_argument("--root", default=".", help="the repository folder (default: here)")
    p.add_argument("--ignore", action="append", default=[], metavar="CODE",
                   help="don't report this kind of problem (repeatable; see --codes)")
    p.add_argument("--codes", action="store_true", help="list the kinds of problem and exit")
    p.add_argument("--format", choices=("text", "json"), default="text")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.codes:
        for code, meaning in CODES.items():
            print(f"{code:<16} {meaning}")
        return 0
    unknown = [c for c in args.ignore if c not in CODES]
    if unknown:
        print(f"Unknown code(s): {', '.join(unknown)}. See --codes.", file=sys.stderr)
        return 2
    try:
        problems = check(Path(args.root), set(args.ignore))
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 2
    if args.format == "json":
        print(json.dumps(problems, indent=2))
    elif problems:
        for p in problems:
            print(f"{p['code']:<16} {p['where']}: {p['message']}")
        print(f"\n{len(problems)} problem(s) found.")
    else:
        print("PLAN.md, the script folders and the README index all agree.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

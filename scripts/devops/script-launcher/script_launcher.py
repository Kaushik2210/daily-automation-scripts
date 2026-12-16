#!/usr/bin/env python3
"""Browse the scripts in this repository and run one without remembering where it lives.

It looks for scripts/<category>/<name>/<name_with_underscores>.py, reads each README to show what
the script is for, and can list, search, show usage, or run a script (with the arguments you give).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess  # web-ok: only --run starts a program; listing works offline
import sys
from pathlib import Path


def first_sentence(text: str, width: int = 90) -> str:
    flat = " ".join(text.split())
    m = re.match(r"(.+?[.!?])(\s|$)", flat)
    out = m.group(1) if m else flat
    return out if len(out) <= width else out[:width - 3].rstrip() + "..."


def read_sections(readme: Path) -> dict[str, str]:
    sections: dict[str, list[str]] = {}
    current = None
    try:
        text = readme.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    for line in text.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    return {k: "\n".join(v).strip() for k, v in sections.items()}


def discover(root: Path) -> list[dict]:
    """Every script found under root/scripts, sorted by category and name."""
    found = []
    base = root / "scripts"
    if not base.is_dir():
        return found
    for category in sorted(p for p in base.iterdir() if p.is_dir()):
        for folder in sorted(p for p in category.iterdir() if p.is_dir()):
            entry = folder / f"{folder.name.replace('-', '_')}.py"
            if not entry.is_file():
                continue
            sections = read_sections(folder / "README.md")
            found.append({"name": folder.name, "category": category.name,
                          "path": str(entry), "folder": str(folder),
                          "purpose": first_sentence(sections.get("Purpose", "")),
                          "has_readme": (folder / "README.md").is_file(),
                          "has_tests": any(folder.glob("test_*.py"))})
    return found


def matches(script: dict, term: str) -> bool:
    term = term.lower()
    return term in script["name"].lower() or term in script["purpose"].lower() or (
        term in script["category"].lower())


def resolve(scripts: list[dict], name: str) -> tuple[dict | None, list[dict]]:
    exact = [s for s in scripts if s["name"] == name]
    if len(exact) == 1:
        return exact[0], []
    close = [s for s in scripts if name.lower() in s["name"].lower()]
    return (close[0], []) if len(close) == 1 else (None, close or exact)


def render_list(scripts: list[dict]) -> str:
    out, category = [], None
    width = max((len(s["name"]) for s in scripts), default=0)
    for s in scripts:
        if s["category"] != category:
            category = s["category"]
            out.append(f"\n{category}")
        out.append(f"  {s['name'].ljust(width)}  {s['purpose']}")
    return "\n".join(out).strip("\n")


def render_show(script: dict) -> str:
    sections = read_sections(Path(script["folder"]) / "README.md")
    lines = [f"{script['name']}  ({script['category']})", "",
             sections.get("Purpose", "(no README)"), "", "Usage:",
             sections.get("Usage", "(none)")]
    lines.append("")
    lines.append(f"File: {script['path']}")
    return "\n".join(lines)


def choose_from_menu(scripts: list[dict], read=input, write=print) -> dict | None:
    write(render_list(scripts))
    write("")
    while True:
        try:
            answer = read("Type a name (or part of one), or q to quit: ").strip()
        except EOFError:
            return None
        if answer.lower() in ("q", "quit", "exit", ""):
            return None
        script, candidates = resolve(scripts, answer)
        if script:
            return script
        if candidates:
            write("Did you mean: " + ", ".join(c["name"] for c in candidates))
        else:
            write(f"Nothing matches '{answer}'.")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Browse and run the scripts in this repository.")
    p.add_argument("--root", default=".", help="the repository folder (default: here)")
    p.add_argument("--category", help="only show this category")
    p.add_argument("--search", help="only show scripts whose name or purpose contains this")
    p.add_argument("--show", metavar="NAME", help="show what a script does and how to use it")
    p.add_argument("--run", metavar="NAME",
                   help="run a script (a unique part of its name is enough)")
    p.add_argument("--args", default="", help="arguments to pass to the script, as one string")
    p.add_argument("--dry-run", action="store_true",
                   help="with --run, only print the command instead of running it")
    p.add_argument("--menu", action="store_true", help="pick a script from a numbered prompt")
    p.add_argument("--format", choices=("text", "json"), default="text")
    return p.parse_args(argv)


def run_script(script: dict, extra: list[str], dry: bool) -> int:
    command = [sys.executable, script["path"], *extra]
    shown = subprocess.list2cmdline(command) if os.name == "nt" else shlex.join(command)
    print("Running: " + shown, flush=True)
    if dry:
        print("(dry run - nothing was started)")
        return 0
    return subprocess.run(command, check=False).returncode


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    root = Path(args.root)
    scripts = discover(root)
    if not scripts:
        print(f"No scripts found under {root / 'scripts'} (expected "
              "scripts/<category>/<name>/<name>.py).", file=sys.stderr)
        return 1
    try:
        extra = shlex.split(args.args)
    except ValueError as exc:
        print(f"Can't read --args: {exc}", file=sys.stderr)
        return 2
    chosen = args.show or args.run
    if args.menu and not chosen:
        script = choose_from_menu(scripts)
        if script is None:
            return 0
        print()
        print(render_show(script))
        try:
            reply = input("\nRun it now? [y/N] ").strip().lower()
        except EOFError:
            reply = ""
        if reply == "y":
            return run_script(script, extra, args.dry_run)
        return 0
    if chosen:
        script, candidates = resolve(scripts, chosen)
        if not script:
            if candidates:
                print(f"'{chosen}' matches several scripts: "
                      + ", ".join(c["name"] for c in candidates), file=sys.stderr)
            else:
                print(f"No script called '{chosen}'. Try --search.", file=sys.stderr)
            return 2
        if args.run:
            return run_script(script, extra, args.dry_run)
        if args.format == "json":
            print(json.dumps(script, indent=2))
        else:
            print(render_show(script))
        return 0
    shown = [s for s in scripts if (not args.category or s["category"] == args.category)
             and (not args.search or matches(s, args.search))]
    if args.format == "json":
        print(json.dumps(shown, indent=2))
    elif shown:
        print(render_list(shown))
        print(f"\n{len(shown)} script(s). Use --show NAME for usage, --run NAME to run one.")
    else:
        print("No scripts match.")
    return 0 if shown else 1


if __name__ == "__main__":
    sys.exit(main())

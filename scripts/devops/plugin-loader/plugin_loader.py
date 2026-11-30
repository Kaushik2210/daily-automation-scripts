#!/usr/bin/env python3
"""Find small plugins in a folder, list them safely and run the one you pick.

A plugin is a Python file with an optional NAME, DESCRIPTION and VERSION, and a function
run(args) that returns an exit code (or text to print). Listing only *reads* the files (it never
runs their code); a plugin's code runs only when you ask for it by name with --run.
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import shlex
import sys
from pathlib import Path

ENTRY = "run"


def inspect_plugin(path: Path) -> dict:
    """Read a plugin's metadata without importing it."""
    info = {"file": path.name, "name": path.stem, "description": "", "version": "",
            "has_run": False, "problem": ""}
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (SyntaxError, ValueError, OSError) as exc:
        reason = f"line {exc.lineno}: {exc.msg}" if isinstance(exc, SyntaxError) else str(exc)
        info["problem"] = f"can't be read ({reason})"
        return info
    doc = ast.get_docstring(tree)
    if doc:
        info["description"] = doc.strip().splitlines()[0]
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(
                node.targets[0], ast.Name) and node.targets[0].id in ("NAME", "DESCRIPTION",
                                                                       "VERSION"):
            try:
                value = ast.literal_eval(node.value)
            except ValueError:
                continue
            if isinstance(value, str) and value.strip():
                info[node.targets[0].id.lower()] = value.strip()
        elif isinstance(node, ast.FunctionDef) and node.name == ENTRY:
            info["has_run"] = True
    if not info["has_run"]:
        info["problem"] = f"has no {ENTRY}(args) function"
    return info


def find_plugins(folder: Path) -> list[dict]:
    plugins = [inspect_plugin(p) for p in sorted(folder.glob("*.py")) if not p.name.startswith("_")]
    seen: dict[str, str] = {}
    for plugin in plugins:
        other = seen.get(plugin["name"])
        if other and not plugin["problem"]:
            plugin["problem"] = f"name '{plugin['name']}' is already used by {other}"
        seen.setdefault(plugin["name"], plugin["file"])
    return plugins


def load_module(path: Path):
    spec = importlib.util.spec_from_file_location(f"plugin_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_plugin(path: Path, args: list[str]) -> int:
    module = load_module(path)
    entry = getattr(module, ENTRY, None)
    if not callable(entry):
        raise ValueError(f"{path.name} has no {ENTRY}(args) function")
    result = entry(args)
    if result is None or result is True:
        return 0
    if result is False:
        return 1
    if isinstance(result, int):
        return result
    print(result)
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="List and run small plugins from a folder.")
    p.add_argument("folder", help="the folder holding the plugin .py files")
    p.add_argument("--run", metavar="NAME", help="run this plugin (this executes its code)")
    p.add_argument("--args", default="", help="arguments for the plugin, as one string")
    p.add_argument("--check", action="store_true",
                   help="exit 1 if any plugin has a problem (nothing is run)")
    p.add_argument("--format", choices=("text", "json"), default="text")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    folder = Path(args.folder)
    if not folder.is_dir():
        print(f"{folder} isn't a folder.", file=sys.stderr)
        return 2
    try:
        extra = shlex.split(args.args)
    except ValueError as exc:
        print(f"Can't read --args: {exc}", file=sys.stderr)
        return 2
    plugins = find_plugins(folder)
    if args.run:
        match = [p for p in plugins if args.run in (p["name"], p["file"], Path(p["file"]).stem)]
        if not match:
            names = ", ".join(p["name"] for p in plugins) or "none"
            print(f"No plugin called '{args.run}'. Available: {names}", file=sys.stderr)
            return 2
        plugin = match[0]
        if plugin["problem"]:
            print(f"Won't run {plugin['name']}: it {plugin['problem']}.", file=sys.stderr)
            return 2
        try:
            return run_plugin(folder / plugin["file"], extra)
        except SystemExit as exc:
            return exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
        except Exception as exc:  # a plugin may fail in any way; report it, don't crash
            print(f"Plugin {plugin['name']} failed: {exc.__class__.__name__}: {exc}",
                  file=sys.stderr)
            return 1
    if args.format == "json":
        print(json.dumps(plugins, indent=2))
    elif not plugins:
        print(f"No plugins found in {folder}.")
    else:
        width = max(len(p["name"]) for p in plugins)
        for p in plugins:
            version = f" v{p['version']}" if p["version"] else ""
            line = f"{p['name'].ljust(width)}  {p['description'] or '(no description)'}{version}"
            print(line + (f"   [PROBLEM: {p['problem']}]" if p["problem"] else ""))
        print(f"\n{len(plugins)} plugin(s). Run one with --run NAME.")
    if args.check:
        return 1 if any(p["problem"] for p in plugins) else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())

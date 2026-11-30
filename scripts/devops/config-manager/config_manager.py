#!/usr/bin/env python3
"""Read and change the shared settings of your scripts in one JSON config file.

Keys can be nested with dots (smtp.host). Values are read as JSON when they can be (so 587 is a
number and "true" a boolean). Passwords and tokens are hidden when listing. Changes only happen
with --apply, a backup of the old file is kept, and an optional schema checks the result first.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path

SECRET = re.compile(r"pass(word|wd)?|secret|token|api[_-]?key|private[_-]?key|credential",
                    re.IGNORECASE)
TYPES = {"str": str, "int": int, "float": (int, float), "bool": bool, "list": list, "dict": dict}


def parse_value(text: str):
    try:
        return json.loads(text)
    except ValueError:
        return text


def flatten(data: dict, prefix: str = "") -> dict:
    out = {}
    for key, value in data.items():
        full = f"{prefix}{key}"
        if isinstance(value, dict) and value:
            out.update(flatten(value, full + "."))
        else:
            out[full] = value
    return out


def get_path(data: dict, dotted: str):
    node = data
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            raise KeyError(dotted)
        node = node[part]
    return node


def set_path(data: dict, dotted: str, value) -> None:
    parts = dotted.split(".")
    if not all(parts):
        raise ValueError(f"'{dotted}' isn't a valid key")
    node = data
    for part in parts[:-1]:
        node = node.setdefault(part, {})
        if not isinstance(node, dict):
            raise ValueError(f"can't set {dotted}: '{part}' already holds a value, not a group")
    node[parts[-1]] = value


def unset_path(data: dict, dotted: str) -> None:
    parts = dotted.split(".")
    parents = []
    node = data
    for part in parts[:-1]:
        if not isinstance(node, dict) or part not in node:
            raise KeyError(dotted)
        parents.append((node, part))
        node = node[part]
    if not isinstance(node, dict) or parts[-1] not in node:
        raise KeyError(dotted)
    del node[parts[-1]]
    for parent, key in reversed(parents):  # tidy up groups that became empty
        if parent[key] == {}:
            del parent[key]


def is_secret(key: str) -> bool:
    return bool(SECRET.search(key.split(".")[-1]))


def display(key: str, value, reveal: bool) -> str:
    if is_secret(key) and not reveal and value not in (None, ""):
        return '"********"'
    return json.dumps(value, ensure_ascii=False)


def env_name(prefix: str, key: str) -> str:
    return prefix.rstrip("_") + "_" + re.sub(r"[^A-Za-z0-9]+", "_", key).upper()


def apply_env(data: dict, prefix: str, environ=None) -> dict[str, str]:
    """Override values with PREFIX_SECTION_KEY variables; returns {key: variable} for overrides."""
    environ = os.environ if environ is None else environ
    used = {}
    for key in flatten(data):
        var = env_name(prefix, key)
        if var in environ:
            set_path(data, key, parse_value(environ[var]))
            used[key] = var
    return used


def validate(data: dict, schema: dict) -> list[str]:
    problems = []
    for key, rule in schema.items():
        try:
            value = get_path(data, key)
        except KeyError:
            if rule.get("required"):
                problems.append(f"{key}: required but missing")
            continue
        kind = rule.get("type")
        if kind:
            if kind not in TYPES:
                problems.append(f"{key}: the schema uses an unknown type '{kind}'")
                continue
            ok = isinstance(value, TYPES[kind]) and not (kind in ("int", "float")
                                                         and isinstance(value, bool))
            if kind == "int" and isinstance(value, float):
                ok = False
            if not ok:
                problems.append(f"{key}: should be {kind}, found {json.dumps(value)}")
                continue
        if "choices" in rule and value not in rule["choices"]:
            problems.append(f"{key}: {json.dumps(value)} isn't one of {rule['choices']}")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if "min" in rule and value < rule["min"]:
                problems.append(f"{key}: {value} is below the minimum {rule['min']}")
            if "max" in rule and value > rule["max"]:
                problems.append(f"{key}: {value} is above the maximum {rule['max']}")
        if isinstance(value, str) and "pattern" in rule and not re.fullmatch(
                rule["pattern"], value):
            problems.append(f"{key}: {json.dumps(value)} doesn't match {rule['pattern']}")
    return problems


def load(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Can't read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object at the top level")
    return data


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Read and change shared settings in one JSON file.")
    p.add_argument("config", help="the JSON settings file")
    p.add_argument("--get", metavar="KEY", help="print one value")
    p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                   help="set a value (repeatable); VALUE is read as JSON when possible")
    p.add_argument("--unset", action="append", default=[], metavar="KEY",
                   help="remove a key (repeatable)")
    p.add_argument("--list", action="store_true", help="list every setting (the default)")
    p.add_argument("--schema", metavar="FILE", help="check the settings against this schema")
    p.add_argument("--env-prefix", metavar="PREFIX",
                   help="let variables like PREFIX_SMTP_HOST override settings when reading")
    p.add_argument("--show-secrets", action="store_true",
                   help="show passwords and tokens instead of ********")
    p.add_argument("--apply", action="store_true", help="really write the changes")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    path = Path(args.config)
    try:
        data = load(path)
        schema = None
        if args.schema:
            schema = json.loads(Path(args.schema).read_text(encoding="utf-8"))
            if not isinstance(schema, dict):
                raise ValueError("the schema must be a JSON object")
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 2
    changing = bool(args.set or args.unset)
    if changing and (args.get or args.env_prefix):
        print("--get and --env-prefix are for reading; don't combine them with --set/--unset.",
              file=sys.stderr)
        return 2
    new = json.loads(json.dumps(data))
    try:
        for item in args.set:
            key, sep, raw = item.partition("=")
            if not sep or not key.strip():
                print(f"--set needs KEY=VALUE, not '{item}'.", file=sys.stderr)
                return 2
            set_path(new, key.strip(), parse_value(raw))
        for key in args.unset:
            unset_path(new, key)
    except KeyError as exc:
        print(f"There is no setting called {exc.args[0]}.", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    overrides = apply_env(new, args.env_prefix) if args.env_prefix else {}
    problems = validate(new, schema) if schema else []

    if args.get:
        try:
            value = get_path(new, args.get)
        except KeyError:
            print(f"There is no setting called {args.get}.", file=sys.stderr)
            return 1
        hidden = is_secret(args.get) and not args.show_secrets
        print(value if isinstance(value, str) and not hidden
              else display(args.get, value, args.show_secrets))
        return 0

    if changing:
        before, after = flatten(data), flatten(new)
        for key in sorted(set(before) | set(after)):
            if key not in after:
                print(f"  remove  {key}")
            elif key not in before:
                print(f"  add     {key} = {display(key, after[key], args.show_secrets)}")
            elif before[key] != after[key]:
                print(f"  change  {key}: {display(key, before[key], args.show_secrets)} -> "
                      f"{display(key, after[key], args.show_secrets)}")
        if before == after:
            print("Nothing to change.")
        for problem in problems:
            print(f"  invalid {problem}", file=sys.stderr)
        if problems:
            print("Not written: the result doesn't match the schema.", file=sys.stderr)
            return 1
        if before == after:
            return 0
        if not args.apply:
            print(f"Dry run: nothing was written. Add --apply to update {path}.")
            return 0
        had_file = path.exists()
        if had_file:
            shutil.copy2(path, path.with_name(path.name + ".bak"))
        path.write_text(json.dumps(new, indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8")
        old = f" (old copy: {path.name}.bak)" if had_file else " (new file)"
        print(f"Updated {path}{old}")
        return 0

    flat = flatten(new)
    if not flat:
        print("(no settings)")
    for key in sorted(flat):
        note = f"   (from {overrides[key]})" if key in overrides else ""
        print(f"{key} = {display(key, flat[key], args.show_secrets)}{note}")
    for problem in problems:
        print(f"invalid: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

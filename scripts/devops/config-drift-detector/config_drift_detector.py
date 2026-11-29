"""Compare config files across environments and report missing keys and differing values."""
import argparse
import configparser
import fnmatch
import json
import re
import sys
from pathlib import Path

import yaml

SECRET_KEY = re.compile(r"(PASSWORD|PASSWD|SECRET|TOKEN|API_?KEY|PRIVATE|CREDENTIAL|DSN|AUTH)",
                        re.IGNORECASE)
URL_PASSWORD = re.compile(r"(://[^:/@\s]+:)[^@\s]+(@)")


def flatten(value, prefix=""):
    """Nested mappings and lists become dotted keys: {'a': {'b': 1}} -> {'a.b': '1'}."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            out.update(flatten(item, f"{prefix}.{key}" if prefix else str(key)))
        return out
    if isinstance(value, list):
        out = {}
        for index, item in enumerate(value):
            out.update(flatten(item, f"{prefix}.{index}"))
        return out
    return {prefix: "" if value is None else json.dumps(value) if not isinstance(value, str)
            else value}


def parse_env(text):
    values = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, sep, value = line.partition("=")
        if not sep:
            continue
        value = value.strip()
        if value[:1] in "\"'" and value.endswith(value[:1]) and len(value) > 1:
            value = value[1:-1]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
        values[key.strip()] = value
    return values


def load_config(path):
    text = path.read_text(encoding="utf-8-sig")
    suffix = path.suffix.lower()
    if suffix == ".json":
        return flatten(json.loads(text))
    if suffix in (".yaml", ".yml"):
        return flatten(yaml.safe_load(text) or {})
    if suffix in (".ini", ".cfg", ".conf"):
        parser = configparser.ConfigParser(interpolation=None)
        parser.optionxform = str
        parser.read_string(text)
        return {f"{section}.{key}": value for section in parser.sections()
                for key, value in parser[section].items()}
    return parse_env(text)  # .env files and anything unrecognised


def mask(key, value, reveal):
    if reveal or value == "":
        return value
    if SECRET_KEY.search(key.split(".")[-1]):
        return "***"
    return URL_PASSWORD.sub(r"\1***\2", value)


def compare(configs, ignore):
    """configs: {label: {key: value}}. Returns the drift report."""
    labels = list(configs)
    keys = sorted(set().union(*configs.values()))
    report = {"labels": labels, "missing": [], "different": [], "ignored": [], "same": 0}
    for key in keys:
        present = [label for label in labels if key in configs[label]]
        values = {label: configs[label][key] for label in present}
        missing = len(present) < len(labels)
        differs = len(set(values.values())) > 1
        if not missing and not differs:
            report["same"] += 1
            continue
        entry = {"key": key, "values": values,
                 "absent_in": [label for label in labels if label not in present]}
        if any(fnmatch.fnmatch(key, pattern) for pattern in ignore):
            report["ignored"].append(entry)
        elif missing:
            report["missing"].append(entry)
        else:
            report["different"].append(entry)
    return report


def render(report, reveal, fmt):
    labels = report["labels"]
    if fmt == "json":
        masked = {section: [{**e, "values": {label: mask(e["key"], v, reveal)
                                             for label, v in e["values"].items()}}
                            for e in report[section]]
                  for section in ("missing", "different", "ignored")}
        return json.dumps({"labels": labels, "same": report["same"], **masked}, indent=1)
    lines = []

    def table(title, entries):
        if not entries:
            return
        lines.append(f"\n{title} ({len(entries)})")
        grid = []
        for e in entries:
            cells = [mask(e["key"], e["values"][label], reveal) if label in e["values"] else "-"
                     for label in labels]
            cells = [c if len(c) <= 30 else c[:29] + "~" for c in cells]
            real = {e["values"][label] for label in labels if label in e["values"]}
            note = ("  (secret values differ)" if len(real) > 1 and len(set(cells)) < len(real)
                    else "")
            grid.append((e["key"], cells, note))
        key_width = max(len(key) for key, _, _ in grid)
        widths = [max(len(label), *(len(cells[i]) for _, cells, _ in grid))
                  for i, label in enumerate(labels)]
        header = "  ".join(f"{label:<{w}}" for label, w in zip(labels, widths, strict=True))
        lines.append(f"  {'':<{key_width}}  {header}".rstrip())
        for key, cells, note in grid:
            row = "  ".join(f"{c:<{w}}" for c, w in zip(cells, widths, strict=True))
            lines.append(f"  {key:<{key_width}}  {row}".rstrip() + note)

    table("MISSING FROM SOME ENVIRONMENTS (a dash means the key is absent)", report["missing"])
    table("DIFFERENT VALUES", report["different"])
    table("DIFFERENCES YOU CHOSE TO IGNORE", report["ignored"])
    drift = len(report["missing"]) + len(report["different"])
    head = (f"Compared {len(labels)} environments ({', '.join(labels)}): {drift} drifting key(s), "
            f"{len(report['ignored'])} ignored, {report['same']} identical.")
    return head + "\n" + "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Detect config drift between environments.")
    parser.add_argument("files", nargs="+", type=Path, help="two or more config files to compare")
    parser.add_argument("--labels", nargs="+", help="a name for each file (default: file names)")
    parser.add_argument("--ignore", action="append", default=[], metavar="KEY_PATTERN",
                        help="keys expected to differ, e.g. APP_ENV or 'db.*' (repeatable)")
    parser.add_argument("--show-secrets", action="store_true",
                        help="print secret-looking values instead of ***")
    parser.add_argument("--exit-zero", action="store_true", help="exit 0 even if there is drift")
    parser.add_argument("--format", choices=["text", "json"], default="text")
    args = parser.parse_args(argv)
    if len(args.files) < 2:
        parser.error("give at least two files to compare")
    labels = args.labels or [f.name for f in args.files]
    if len(labels) != len(args.files) or len(set(labels)) != len(labels):
        parser.error("--labels needs one distinct name per file")
    try:
        configs = {label: load_config(path) for label, path in zip(labels, args.files, strict=True)}
    except (OSError, ValueError, yaml.YAMLError, configparser.Error, UnicodeDecodeError) as err:
        print(f"Can't read the configs: {err}", file=sys.stderr)
        return 1
    report = compare(configs, args.ignore)
    print(render(report, args.show_secrets, args.format))
    drift = report["missing"] or report["different"]
    return 1 if drift and not args.exit_zero else 0


if __name__ == "__main__":
    sys.exit(main())

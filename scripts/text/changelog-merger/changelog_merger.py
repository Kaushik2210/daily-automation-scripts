#!/usr/bin/env python3
"""Merge several "Keep a Changelog" files into one, release by release.

Handy when a project is made of several parts (an API, a web app, a command line tool), each
with its own CHANGELOG, and you want a single set of release notes. Releases with the same
version are combined, sections like Added and Fixed are merged, identical entries are listed
once, and each entry says which file it came from.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SECTION_ORDER = ["added", "changed", "deprecated", "removed", "fixed", "security"]
RELEASE_HEADING = re.compile(
    r"^##\s+\[?(?P<version>[Uu]nreleased|v?\d[\w.+-]*)\]?\s*(?:[-–(]\s*(?P<date>[\d./-]+)\)?)?"
    r"\s*(?P<rest>.*)$")
SECTION_HEADING = re.compile(r"^###\s+(?P<name>.+?)\s*$")
BULLET = re.compile(r"^(?P<indent>\s*)[-*+]\s+(?P<text>.*)$")


def parse_changelog(text: str) -> dict[str, dict]:
    """Return {version: {'date': str|None, 'sections': {name: [entries]}}} for one file."""
    releases: dict[str, dict] = {}
    release = section = None
    for line in text.splitlines():
        m = RELEASE_HEADING.match(line)
        if m:
            version = m["version"].lstrip("vV") if m["version"][0].lower() != "u" \
                else "Unreleased"
            release = releases.setdefault(version, {"date": None, "sections": {}})
            release["date"] = m["date"] or release["date"]
            section = None
            continue
        if release is None:
            continue
        m = SECTION_HEADING.match(line)
        if m:
            section = release["sections"].setdefault(m["name"].strip(), [])
            continue
        m = BULLET.match(line)
        if m and section is not None and not m["indent"]:
            section.append(m["text"].strip())
        elif m and section:  # an indented bullet belongs to the entry above it
            section[-1] += "\n  - " + m["text"].strip()
        elif line.strip() and line.startswith((" ", "\t")) and section:
            section[-1] += " " + line.strip()
    return releases


def version_key(version: str) -> tuple:
    if version == "Unreleased":
        return (1, (), 0, "")
    m = re.match(r"(\d+(?:\.\d+)*)(?:[-+]?(.*))?$", version)
    nums = tuple(int(x) for x in m.group(1).split(".")) if m else ()
    pre = (m.group(2) or "") if m else version
    return (0, nums, 0 if pre else 1, pre)


def normalise(entry: str) -> str:
    return re.sub(r"[^\w]+", " ", entry.lower()).strip()


def label_for(path: Path) -> str:
    stem = path.stem
    for prefix in ("changelog-", "changelog_", "changes-", "history-"):
        if stem.lower().startswith(prefix) and len(stem) > len(prefix):
            return stem[len(prefix):]
    if stem.lower() in ("changelog", "changes", "history"):
        return path.resolve().parent.name or stem
    return stem


def section_sort_key(name: str) -> tuple:
    lowered = name.lower()
    return (SECTION_ORDER.index(lowered), "") if lowered in SECTION_ORDER else (
        len(SECTION_ORDER), lowered)


def merge(parsed: list[tuple[str, dict]]) -> dict[str, dict]:
    """Combine the per-file releases into {version: {'date', 'sections', 'dates'}}."""
    merged: dict[str, dict] = {}
    for label, releases in parsed:
        for version, data in releases.items():
            target = merged.setdefault(version, {"date": None, "dates": {}, "sections": {}})
            if data["date"]:
                target["dates"][label] = data["date"]
            for name, entries in data["sections"].items():
                canonical = next((n for n in target["sections"] if n.lower() == name.lower()),
                                 name)
                bucket = target["sections"].setdefault(canonical, {})
                for entry in entries:
                    item = bucket.setdefault(normalise(entry), {"text": entry, "sources": []})
                    if label not in item["sources"]:
                        item["sources"].append(label)
    for data in merged.values():
        if data["dates"]:
            data["date"] = max(data["dates"].values(), key=date_sort_key)
    return merged


def date_sort_key(value: str) -> tuple:
    parts = re.split(r"[./-]", value)
    nums = [int(p) for p in parts if p.isdigit()]
    return tuple(nums if len(parts[0]) == 4 else nums[::-1])


def render_markdown(merged: dict, title: str, labels: bool, many: bool) -> str:
    out = [f"# {title}", ""]
    for version in sorted(merged, key=version_key, reverse=True):
        data = merged[version]
        heading = f"## [{version}]" + (f" - {data['date']}" if data["date"] else "")
        out += [heading, ""]
        for name in sorted(data["sections"], key=section_sort_key):
            items = data["sections"][name].values()
            if not items:
                continue
            out += [f"### {name}"]
            for item in items:
                suffix = f" ({', '.join(item['sources'])})" if labels and many else ""
                first, _, rest = item["text"].partition("\n")
                out.append(f"- {first}{suffix}" + (f"\n{rest}" if rest else ""))
            out.append("")
    return "\n".join(out).rstrip() + "\n"


def to_json(merged: dict) -> list[dict]:
    return [{"version": v, "date": merged[v]["date"],
             "sections": {n: [{"text": i["text"], "sources": i["sources"]}
                              for i in merged[v]["sections"][n].values()]
                          for n in sorted(merged[v]["sections"], key=section_sort_key)}}
            for v in sorted(merged, key=version_key, reverse=True)]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Merge several changelogs into one.")
    p.add_argument("files", nargs="+", help="the CHANGELOG files to merge")
    p.add_argument("--labels", metavar="A,B,C",
                   help="names for the files, in order (default: taken from the file names, "
                        "so changelog-api.md becomes 'api')")
    p.add_argument("--no-labels", action="store_true",
                   help="don't mark which file each entry came from")
    p.add_argument("--title", default="Changelog", help="the heading of the merged file")
    p.add_argument("--since", metavar="VERSION", help="leave out releases older than this")
    p.add_argument("--no-unreleased", action="store_true", help="leave out the Unreleased part")
    p.add_argument("--format", choices=("markdown", "json"), default="markdown")
    p.add_argument("--output", "-o", help="write the result here instead of printing it")
    p.add_argument("--force", action="store_true", help="overwrite the output file if it exists")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    paths = [Path(f) for f in args.files]
    labels = [x.strip() for x in args.labels.split(",")] if args.labels else [
        label_for(p) for p in paths]
    if len(labels) != len(paths) or not all(labels):
        print(f"--labels needs exactly one name for each of the {len(paths)} files.",
              file=sys.stderr)
        return 1
    if len(set(labels)) != len(labels):
        print("Two files have the same label; give them different names with --labels.",
              file=sys.stderr)
        return 1
    parsed = []
    for path, label in zip(paths, labels, strict=True):
        try:
            releases = parse_changelog(path.read_text(encoding="utf-8", errors="replace"))
        except OSError as exc:
            print(f"Can't read {path}: {exc}", file=sys.stderr)
            return 1
        if not releases:
            print(f"Note: no releases found in {path} (expecting '## [1.2.3] - date' headings).",
                  file=sys.stderr)
        parsed.append((label, releases))
    merged = merge(parsed)
    if args.no_unreleased:
        merged.pop("Unreleased", None)
    if args.since:
        floor = version_key(args.since.lstrip("vV"))
        merged = {v: d for v, d in merged.items() if v == "Unreleased" or version_key(v) >= floor}
    if not merged:
        print("Nothing to merge: no releases found.", file=sys.stderr)
        return 1
    for version, data in merged.items():
        if len(set(data["dates"].values())) > 1:
            shown = ", ".join(f"{k}: {v}" for k, v in data["dates"].items())
            print(f"Note: {version} has different dates ({shown}); using {data['date']}.",
                  file=sys.stderr)
    if args.format == "json":
        result = json.dumps(to_json(merged), indent=2, ensure_ascii=False) + "\n"
    else:
        result = render_markdown(merged, args.title, not args.no_labels, len(paths) > 1)
    if args.output:
        target = Path(args.output)
        if target.exists() and not args.force:
            print(f"{target} already exists; add --force to overwrite it.", file=sys.stderr)
            return 1
        target.write_text(result, encoding="utf-8", newline="")
        print(f"Merged {len(paths)} changelog(s), {len(merged)} release(s) -> {target}")
    else:
        sys.stdout.write(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())

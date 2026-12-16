#!/usr/bin/env python3
"""Try a regular expression on some text and see exactly what it matches.

Shows every match with its position, the numbered and named groups, the text with the matches
marked, and optionally the result of a replacement. Patterns that can take exponential time
(like nested repeats such as (a+)+) are refused unless you allow them.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

try:  # Python 3.11+
    from re import _constants as sre_constants
    from re import _parser as sre_parse
except ImportError:  # pragma: no cover - older layouts
    sre_parse = sre_constants = None

MAX_INPUT = 1_000_000
FLAG_NAMES = {"i": re.IGNORECASE, "m": re.MULTILINE, "s": re.DOTALL, "x": re.VERBOSE,
              "a": re.ASCII}


def _has_unbounded_repeat(items) -> bool:
    for op, arg in items:
        if op in (sre_constants.MAX_REPEAT, sre_constants.MIN_REPEAT):
            if arg[1] == sre_constants.MAXREPEAT or _has_unbounded_repeat(arg[2]):
                return True
        elif op == sre_constants.SUBPATTERN:
            if _has_unbounded_repeat(arg[3]):
                return True
        elif op == sre_constants.BRANCH and any(
                _has_unbounded_repeat(branch) for branch in arg[1]):
            return True
    return False


def risky_parts(items) -> list[str]:
    """Describe constructs that can backtrack exponentially (a repeat inside a repeat)."""
    found: list[str] = []
    for op, arg in items:
        if op in (sre_constants.MAX_REPEAT, sre_constants.MIN_REPEAT):
            _low, high, body = arg
            if high == sre_constants.MAXREPEAT and _has_unbounded_repeat(body):
                found.append("a repeat inside an unbounded repeat, like (a+)+")
            found.extend(risky_parts(body))
        elif op == sre_constants.SUBPATTERN:
            found.extend(risky_parts(arg[3]))
        elif op == sre_constants.BRANCH:
            for branch in arg[1]:
                found.extend(risky_parts(branch))
    return found


def check_pattern(pattern: str, flags: int) -> list[str]:
    if sre_parse is None:
        return []
    try:
        parsed = sre_parse.parse(pattern, flags)
    except re.error:
        return []
    return sorted(set(risky_parts(parsed)))


def describe_flags(letters: str) -> int:
    flags = 0
    for ch in letters:
        if ch not in FLAG_NAMES:
            raise ValueError(f"Unknown flag '{ch}'. Use any of: {', '.join(FLAG_NAMES)}")
        flags |= FLAG_NAMES[ch]
    return flags


def line_col(text: str, offset: int) -> tuple[int, int]:
    line = text.count("\n", 0, offset) + 1
    return line, offset - (text.rfind("\n", 0, offset) + 1) + 1


def collect(regex: re.Pattern, text: str, limit: int) -> tuple[list[dict], bool]:
    names = {v: k for k, v in regex.groupindex.items()}
    out: list[dict] = []
    truncated = False
    for m in regex.finditer(text):
        if len(out) >= limit:
            truncated = True
            break
        line, col = line_col(text, m.start())
        groups = []
        for n in range(1, (regex.groups or 0) + 1):
            groups.append({"group": n, "name": names.get(n), "text": m.group(n),
                           "span": list(m.span(n)) if m.group(n) is not None else None})
        out.append({"index": len(out) + 1, "text": m.group(0), "start": m.start(),
                    "end": m.end(), "line": line, "column": col, "groups": groups})
    return out, truncated


def mark(text: str, matches: list[dict], width: int = 4000) -> str:
    pieces, last = [], 0
    for m in matches:
        if m["end"] == m["start"]:
            pieces.append(text[last:m["start"]] + "[[]]")
        else:
            pieces.append(text[last:m["start"]] + "[[" + text[m["start"]:m["end"]] + "]]")
        last = m["end"]
    pieces.append(text[last:])
    out = "".join(pieces)
    return out if len(out) <= width else out[:width] + "..."


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Test a regular expression against some text.")
    p.add_argument("pattern", help="the regular expression (Python syntax)")
    p.add_argument("--text", help="the text to search")
    p.add_argument("--file", help="read the text to search from this file")
    p.add_argument("--flags", default="", metavar="LETTERS",
                   help="any of i (ignore case), m (multiline), s (dot matches newline), "
                        "x (verbose), a (ASCII only)")
    p.add_argument("--replace", metavar="TEMPLATE",
                   help=r"also show the text with each match replaced (\1, \g<name> allowed)")
    p.add_argument("--max-matches", type=int, default=50,
                   help="stop listing after this many matches (default 50)")
    p.add_argument("--allow-slow", action="store_true",
                   help="run patterns that look like they could take exponential time")
    p.add_argument("--format", choices=("text", "json"), default="text")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if (args.text is None) == (args.file is None):
        print("Give the text with either --text or --file.", file=sys.stderr)
        return 2
    if args.max_matches < 1:
        print("--max-matches must be at least 1.", file=sys.stderr)
        return 2
    try:
        flags = describe_flags(args.flags.lower())
        text = args.text if args.text is not None else Path(args.file).read_text(
            encoding="utf-8", errors="replace")
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 2
    if len(text) > MAX_INPUT:
        print(f"The text is {len(text):,} characters; the limit is {MAX_INPUT:,}.",
              file=sys.stderr)
        return 2
    try:
        regex = re.compile(args.pattern, flags)
    except re.error as exc:
        where = f" at position {exc.pos}" if exc.pos is not None else ""
        print(f"Invalid pattern: {exc.msg}{where}", file=sys.stderr)
        return 2
    risks = check_pattern(args.pattern, flags)
    if risks and not args.allow_slow:
        print("Refusing to run: this pattern contains " + "; ".join(risks) + ".\n"
              "On the wrong text it can take practically forever. Rewrite it, or add "
              "--allow-slow if you're sure.", file=sys.stderr)
        return 2
    try:
        replaced = regex.sub(args.replace, text) if args.replace is not None else None
    except (re.error, IndexError) as exc:
        print(f"Invalid replacement: {exc}", file=sys.stderr)
        return 2
    matches, truncated = collect(regex, text, args.max_matches)
    if args.format == "json":
        print(json.dumps({"pattern": args.pattern, "flags": args.flags, "matches": matches,
                          "truncated": truncated, "replaced": replaced},
                         indent=2, ensure_ascii=False))
        return 0 if matches else 1
    if not matches:
        print("No matches.")
        return 1
    print(f"{len(matches)}{'+' if truncated else ''} match(es) for /{args.pattern}/"
          f"{args.flags}:")
    for m in matches:
        print(f"  {m['index']}. {m['text']!r} at line {m['line']}, column {m['column']} "
              f"(characters {m['start']}-{m['end']})")
        for g in m["groups"]:
            label = f"{g['group']}" + (f" ({g['name']})" if g["name"] else "")
            print(f"       group {label}: {g['text']!r}")
    if truncated:
        print(f"  ... more matches not shown (--max-matches {args.max_matches})")
    if len(text) <= 4000:
        print("\nMatches marked in the text:")
        print(mark(text, matches))
    if replaced is not None:
        print("\nAfter replacing:")
        print(replaced)
    return 0


if __name__ == "__main__":
    sys.exit(main())

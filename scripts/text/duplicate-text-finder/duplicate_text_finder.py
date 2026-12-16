#!/usr/bin/env python3
"""Find paragraphs that are repeated, or nearly repeated, across a set of text files.

Paragraphs are compared by the overlap of their three-word phrases (Jaccard similarity), so a
paragraph with one changed word still counts as a near-duplicate. An index of those phrases
means only paragraphs that share something are compared, which keeps big folders fast.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

EXTENSIONS = (".md", ".txt", ".markdown", ".rst")
WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)?")
SHINGLE = 3


def find_files(paths: list[str], extensions: tuple[str, ...]) -> list[Path]:
    found: dict[str, Path] = {}
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                parts = f.relative_to(p).parts
                if f.is_file() and f.suffix.lower() in extensions and not any(
                        x.startswith(".") for x in parts):
                    found[str(f.resolve())] = f
        elif p.is_file():
            found[str(p.resolve())] = p
        else:
            raise FileNotFoundError(f"Not found: {raw}")
    return list(found.values())


def paragraphs(text: str) -> list[tuple[int, str]]:
    """(line number, text) for each blank-line separated block that isn't just a heading."""
    out, current, start = [], [], 0
    for number, line in enumerate(text.splitlines() + [""], 1):
        if line.strip():
            if not current:
                start = number
            current.append(line.strip())
        elif current:
            block = " ".join(current)
            if not (len(current) == 1 and block.startswith("#")):
                out.append((start, block))
            current = []
    return out


def words_of(text: str) -> list[str]:
    return [w.lower() for w in WORD.findall(text)]


def shingles(words: list[str]) -> frozenset[tuple[str, ...]]:
    if len(words) < SHINGLE:
        return frozenset([tuple(words)]) if words else frozenset()
    return frozenset(tuple(words[i:i + SHINGLE]) for i in range(len(words) - SHINGLE + 1))


def jaccard(a: frozenset, b: frozenset) -> float:
    union = len(a | b)
    return len(a & b) / union if union else 0.0


class Block:
    __slots__ = ("file", "line", "text", "words", "shingles")

    def __init__(self, file: str, line: int, text: str):
        self.file, self.line, self.text = file, line, text
        self.words = words_of(text)
        self.shingles = shingles(self.words)


def collect(files: list[Path], min_words: int) -> list[Block]:
    blocks = []
    for f in files:
        text = f.read_text(encoding="utf-8", errors="replace")
        for line, para in paragraphs(text):
            block = Block(str(f), line, para)
            if len(block.words) >= min_words:
                blocks.append(block)
    return blocks


def similar_pairs(blocks: list[Block], threshold: float) -> list[tuple[int, int, float]]:
    index: dict[tuple[str, ...], list[int]] = {}
    for i, b in enumerate(blocks):
        for sh in b.shingles:
            index.setdefault(sh, []).append(i)
    pairs = []
    for i, b in enumerate(blocks):
        seen: dict[int, int] = {}
        for sh in b.shingles:
            for j in index[sh]:
                if j > i:
                    seen[j] = seen.get(j, 0) + 1
        for j, shared in seen.items():  # `shared` is the size of the intersection
            score = shared / (len(b.shingles) + len(blocks[j].shingles) - shared)
            if score >= threshold:
                pairs.append((i, j, score))
    return pairs


def group(blocks: list[Block], pairs: list[tuple[int, int, float]]) -> list[dict]:
    parent = list(range(len(blocks)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, j, _s in pairs:
        parent[find(i)] = find(j)
    clusters: dict[int, list[int]] = {}
    for member in sorted({k for i, j, _s in pairs for k in (i, j)}):
        clusters.setdefault(find(member), []).append(member)
    out = []
    for members in clusters.values():
        first = blocks[members[0]]
        items = [{"file": blocks[m].file, "line": blocks[m].line,
                  "similarity": round(jaccard(first.shingles, blocks[m].shingles), 3)}
                 for m in members]
        exact = all(blocks[m].words == first.words for m in members)
        out.append({"exact": exact, "text": first.text, "locations": items,
                    "words": len(first.words)})
    out.sort(key=lambda g: (-len(g["locations"]), g["locations"][0]["file"],
                            g["locations"][0]["line"]))
    return out


def excerpt(text: str, width: int = 90) -> str:
    return text if len(text) <= width else text[:width - 3].rstrip() + "..."


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Find repeated and nearly repeated paragraphs across text files.")
    p.add_argument("paths", nargs="+", help="files or folders to compare")
    p.add_argument("--threshold", type=float, default=0.5,
                   help="how similar two paragraphs must be, 0 to 1 (default 0.5)")
    p.add_argument("--min-words", type=int, default=8,
                   help="ignore paragraphs shorter than this (default 8)")
    p.add_argument("--exact", action="store_true", help="only report identical paragraphs")
    p.add_argument("--ext", action="append", metavar=".EXT",
                   help="file types to read (default: .md .txt .markdown .rst); repeatable")
    p.add_argument("--format", choices=("text", "json"), default="text")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not 0 < args.threshold <= 1 or args.min_words < 1:
        print("--threshold must be above 0 and at most 1, and --min-words at least 1.",
              file=sys.stderr)
        return 2
    exts = tuple(e.lower() if e.startswith(".") else "." + e.lower()
                 for e in args.ext) if args.ext else EXTENSIONS
    try:
        files = find_files(args.paths, exts)
        blocks = collect(files, args.min_words)
    except OSError as exc:
        print(f"Can't read the files: {exc}", file=sys.stderr)
        return 2
    if not files:
        print("No text files found.", file=sys.stderr)
        return 2
    groups = group(blocks, similar_pairs(blocks, 1.0 if args.exact else args.threshold))
    if args.exact:
        groups = [g for g in groups if g["exact"]]
    if args.format == "json":
        print(json.dumps({"files": len(files), "paragraphs": len(blocks), "groups": groups},
                         indent=2, ensure_ascii=False))
    elif not groups:
        print(f"No repeated paragraphs found ({len(blocks)} paragraphs in {len(files)} file(s)).")
    else:
        for n, g in enumerate(groups, 1):
            kind = "identical" if g["exact"] else "near-duplicate"
            print(f"{n}. {kind}, {g['words']} words: {excerpt(g['text'])}")
            for loc in g["locations"]:
                same = "" if loc is g["locations"][0] else f"  ({loc['similarity']:.0%} similar)"
                print(f"   {loc['file']}:{loc['line']}{same}")
        print(f"\n{len(groups)} group(s) of repeated text in {len(blocks)} paragraphs "
              f"from {len(files)} file(s).")
    return 1 if groups else 0


if __name__ == "__main__":
    sys.exit(main())

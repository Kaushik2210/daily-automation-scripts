#!/usr/bin/env python3
"""Rank the documents in a folder by how well they match a query, using TF-IDF.

Each document and the query become weighted word vectors (rare words count more than common
ones) and are compared by cosine similarity. The output shows which words made each document
match. Use --like FILE to find the documents most similar to one you already have.
"""

# ruff: noqa: SIM905
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

EXTENSIONS = (".md", ".txt", ".markdown", ".rst")
TOKEN = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)?")
STOPWORDS = frozenset("""
a about after all also an and any are as at be because been but by can could did do does for from
had has have he her his how i if in into is it its just may me more most my no not of on one or our
out so some than that the their them then there these they this those to too up us was we were what
when which who will with would you your
""".split())


def stem(word: str) -> str:
    """A very small stemmer: running -> run, cities -> city, plans -> plan."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 5 and word.endswith("ing"):
        base = word[:-3]
        return base[:-1] if len(base) > 2 and base[-1] == base[-2] else base
    if len(word) > 4 and word.endswith("ed"):
        base = word[:-2]
        return base[:-1] if len(base) > 2 and base[-1] == base[-2] else base
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def terms(text: str, keep_stopwords: bool = False) -> list[str]:
    out = []
    for raw in TOKEN.findall(text.lower()):
        word = raw.replace("'", "")
        if len(word) < 2 or (not keep_stopwords and word in STOPWORDS):
            continue
        out.append(stem(word))
    return out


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


def idf_table(doc_terms: list[Counter]) -> dict[str, float]:
    n = len(doc_terms)
    df: Counter = Counter()
    for counts in doc_terms:
        df.update(counts.keys())
    return {t: math.log((1 + n) / (1 + d)) + 1 for t, d in df.items()}


def vector(counts: Counter, idf: dict[str, float]) -> dict[str, float]:
    """Sub-linear TF times IDF, scaled to unit length. Words no document has are dropped."""
    raw = {t: (1 + math.log(c)) * idf[t] for t, c in counts.items() if t in idf}
    norm = math.sqrt(sum(v * v for v in raw.values()))
    return {t: v / norm for t, v in raw.items()} if norm else {}


def rank(docs: list[tuple[str, Counter]], query_counts: Counter) -> list[dict]:
    idf = idf_table([c for _p, c in docs])
    qvec = vector(query_counts, idf)
    results = []
    for path, counts in docs:
        dvec = vector(counts, idf)
        shared = {t: qvec[t] * dvec[t] for t in qvec if t in dvec}
        score = sum(shared.values())
        if score > 0:
            top = sorted(shared.items(), key=lambda kv: (-kv[1], kv[0]))
            results.append({"path": path, "score": round(score, 4),
                            "terms": [(t, round(w, 4)) for t, w in top]})
    results.sort(key=lambda r: (-r["score"], r["path"]))
    return results


def title_of(path: Path) -> str:
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                stripped = line.strip()
                if stripped:
                    return stripped.lstrip("#").strip()[:70] or path.stem
    except OSError:
        pass
    return path.stem


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Rank documents against a query with TF-IDF.")
    p.add_argument("paths", nargs="+", help="documents or folders to search")
    p.add_argument("-q", "--query", help="the words to look for")
    p.add_argument("--like", metavar="FILE",
                   help="use this file's text as the query (find similar documents)")
    p.add_argument("--top", type=int, default=5, help="how many results to show (default 5)")
    p.add_argument("--min-score", type=float, default=0.0,
                   help="hide results scoring below this (0 to 1)")
    p.add_argument("--explain", type=int, default=3, metavar="N",
                   help="how many matching words to show per result (default 3)")
    p.add_argument("--ext", action="append", metavar=".EXT",
                   help="file types to read (default: .md .txt .markdown .rst); repeatable")
    p.add_argument("--format", choices=("text", "json"), default="text")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if bool(args.query) == bool(args.like):
        print("Give either --query or --like FILE.", file=sys.stderr)
        return 1
    if args.top < 1 or args.explain < 0 or not 0 <= args.min_score <= 1:
        print("--top must be at least 1, --explain 0 or more, --min-score between 0 and 1.",
              file=sys.stderr)
        return 1
    exts = tuple(e.lower() if e.startswith(".") else "." + e.lower()
                 for e in args.ext) if args.ext else EXTENSIONS
    try:
        files = find_files(args.paths, exts)
        if args.like:
            like = Path(args.like)
            query_text = like.read_text(encoding="utf-8", errors="replace")
            skip = str(like.resolve())
        else:
            query_text, skip = args.query, None
        docs = [(str(f), Counter(terms(f.read_text(encoding="utf-8", errors="replace"))))
                for f in files]
        resolved = {str(f): str(f.resolve()) for f in files}
    except OSError as exc:
        print(f"Can't read the documents: {exc}", file=sys.stderr)
        return 1
    if not docs:
        print("No documents found to search.", file=sys.stderr)
        return 1
    query_counts = Counter(terms(query_text))
    if not query_counts:
        print("The query has no searchable words (only stop words, numbers or symbols).",
              file=sys.stderr)
        return 1
    results = rank(docs, query_counts)
    if skip:
        results = [r for r in results if resolved[r["path"]] != skip]
    results = [r for r in results if r["score"] >= args.min_score][:args.top]
    for r in results:
        r["title"] = title_of(Path(r["path"]))
        r["terms"] = r["terms"][:args.explain]
    if args.format == "json":
        print(json.dumps(results, indent=2, ensure_ascii=False))
    elif not results:
        print("No documents match.")
    else:
        for i, r in enumerate(results, 1):
            why = ", ".join(t for t, _w in r["terms"])
            line = f"{i}. {r['score']:.3f}  {r['path']}  - {r['title']}"
            print(line + (f"  [matched: {why}]" if why else ""))
    return 0 if results else 1


if __name__ == "__main__":
    sys.exit(main())

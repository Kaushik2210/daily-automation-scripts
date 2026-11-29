#!/usr/bin/env python3
"""Search the text of many PDF files at once and see the file, page and a snippet for each hit.

Words are matched without regard to capitals or accents; "quoted phrases" must appear as written.
Extracting text from big PDFs is slow, so with --cache the text is saved in a JSON file and only
new or changed PDFs are read again next time.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PyPdfError

CACHE_VERSION = 1
QUERY_PART = re.compile(r'"([^"]+)"|(\S+)')


def fold(text: str) -> str:
    """Lower-case, remove accents and squeeze whitespace, so matching is forgiving."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(plain.split())


def find_pdfs(paths: list[str]) -> list[Path]:
    found: dict[str, Path] = {}
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and f.suffix.lower() == ".pdf" and not any(
                        part.startswith(".") for part in f.relative_to(p).parts):
                    found[str(f.resolve())] = f
        elif p.is_file():
            found[str(p.resolve())] = p
        else:
            raise FileNotFoundError(f"Not found: {raw}")
    return list(found.values())


def read_pages(path: Path) -> list[str]:
    """The text of each page. Raises PyPdfError/ValueError when the PDF can't be read."""
    reader = PdfReader(str(path))
    if reader.is_encrypted and not reader.decrypt(""):
        raise ValueError("it is password protected")
    return [page.extract_text() or "" for page in reader.pages]


def load_cache(path: Path) -> dict:
    if not path.exists():
        return {"version": CACHE_VERSION, "files": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Can't read the cache {path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("version") != CACHE_VERSION or not isinstance(
            data.get("files"), dict):
        raise ValueError(f"{path} exists but isn't a cache made by this tool; "
                         "pick another name or remove it")
    return data


def build(files: list[Path], cache: dict | None) -> tuple[dict, dict]:
    """Return ({path: {'pages': [...]}}, stats) reading only what the cache can't supply."""
    corpus, stats = {}, {"read": 0, "cached": 0, "skipped": [], "no_text": []}
    for f in files:
        stat = f.stat()
        key = str(f)
        old = (cache or {"files": {}})["files"].get(key)
        if old and old.get("size") == stat.st_size and old.get("mtime") == int(stat.st_mtime):
            entry = old
            stats["cached"] += 1
        else:
            try:
                pages = read_pages(f)
            except (PyPdfError, ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
                stats["skipped"].append((key, str(exc) or exc.__class__.__name__))
                continue
            entry = {"size": stat.st_size, "mtime": int(stat.st_mtime), "pages": pages}
            stats["read"] += 1
        corpus[key] = entry
        if not any(p.strip() for p in entry["pages"]):
            stats["no_text"].append(key)
    return corpus, stats


def parse_query(query: str) -> list[str]:
    return [fold(m.group(1) or m.group(2)) for m in QUERY_PART.finditer(query)
            if fold(m.group(1) or m.group(2))]


def snippet(text: str, needles: list[str], width: int) -> str:
    flat = " ".join(text.split())
    folded, mapping = fold_with_map(flat)
    found = [i for i in (folded.find(n) for n in needles) if i != -1]
    if not found:
        return flat[:width]
    begin = max(0, mapping[min(found)] - width // 3)
    end = min(len(flat), begin + width)
    return ("..." if begin else "") + flat[begin:end] + ("..." if end < len(flat) else "")


def fold_with_map(text: str) -> tuple[str, list[int]]:
    """Folded text plus, for each folded character, its position in the original."""
    out, mapping = [], []
    for i, ch in enumerate(text):
        for piece in unicodedata.normalize("NFKD", ch.lower()):
            if not unicodedata.combining(piece):
                out.append(piece)
                mapping.append(i)
    return "".join(out), mapping


def search(corpus: dict, needles: list[str], match_any: bool, width: int) -> list[dict]:
    hits = []
    for path, entry in corpus.items():
        for number, text in enumerate(entry["pages"], 1):
            haystack = fold(text)
            counts = [haystack.count(n) for n in needles]
            ok = any(counts) if match_any else all(counts)
            if ok:
                present = [n for n, c in zip(needles, counts, strict=True) if c]
                hits.append({"file": path, "page": number, "matches": sum(counts),
                             "snippet": snippet(text, present, width)})
    hits.sort(key=lambda h: (-h["matches"], h["file"], h["page"]))
    return hits


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Search the text of many PDF files at once.")
    p.add_argument("paths", nargs="+", help="PDF files or folders (searched recursively)")
    p.add_argument("-q", "--query", required=True,
                   help='words to find; "quote phrases"; a page must contain all of them')
    p.add_argument("--any", action="store_true", help="a page matches if it has any of the words")
    p.add_argument("--cache", metavar="FILE",
                   help="keep extracted text in this JSON file so unchanged PDFs aren't re-read")
    p.add_argument("--limit", type=int, default=20, help="most hits to show (default 20)")
    p.add_argument("--snippet", type=int, default=100, help="snippet length (default 100)")
    p.add_argument("--format", choices=("text", "json"), default="text")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    needles = parse_query(args.query)
    if not needles:
        print("The query is empty.", file=sys.stderr)
        return 2
    if args.limit < 1 or args.snippet < 20:
        print("--limit must be at least 1 and --snippet at least 20.", file=sys.stderr)
        return 2
    try:
        files = find_pdfs(args.paths)
        cache_path = Path(args.cache) if args.cache else None
        cache = load_cache(cache_path) if cache_path else None
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 2
    if not files:
        print("No PDF files found.", file=sys.stderr)
        return 2
    corpus, stats = build(files, cache)
    for path, why in stats["skipped"]:
        print(f"Skipped {path}: {why}", file=sys.stderr)
    for path in stats["no_text"]:
        print(f"Note: {path} has no text to search (a scan or images only?)", file=sys.stderr)
    if cache_path and (stats["read"] or not cache_path.exists()):
        try:
            cache_path.write_text(json.dumps({"version": CACHE_VERSION, "files": corpus}),
                                  encoding="utf-8")
        except OSError as exc:
            print(f"Couldn't save the cache: {exc}", file=sys.stderr)
    hits = search(corpus, needles, args.any, args.snippet)
    shown = hits[:args.limit]
    if args.format == "json":
        print(json.dumps({"searched": len(corpus), "hits": len(hits), "results": shown},
                         indent=2, ensure_ascii=False))
    else:
        print(f"Searched {len(corpus)} PDF(s) ({stats['read']} read, {stats['cached']} from "
              "the cache)." if cache_path else f"Searched {len(corpus)} PDF(s).")
        if not hits:
            print(f"No page matches: {args.query}")
        for h in shown:
            print(f"{h['file']}  page {h['page']}  ({h['matches']} match(es))")
            print(f"    {h['snippet']}")
        if len(hits) > len(shown):
            print(f"... and {len(hits) - len(shown)} more (raise --limit)")
    return 0 if hits else 1


if __name__ == "__main__":
    sys.exit(main())

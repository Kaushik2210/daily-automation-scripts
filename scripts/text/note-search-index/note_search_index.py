#!/usr/bin/env python3
"""Search a folder of notes with a small full-text index.

Index the notes in memory for one search, or save the index to a JSON file and reuse it. Queries
support AND (the default), OR, "exact phrases", prefix* words and -excluded words. Results are
ranked with BM25, with a boost for matches in the title, and show a snippet around the match.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

DEFAULT_EXTENSIONS = (".md", ".txt", ".markdown")
TOKEN = re.compile(r"[^\W_]+(?:'[^\W_]+)?")
INDEX_VERSION = 1
K1, B, TITLE_BOOST = 1.5, 0.75, 3.0


def tokenize(text: str) -> list[str]:
    return [t.lower() for t in TOKEN.findall(text)]


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def find_files(paths: list[str], extensions: tuple[str, ...]) -> list[Path]:
    found: dict[str, Path] = {}
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                parts = f.relative_to(p).parts
                if f.is_file() and f.suffix.lower() in extensions and not any(
                        x.startswith(".") for x in parts):
                    found[str(f)] = f
        elif p.is_file():
            found[str(p)] = p
        else:
            raise FileNotFoundError(f"Not found: {raw}")
    return list(found.values())


def title_of(text: str, path: Path) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            return stripped.lstrip("#").strip() or path.stem
        if stripped:
            break
    return path.stem.replace("-", " ").replace("_", " ")


def build_index(files: list[Path]) -> dict:
    docs, postings = [], {}
    for doc_id, path in enumerate(files):
        text = read_text(path)
        title = title_of(text, path)
        words = tokenize(text)
        title_words = set(tokenize(title))
        stat = path.stat()
        docs.append({"path": str(path), "title": title, "length": len(words),
                     "size": stat.st_size, "mtime": int(stat.st_mtime)})
        positions: dict[str, list[int]] = {}
        for pos, word in enumerate(words):
            positions.setdefault(word, []).append(pos)
        for word, pos_list in positions.items():
            postings.setdefault(word, {})[str(doc_id)] = {
                "pos": pos_list, "title": word in title_words}
    return {"version": INDEX_VERSION, "docs": docs, "postings": postings}


def load_index(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Can't read the index {path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("version") != INDEX_VERSION:
        raise ValueError(f"{path} is not an index made by this tool (or an older version)")
    return data


def stale_files(index: dict) -> list[str]:
    changed = []
    for doc in index["docs"]:
        p = Path(doc["path"])
        try:
            stat = p.stat()
        except OSError:
            changed.append(doc["path"])
            continue
        if stat.st_size != doc["size"] or int(stat.st_mtime) != doc["mtime"]:
            changed.append(doc["path"])
    return changed


# ----- queries -------------------------------------------------------------------------------

QUERY_PART = re.compile(r'(-?)"([^"]*)"|(\S+)')


def parse_query(query: str) -> list[list[dict]]:
    """Return OR-groups; each group is a list of clauses that must all hold."""
    groups: list[list[dict]] = [[]]
    for m in QUERY_PART.finditer(query):
        negative = bool(m.group(1))
        if m.group(2) is not None:
            words = tokenize(m.group(2))
            if words:
                groups[-1].append({"kind": "phrase", "words": words, "not": negative})
            continue
        token = m.group(3)
        if token == "OR":
            if groups[-1]:
                groups.append([])
            continue
        if token == "AND":
            continue
        negative = token.startswith("-") and len(token) > 1
        if negative:
            token = token[1:]
        prefix = token.endswith("*")
        words = tokenize(token)
        if not words:
            continue
        if prefix:
            clause = {"kind": "prefix", "words": words[-1:], "not": negative}
        elif len(words) > 1:  # "well-known" or "don't stop" is searched as a phrase
            clause = {"kind": "phrase", "words": words, "not": negative}
        else:
            clause = {"kind": "term", "words": words, "not": negative}
        groups[-1].append(clause)
    return [g for g in groups if g]


def term_docs(index: dict, word: str) -> dict[str, dict]:
    return index["postings"].get(word, {})


def clause_match(index: dict, clause: dict) -> dict[str, list[int]]:
    """Map doc id -> match positions for one clause (before negation)."""
    kind = clause["kind"]
    if kind == "term":
        return {d: e["pos"] for d, e in term_docs(index, clause["words"][0]).items()}
    if kind == "prefix":
        prefix = clause["words"][0]
        out: dict[str, list[int]] = {}
        for word, entries in index["postings"].items():
            if word.startswith(prefix):
                for d, e in entries.items():
                    out.setdefault(d, []).extend(e["pos"])
        return {d: sorted(p) for d, p in out.items()}
    first = term_docs(index, clause["words"][0])
    out = {}
    for d, entry in first.items():
        others = [term_docs(index, w).get(d) for w in clause["words"][1:]]
        if any(o is None for o in others):
            continue
        hits = [p for p in entry["pos"]
                if all(p + i + 1 in set(o["pos"]) for i, o in enumerate(others))]
        if hits:
            out[d] = hits
    return out


def clause_words(index: dict, clause: dict) -> list[str]:
    if clause["kind"] == "prefix":
        return [w for w in index["postings"] if w.startswith(clause["words"][0])]
    return clause["words"]


def bm25(index: dict, doc_id: str, words: list[str]) -> float:
    docs = index["docs"]
    n = len(docs)
    avg = (sum(d["length"] for d in docs) / n) or 1
    length = docs[int(doc_id)]["length"]
    score = 0.0
    for word in words:
        entry = term_docs(index, word).get(doc_id)
        if not entry:
            continue
        df = len(index["postings"][word])
        idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
        tf = len(entry["pos"])
        part = idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * length / avg))
        score += part * TITLE_BOOST if entry["title"] else part
    return score


def search(index: dict, query: str) -> list[tuple[str, float, list[int]]]:
    """Return (doc id, score, match positions), best first."""
    groups = parse_query(query)
    if not groups or not any(c for g in groups for c in g if not c["not"]):
        return []
    results: dict[str, tuple[float, set[int]]] = {}
    all_docs = {str(i) for i in range(len(index["docs"]))}
    for group in groups:
        candidates = set(all_docs)
        positions: dict[str, set[int]] = {}
        words: list[str] = []
        for clause in group:
            matches = clause_match(index, clause)
            if clause["not"]:
                candidates -= set(matches)
                continue
            candidates &= set(matches)
            for d, pos in matches.items():
                positions.setdefault(d, set()).update(pos)
            words.extend(clause_words(index, clause))
        if not any(not c["not"] for c in group):
            continue
        for d in candidates:
            score = bm25(index, d, words)
            prev = results.get(d, (0.0, set()))
            results[d] = (max(prev[0], score), prev[1] | positions.get(d, set()))
    ranked = sorted(results.items(), key=lambda kv: (-kv[1][0], index["docs"][int(kv[0])]["path"]))
    return [(d, s, sorted(p)) for d, (s, p) in ranked]


def snippet(text: str, query_words: set[str], width: int) -> str:
    """A window of the text around the first matching word, with matches in *stars*."""
    flat = " ".join(re.sub(r"^#+\s*", "", text, flags=re.MULTILINE).split())
    lower = flat.lower()
    first = None
    for m in TOKEN.finditer(lower):
        word = m.group(0)
        if word in query_words or any(word.startswith(q) for q in query_words):
            first = m.start()
            break
    if first is None:
        return flat[:width] + ("..." if len(flat) > width else "")
    start = max(0, first - width // 3)
    end = min(len(flat), start + width)
    piece = flat[start:end]

    def mark(m: re.Match) -> str:
        w = m.group(0).lower()
        return f"*{m.group(0)}*" if w in query_words or any(
            w.startswith(q) for q in query_words) else m.group(0)

    piece = TOKEN.sub(mark, piece)
    return ("..." if start else "") + piece + ("..." if end < len(flat) else "")


def query_vocabulary(index: dict, query: str) -> set[str]:
    words: set[str] = set()
    for group in parse_query(query):
        for clause in group:
            if not clause["not"]:
                if clause["kind"] == "prefix":
                    words.add(clause["words"][0])
                else:
                    words.update(clause["words"])
    return words


def run_search(index: dict, query: str, limit: int, width: int) -> list[dict]:
    vocab = query_vocabulary(index, query)
    out = []
    for doc_id, score, _positions in search(index, query)[:limit]:
        doc = index["docs"][int(doc_id)]
        try:
            text = read_text(Path(doc["path"]))
            snip = snippet(text, vocab, width)
        except OSError:
            snip = ""
        out.append({"path": doc["path"], "title": doc["title"],
                    "score": round(score, 3), "snippet": snip})
    return out


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Full-text search over a folder of notes (BM25 ranking, snippets).")
    p.add_argument("paths", nargs="*", help="note files or folders to index")
    p.add_argument("-q", "--query",
                   help='what to look for: words (AND), OR, "a phrase", prefix*, -excluded')
    p.add_argument("--index", help="use this saved index instead of reading the notes")
    p.add_argument("--save-index", metavar="FILE", help="write the index to this JSON file")
    p.add_argument("--force", action="store_true", help="overwrite an existing --save-index file")
    p.add_argument("--ext", action="append", metavar=".EXT",
                   help="file types to index (default: .md .txt .markdown); repeatable")
    p.add_argument("--limit", type=int, default=10, help="most results to show (default 10)")
    p.add_argument("--snippet", type=int, default=110, help="snippet length (default 110)")
    p.add_argument("--format", choices=("text", "json"), default="text")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.limit < 1 or args.snippet < 20:
        print("--limit must be at least 1 and --snippet at least 20.", file=sys.stderr)
        return 1
    if not args.paths and not args.index:
        print("Give some notes to index, or a saved --index.", file=sys.stderr)
        return 1
    if not args.query and not args.save_index:
        print("Give a --query to search for, or --save-index to just build the index.",
              file=sys.stderr)
        return 1
    try:
        if args.index:
            index = load_index(Path(args.index))
            changed = stale_files(index)
            if changed:
                print(f"Note: {len(changed)} indexed file(s) changed or vanished since the "
                      "index was built; results may be out of date.", file=sys.stderr)
        else:
            exts = tuple(e.lower() if e.startswith(".") else "." + e.lower()
                         for e in args.ext) if args.ext else DEFAULT_EXTENSIONS
            files = find_files(args.paths, exts)
            if not files:
                print("No note files found to index.", file=sys.stderr)
                return 1
            index = build_index(files)
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    if args.save_index:
        target = Path(args.save_index)
        if target.exists() and not args.force:
            print(f"{target} already exists; add --force to overwrite it.", file=sys.stderr)
            return 1
        target.write_text(json.dumps(index, separators=(",", ":")), encoding="utf-8")
        print(f"Indexed {len(index['docs'])} note(s), {len(index['postings'])} distinct words "
              f"-> {target}")
    if not args.query:
        return 0
    results = run_search(index, args.query, args.limit, args.snippet)
    if args.format == "json":
        print(json.dumps(results, indent=2, ensure_ascii=False))
    elif not results:
        print(f"No notes match: {args.query}")
    else:
        for i, r in enumerate(results, 1):
            print(f"{i}. {r['title']}  ({r['path']})  score {r['score']}")
            if r["snippet"]:
                print(f"   {r['snippet']}")
    return 0 if results else 1


if __name__ == "__main__":
    sys.exit(main())

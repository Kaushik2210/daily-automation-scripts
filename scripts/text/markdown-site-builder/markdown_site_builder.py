"""Build a small static website from a folder of markdown files."""
import argparse
import html
import posixpath
import re
import shutil
import sys
from pathlib import Path
from urllib.parse import urlsplit

CSS = """:root{color-scheme:light dark;--bg:#fff;--fg:#1f2328;--muted:#656d76;--line:#d0d7de;
--code:#f6f8fa;--link:#0969da}@media(prefers-color-scheme:dark){:root{--bg:#0d1117;--fg:#e6edf3;
--muted:#8d96a0;--line:#30363d;--code:#161b22;--link:#4493f8}}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.65 system-ui,sans-serif}
header{border-bottom:1px solid var(--line)}
nav{max-width:46rem;margin:0 auto;padding:.8rem 1rem;display:flex;gap:1.2rem;flex-wrap:wrap}
nav a{color:var(--fg);text-decoration:none;font-weight:600;padding:.3rem 0}
nav a[aria-current=page]{border-bottom:2px solid var(--link)}nav .site{margin-right:auto}
main{max-width:46rem;margin:0 auto;padding:1rem}a{color:var(--link)}
h1,h2{border-bottom:1px solid var(--line);padding-bottom:.3em}
code{background:var(--code);padding:.15em .35em;border-radius:4px;font-size:.9em}
pre{background:var(--code);padding:1rem;border-radius:6px;overflow:auto}pre code{padding:0}
blockquote{margin:0;padding:0 1rem;border-left:4px solid var(--line);color:var(--muted)}
table{border-collapse:collapse}td,th{border:1px solid var(--line);padding:.4rem .7rem}
img{max-width:100%}.meta{color:var(--muted);font-size:.9rem}
a:focus-visible{outline:3px solid var(--link);outline-offset:2px}
footer{max-width:46rem;margin:2rem auto;padding:0 1rem;color:var(--muted);font-size:.85rem}
"""
ITEM = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")
TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
SAFE_SCHEMES = {"", "http", "https", "mailto"}


def front_matter(text):
    """({key: value}, body) for a leading --- block."""
    lines = text.lstrip("﻿").replace("\r\n", "\n").split("\n")
    if lines and lines[0].strip() == "---":
        for end in range(1, len(lines)):
            if lines[end].strip() == "---":
                meta = {}
                for line in lines[1:end]:
                    key, sep, value = line.partition(":")
                    if sep:
                        meta[key.strip().lower()] = value.strip().strip("\"'")
                return meta, "\n".join(lines[end + 1:])
    return {}, "\n".join(lines)


def inline(text, rewrite):
    codes = []

    def keep(match):
        codes.append(f"<code>{html.escape(match.group(1))}</code>")
        return f"\x00{len(codes) - 1}\x00"

    def link(match):
        target = rewrite(html.unescape(match.group(2)))
        if target is None:
            return match.group(1)  # an unsafe address: keep the words, drop the link
        return f'<a href="{html.escape(target)}">{match.group(1)}</a>'

    text = re.sub(r"`([^`]+)`", keep, text)
    text = html.escape(text, quote=False)
    text = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)\)",
                  lambda m: f'<img src="{html.escape(rewrite(html.unescape(m.group(2))) or "")}" '
                            f'alt="{m.group(1)}">', text)
    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, text)
    text = re.sub(r"\*\*(.+?)\*\*|__(.+?)__",
                  lambda m: f"<strong>{m.group(1) or m.group(2)}</strong>", text)
    text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?!\w)", r"<em>\1</em>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], text)


def convert(markdown, rewrite):
    """Return (html body, first h1 text or None)."""
    lines, out, title, i, paragraph = markdown.split("\n"), [], None, 0, []

    def flush():
        if paragraph:
            out.append(f"<p>{inline(' '.join(paragraph), rewrite)}</p>")
            paragraph.clear()

    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("```"):
            flush()
            language, code = line.strip()[3:].strip(), []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            attr = f' class="language-{html.escape(language)}"' if language else ""
            out.append(f"<pre><code{attr}>{html.escape(chr(10).join(code))}</code></pre>")
        elif re.match(r"^#{1,6}\s", line):
            flush()
            level = len(line) - len(line.lstrip("#"))
            text = line[level:].strip().rstrip("#").strip()
            title = title or (text if level == 1 else None)
            slug = re.sub(r"[^\w\- ]", "", text.lower()).replace(" ", "-")
            out.append(f'<h{level} id="{slug}">{inline(text, rewrite)}</h{level}>')
        elif line.startswith(">"):
            flush()
            quote = []
            while i < len(lines) and lines[i].startswith(">"):
                quote.append(lines[i].lstrip(">").strip())
                i += 1
            out.append(f"<blockquote>{convert(chr(10).join(quote), rewrite)[0]}</blockquote>")
            continue
        elif "|" in line and i + 1 < len(lines) and TABLE_RULE.match(lines[i + 1]):
            flush()
            head = [c.strip() for c in line.strip().strip("|").split("|")]
            i += 2
            rows = []
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            body = "".join("<tr>" + "".join(f"<td>{inline(c, rewrite)}</td>" for c in r) + "</tr>"
                           for r in rows)
            out.append("<table><thead><tr>" + "".join(f"<th>{inline(c, rewrite)}</th>"
                                                      for c in head)
                       + f"</tr></thead><tbody>{body}</tbody></table>")
            continue
        elif ITEM.match(line):
            flush()
            tag = "ol" if line.lstrip()[0].isdigit() else "ul"
            items = []
            while i < len(lines) and ITEM.match(lines[i]):
                items.append(ITEM.match(lines[i]).group(3))
                i += 1
            out.append(f"<{tag}>" + "".join(f"<li>{inline(item, rewrite)}</li>" for item in items)
                       + f"</{tag}>")
            continue
        elif not line.strip():
            flush()
        else:
            paragraph.append(line.strip())
        i += 1
    flush()
    return "\n".join(out), title


def make_rewriter(page_path, known_pages, broken):
    """A function that fixes one page's links: .md -> .html, unsafe schemes dropped."""
    def rewrite(href):
        parts = urlsplit(href)
        if parts.scheme not in SAFE_SCHEMES:
            return None
        if parts.scheme or href.startswith(("#", "//")) or not parts.path.endswith(".md"):
            return href
        target = posixpath.normpath(posixpath.join(posixpath.dirname(page_path), parts.path))
        if target not in known_pages:
            broken.append((page_path, href))
        fragment = f"#{parts.fragment}" if parts.fragment else ""
        return parts.path[:-3] + ".html" + fragment
    return rewrite


def layout(site, title, body, nav, here, depth):
    up = "../" * depth
    links = "".join(f'<a href="{up}{url}"' + (' aria-current="page"' if url == here else "")
                    + f">{html.escape(label)}</a>" for label, url in nav)
    return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{html.escape(title)} - {html.escape(site)}</title>'
            f'<link rel="stylesheet" href="{up}style.css"></head>\n<body><header><nav>'
            f'<a class="site" href="{up}index.html">{html.escape(site)}</a>{links}</nav></header>'
            f"\n<main>\n{body}\n</main><footer>Built from markdown files.</footer></body></html>\n")


def read_pages(src):
    pages, drafts = {}, []
    for path in sorted(src.rglob("*.md")):
        rel = path.relative_to(src).as_posix()
        if any(part.startswith(".") for part in rel.split("/")):
            continue
        meta, body = front_matter(path.read_text(encoding="utf-8"))
        if meta.get("draft", "").lower() in ("true", "yes"):
            drafts.append(rel)
            continue
        pages[rel] = {"meta": meta, "body": body, "out": rel[:-3] + ".html"}
    return pages, drafts


def add_automatic_indexes(pages):
    """A folder of dated posts with no index.md gets a listing page, newest first."""
    posts = {}
    for rel, page in pages.items():
        folder = posixpath.dirname(rel)
        if folder and page["meta"].get("date") and posixpath.basename(rel) != "index.md":
            posts.setdefault(folder, []).append(page)
    for folder, items in posts.items():
        if f"{folder}/index.md" in pages:
            continue
        items.sort(key=lambda p: p["meta"]["date"], reverse=True)
        rows = []
        for p in items:
            target = html.escape(posixpath.basename(p["out"]))
            link = f'<a href="{target}">{html.escape(p["title"])}</a>'
            summary = p["meta"].get("summary")
            rows.append(f'<li>{link} <span class="meta">{html.escape(p["meta"]["date"])}</span>'
                        + (f"<br>{html.escape(summary)}" if summary else "") + "</li>")
        name = folder.split("/")[-1].replace("-", " ").title()
        pages[f"{folder}/index.md"] = {
            "meta": {"title": name}, "out": f"{folder}/index.html", "title": name, "auto": True,
            "html": f"<h1>{html.escape(name)}</h1>\n<ul>{''.join(rows)}</ul>"}


def menu(pages):
    """[(label, url)] for the top menu: top-level pages and one-level folder indexes."""
    entries = []
    for rel, page in pages.items():
        folder = posixpath.dirname(rel)
        shown = folder == "" or (posixpath.basename(rel) == "index.md" and "/" not in folder)
        if rel == "index.md" or not shown or page["meta"].get("nav", "true").lower() == "false":
            continue
        entries.append((int(page["meta"].get("order", 50)),
                        (page["meta"].get("nav-title") or page["title"]), page["out"]))
    return [(label, url) for _, label, url in sorted(entries, key=lambda e: (e[0], e[1].lower()))]


def build(src, out, site, assets=True, dry_run=False):
    """Build the site. Returns a report dict; writes files unless dry_run."""
    pages, drafts = read_pages(src)
    if not pages:
        raise ValueError("no markdown files found")
    broken, rendered = [], {}
    for rel, page in pages.items():
        body, heading = convert(page["body"], make_rewriter(rel, set(pages), broken))
        fallback = Path(rel).stem.replace("-", " ").title()
        page["title"] = page["meta"].get("title") or heading or fallback
        page["html"] = body
    add_automatic_indexes(pages)
    nav = menu(pages)
    for page in pages.values():
        rendered[page["out"]] = layout(site, page["title"], page["html"], nav, page["out"],
                                       page["out"].count("/"))
    if "index.html" not in rendered:
        raise ValueError("the site needs an index.md in the top folder (the home page)")
    copied = []
    if assets:
        for path in sorted(src.rglob("*")):
            rel = path.relative_to(src).as_posix()
            if path.is_file() and path.suffix.lower() != ".md" \
                    and not any(part.startswith(".") for part in rel.split("/")):
                copied.append(rel)
    if not dry_run:
        out.mkdir(parents=True, exist_ok=True)
        (out / "style.css").write_text(CSS, encoding="utf-8")
        for url, text in rendered.items():
            (out / url).parent.mkdir(parents=True, exist_ok=True)
            (out / url).write_text(text, encoding="utf-8")
        for rel in copied:
            (out / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src / rel, out / rel)
    return {"pages": sorted(rendered), "assets": copied, "drafts": drafts, "broken": broken,
            "auto_indexes": sorted(p["out"] for p in pages.values() if p.get("auto"))}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build a static site from markdown files.")
    parser.add_argument("source", type=Path, help="folder of markdown files (needs an index.md)")
    parser.add_argument("--output", type=Path, required=True, help="folder to build the site in")
    parser.add_argument("--title", default="My site", help="site name shown in the menu")
    parser.add_argument("--no-assets", action="store_true",
                        help="don't copy images and other files")
    parser.add_argument("--dry-run", action="store_true", help="list what would be built")
    parser.add_argument("--force", action="store_true",
                        help="build into a folder that already has files in it")
    args = parser.parse_args(argv)
    if not args.source.is_dir():
        print(f"Not a folder: {args.source}", file=sys.stderr)
        return 1
    source, output = args.source.resolve(), args.output.resolve()
    if output == source or source in output.parents or output in source.parents:
        print("The output folder can't be the source folder, or inside or around it.",
              file=sys.stderr)
        return 1
    if output.exists() and any(output.iterdir()) and not args.force and not args.dry_run:
        print(f"{args.output} already has files in it; use --force to build into it.",
              file=sys.stderr)
        return 1
    try:
        report = build(source, output, args.title, not args.no_assets, args.dry_run)
    except (OSError, ValueError, UnicodeDecodeError) as err:
        print(f"Can't build the site: {err}", file=sys.stderr)
        return 1
    verb = "Would build" if args.dry_run else "Built"
    print(f"{verb} {len(report['pages'])} page(s) and copy {len(report['assets'])} other file(s) "
          f"to {args.output}")
    for url in report["pages"]:
        note = "  (index made automatically)" if url in report["auto_indexes"] else ""
        print(f"  {url}{note}")
    for rel in report["drafts"]:
        print(f"  skipped draft: {rel}")
    for page, href in report["broken"]:
        print(f"  BROKEN LINK in {page}: {href}", file=sys.stderr)
    return 1 if report["broken"] else 0


if __name__ == "__main__":
    sys.exit(main())

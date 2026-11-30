#!/usr/bin/env python3
"""Put the weather, your git activity, your tasks and your feeds into one morning digest.

Each part is optional and comes from the sources you name: a weather forecast (a saved Open-Meteo
file, or a live lookup with --lat and --lon), the commits in one or more repositories, a markdown
checklist of tasks, and RSS or Atom feeds (files or URLs). A part that can't be read is noted in
the digest and the rest still appears.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess  # web-ok: git only runs for --repo; saved logs work offline
import sys
import urllib.error  # web-ok: the network is only used for --lat/--lon and feed URLs
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from html import unescape
from pathlib import Path
from xml.etree import ElementTree as ET

ATOM = "{http://www.w3.org/2005/Atom}"
MAX_BYTES = 2 * 1024 * 1024
WEATHER_CODES = {0: "clear sky", 1: "mostly clear", 2: "partly cloudy", 3: "overcast",
                 45: "fog", 48: "fog", 51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
                 61: "light rain", 63: "rain", 65: "heavy rain", 71: "light snow", 73: "snow",
                 75: "heavy snow", 80: "rain showers", 81: "rain showers", 82: "heavy showers",
                 95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with hail"}


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "daily-automation-scripts/1.0"})
    with urllib.request.urlopen(request, timeout=15) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("the response is too large")
    return data


# ----- weather -------------------------------------------------------------------------------

def weather_url(lat: float, lon: float) -> str:
    query = urllib.parse.urlencode({
        "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 3,
        "daily": "weathercode,temperature_2m_max,temperature_2m_min,precipitation_sum"})
    return f"https://api.open-meteo.com/v1/forecast?{query}"


def weather_section(data: dict, today: date, days: int = 3) -> list[str]:
    daily = data.get("daily") or {}
    times = daily.get("time") or []
    if not times:
        raise ValueError("the forecast has no daily data")
    lines = []
    for i, day in enumerate(times[:days]):
        code = (daily.get("weathercode") or [None] * len(times))[i]
        high = daily["temperature_2m_max"][i]
        low = daily["temperature_2m_min"][i]
        rain = (daily.get("precipitation_sum") or [0] * len(times))[i] or 0
        when = "Today" if day == today.isoformat() else datetime.strptime(
            day, "%Y-%m-%d").strftime("%a %d %b")
        text = WEATHER_CODES.get(code, "weather unknown")
        lines.append(f"- **{when}:** {text}, {low:.0f}° to {high:.0f}°C"
                     + (f", {rain:.1f} mm of rain" if rain >= 0.1 else ""))
    return lines


# ----- git -----------------------------------------------------------------------------------

def parse_git_log(text: str) -> list[dict]:
    commits = []
    for line in text.splitlines():
        parts = line.split("|", 3)
        if len(parts) == 4:
            commits.append({"hash": parts[0], "author": parts[1], "date": parts[2],
                            "subject": parts[3]})
    return commits


def git_log(repo: Path, since: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), "log", f"--since={since}", "--no-merges",
         "--pretty=format:%h|%an|%ad|%s", "--date=short"],
        capture_output=True, text=True, timeout=30, check=False)
    if result.returncode != 0:
        raise ValueError((result.stderr.strip().splitlines() or ["git failed"])[-1])
    return result.stdout


def git_section(name: str, commits: list[dict]) -> list[str]:
    if not commits:
        return [f"- **{name}:** no new commits"]
    lines = [f"- **{name}:** {len(commits)} commit(s)"]
    lines += [f"  - `{c['hash']}` {c['subject']} ({c['author']}, {c['date']})"
              for c in commits[:5]]
    if len(commits) > 5:
        lines.append(f"  - ...and {len(commits) - 5} more")
    return lines


# ----- tasks ---------------------------------------------------------------------------------

TASK = re.compile(r"^\s*[-*]\s+\[( |x|X)\]\s+(.*\S)\s*$")
DUE = re.compile(r"(?:\bdue\s+|@)(\d{4}-\d{2}-\d{2})\b", re.IGNORECASE)


def parse_tasks(text: str) -> list[dict]:
    tasks = []
    for line in text.splitlines():
        m = TASK.match(line)
        if not m:
            continue
        body = m.group(2)
        due = DUE.search(body)
        due_date = None
        if due:
            try:
                due_date = date.fromisoformat(due.group(1))
            except ValueError:
                due_date = None
        tasks.append({"done": m.group(1) != " ", "text": DUE.sub("", body).strip(" ,;"),
                      "due": due_date})
    return tasks


def tasks_section(tasks: list[dict], today: date) -> list[str]:
    open_tasks = [t for t in tasks if not t["done"]]
    overdue = [t for t in open_tasks if t["due"] and t["due"] < today]
    due_today = [t for t in open_tasks if t["due"] == today]
    soon = [t for t in open_tasks if t["due"] and today < t["due"] <= today + timedelta(days=3)]
    lines = [f"- {len(open_tasks)} open, {len(tasks) - len(open_tasks)} done"]
    for title, group in (("Overdue", overdue), ("Due today", due_today), ("Due soon", soon)):
        for t in sorted(group, key=lambda x: x["due"]):
            lines.append(f"  - **{title}:** {t['text']} ({t['due'].isoformat()})")
    undated = [t for t in open_tasks if not t["due"]][:3]
    for t in undated:
        lines.append(f"  - {t['text']}")
    return lines


# ----- feeds ---------------------------------------------------------------------------------

def parse_date(text: str | None):
    if not text:
        return None
    try:
        return parsedate_to_datetime(text.strip())
    except (TypeError, ValueError, IndexError):
        try:
            return datetime.fromisoformat(text.strip())
        except ValueError:
            return None


def parse_feed(xml_text: str) -> tuple[str, list[dict]]:
    if "<!DOCTYPE" in xml_text or "<!ENTITY" in xml_text:
        raise ValueError("feeds with a DOCTYPE or entities are refused for safety")
    root = ET.fromstring(xml_text)
    items = []
    if root.tag == f"{ATOM}feed":
        title = (root.findtext(f"{ATOM}title") or "Untitled feed").strip()
        for entry in root.findall(f"{ATOM}entry"):
            link = entry.find(f"{ATOM}link")
            items.append({"title": (entry.findtext(f"{ATOM}title") or "").strip(),
                          "link": link.get("href", "") if link is not None else "",
                          "date": parse_date(entry.findtext(f"{ATOM}published")
                                             or entry.findtext(f"{ATOM}updated"))})
    else:
        channel = root.find("channel")
        if channel is None:
            raise ValueError("this doesn't look like an RSS or Atom feed")
        title = (channel.findtext("title") or "Untitled feed").strip()
        for item in channel.findall("item"):
            items.append({"title": (item.findtext("title") or "").strip(),
                          "link": (item.findtext("link") or "").strip(),
                          "date": parse_date(item.findtext("pubDate"))})
    for item in items:
        item["title"] = " ".join(unescape(item["title"]).split()) or "(untitled)"
    items.sort(key=lambda i: i["date"].timestamp() if i["date"] else 0, reverse=True)
    return title, items


def feed_section(title: str, items: list[dict], count: int) -> list[str]:
    lines = [f"- **{title}**"]
    for item in items[:count]:
        link = f"[{item['title']}]({item['link']})" if item["link"] else item["title"]
        lines.append(f"  - {link}")
    if not items:
        lines.append("  - (no items)")
    return lines


def read_source(source: str) -> str:
    if re.match(r"https?://", source, re.IGNORECASE):
        return fetch(source).decode("utf-8", errors="replace")
    return Path(source).read_text(encoding="utf-8", errors="replace")


# ----- the digest ----------------------------------------------------------------------------

def attempt(label: str, build) -> list[str]:
    try:
        return build()
    except (OSError, ValueError, KeyError, IndexError, ET.ParseError, urllib.error.URLError,
            subprocess.SubprocessError) as exc:
        return [f"- _{label} unavailable: {exc}_"]


def build_digest(args: argparse.Namespace, today: date) -> str:
    out = [f"# Daily digest - {today.strftime('%A %d %B %Y')}", ""]
    if args.weather_file or args.lat is not None:
        def weather():
            if args.weather_file:
                data = json.loads(Path(args.weather_file).read_text(encoding="utf-8"))
            else:
                data = json.loads(fetch(weather_url(args.lat, args.lon)))
            return weather_section(data, today)
        out += ["## Weather", *attempt("The forecast", weather), ""]
    if args.repo or args.git_log_file:
        out.append("## Git activity")
        for repo in args.repo:
            out += attempt(f"{repo}",
                           lambda r=repo: git_section(Path(r).resolve().name or r, parse_git_log(
                               git_log(Path(r), args.since))))
        for path in args.git_log_file:
            out += attempt(path, lambda p=path: git_section(
                Path(p).stem, parse_git_log(Path(p).read_text(encoding="utf-8"))))
        out.append("")
    if args.tasks:
        out += ["## Tasks", *attempt("The task list", lambda: tasks_section(
            parse_tasks(Path(args.tasks).read_text(encoding="utf-8")), today)), ""]
    if args.feed:
        out.append("## Reading")
        for source in args.feed:
            out += attempt(source, lambda s=source: feed_section(
                *parse_feed(read_source(s)), args.feed_items))
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="One digest from weather, git, tasks and feeds.")
    p.add_argument("--weather-file", help="a saved Open-Meteo forecast (JSON)")
    p.add_argument("--lat", type=float, help="latitude for a live forecast (needs --lon)")
    p.add_argument("--lon", type=float, help="longitude for a live forecast")
    p.add_argument("--repo", action="append", default=[], metavar="DIR",
                   help="a git repository to summarise (repeatable)")
    p.add_argument("--git-log-file", action="append", default=[], metavar="FILE",
                   help="a saved log: git log --pretty=format:'%%h|%%an|%%ad|%%s' --date=short")
    p.add_argument("--since", default="24 hours ago", help="how far back for --repo")
    p.add_argument("--tasks", help="a markdown checklist: - [ ] text due 2026-12-01")
    p.add_argument("--feed", action="append", default=[], metavar="FILE_OR_URL",
                   help="an RSS or Atom feed (repeatable)")
    p.add_argument("--feed-items", type=int, default=3, help="items per feed (default 3)")
    p.add_argument("--date", metavar="YYYY-MM-DD", help="treat this as today")
    p.add_argument("--output", "-o", help="write the digest here instead of printing it")
    p.add_argument("--force", action="store_true", help="overwrite the output file if it exists")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if (args.lat is None) != (args.lon is None):
        print("Give both --lat and --lon for a live forecast.", file=sys.stderr)
        return 2
    if not (args.weather_file or args.lat is not None or args.repo or args.git_log_file
            or args.tasks or args.feed):
        print("Choose at least one source: --weather-file, --lat/--lon, --repo, --git-log-file, "
              "--tasks or --feed.", file=sys.stderr)
        return 2
    if args.feed_items < 1:
        print("--feed-items must be at least 1.", file=sys.stderr)
        return 2
    try:
        today = date.fromisoformat(args.date) if args.date else date.today()
    except ValueError:
        print("--date must look like 2026-11-30.", file=sys.stderr)
        return 2
    digest = build_digest(args, today)
    if args.output:
        target = Path(args.output)
        if target.exists() and not args.force:
            print(f"{target} already exists; add --force to overwrite it.", file=sys.stderr)
            return 1
        target.write_text(digest, encoding="utf-8", newline="")
        print(f"Wrote the digest to {target}")
    else:
        sys.stdout.write(digest)
    return 0


if __name__ == "__main__":
    sys.exit(main())

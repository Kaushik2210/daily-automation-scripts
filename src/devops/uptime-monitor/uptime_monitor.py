"""Watch URLs over time, log every check to CSV, and report uptime % and outages."""
import argparse
import csv
import re
import statistics
import sys
import time
import urllib.error  # web-ok: the network is only used when watching; --report reads a CSV
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

FIELDS = ["time", "url", "status", "ms", "ok", "error"]  # same columns as health-check-poller
USER_AGENT = "daily-automation-scripts/1.0 (uptime monitor)"


def probe(url, timeout, expect="2xx", now=datetime.now, clock=time.perf_counter):
    """Fetch the URL once and return a log row."""
    started = clock()
    status, error = 0, ""
    try:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = response.status
            response.read(1024)
    except urllib.error.HTTPError as err:
        status, error = err.code, f"HTTP {err.code}"
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        error = str(getattr(err, "reason", err))[:80] or "connection failed"
    ms = round((clock() - started) * 1000)
    return {"time": now().isoformat(timespec="seconds"), "url": url, "status": status, "ms": ms,
            "ok": "yes" if matches(status, expect) else "no", "error": error}


def matches(status, expect):
    if re.fullmatch(r"[1-5]xx", expect):
        return status // 100 == int(expect[0])
    return str(status) == expect


def parse_since(text, reference):
    """'24h', '7d', '30m' (before the newest log entry) or an ISO date/time -> datetime."""
    match = re.fullmatch(r"(\d+)\s*([mhd])", text.strip().lower())
    if match:
        unit = {"m": "minutes", "h": "hours", "d": "days"}[match.group(2)]
        return reference - timedelta(**{unit: int(match.group(1))})
    return datetime.fromisoformat(text)


def read_log(path):
    with path.open(newline="", encoding="utf-8-sig") as handle:
        rows = []
        for row in csv.DictReader(handle):
            try:
                row["_t"] = datetime.fromisoformat(row["time"])
                row["_ms"] = int(float(row.get("ms") or 0))
            except (KeyError, ValueError):
                continue
            if row.get("url"):
                rows.append(row)
    return rows


def append_log(path, rows):
    fresh = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        if fresh:
            writer.writeheader()
        writer.writerows(rows)


def outages(rows):
    """Runs of failed checks -> [{start, end (None if still down), duration seconds, checks}]."""
    found, current = [], None
    for row in rows:
        if row["ok"] == "no":
            if current is None:
                current = {"start": row["_t"], "end": None, "checks": 0, "last": row["_t"]}
            current["checks"] += 1
            current["last"] = row["_t"]
        elif current is not None:
            current["end"] = row["_t"]
            found.append(current)
            current = None
    if current is not None:
        found.append(current)
    for outage in found:
        finish = outage["end"] or outage["last"]
        outage["duration"] = (finish - outage["start"]).total_seconds()
    return found


def analyse(rows):
    """{url: stats} with uptime %, latency and outages for each URL."""
    stats = {}
    for url in dict.fromkeys(r["url"] for r in rows):
        mine = sorted((r for r in rows if r["url"] == url), key=lambda r: r["_t"])
        good = [r["_ms"] for r in mine if r["ok"] == "yes"]
        down = outages(mine)
        stats[url] = {
            "checks": len(mine), "failed": sum(r["ok"] == "no" for r in mine),
            "uptime": round(100 * len(good) / len(mine), 3),
            "avg_ms": round(statistics.fmean(good)) if good else None,
            "p95_ms": round(sorted(good)[max(0, int(len(good) * 0.95) - 1)]) if good else None,
            "outages": down, "down_seconds": sum(o["duration"] for o in down),
            "first": mine[0]["_t"], "last": mine[-1]["_t"]}
    return stats


def span(seconds):
    seconds = int(seconds)
    if seconds >= 3600:
        return f"{seconds // 3600}h {seconds % 3600 // 60}m"
    return f"{seconds // 60}m {seconds % 60}s" if seconds >= 60 else f"{seconds}s"


def render(stats):
    lines = []
    for url, s in stats.items():
        lines.append(f"{url}\n  {s['uptime']:.2f}% up   {s['checks']} checks, {s['failed']} failed"
                     f"   avg {s['avg_ms']} ms, p95 {s['p95_ms']} ms"
                     f"   {s['first']:%Y-%m-%d %H:%M} to {s['last']:%Y-%m-%d %H:%M}")
        for o in s["outages"]:
            end = f"{o['end']:%H:%M}" if o["end"] else "still down"
            lines.append(f"  outage {o['start']:%Y-%m-%d %H:%M} to {end}  "
                         f"({span(o['duration'])}, {o['checks']} failed check(s))")
        if not s["outages"]:
            lines.append("  no outages")
    return "\n".join(lines)


def main(argv=None, sleep=time.sleep, prober=probe):
    parser = argparse.ArgumentParser(description="Monitor URLs and report uptime.")
    parser.add_argument("urls", nargs="*", help="URLs to watch")
    parser.add_argument("--report", type=Path, help="report on this CSV log instead of watching")
    parser.add_argument("--since", help="report window: 24h, 7d, 30m or a date (before the newest "
                                        "entry in the log)")
    parser.add_argument("--every", type=float, default=60, help="seconds between rounds (60)")
    parser.add_argument("--rounds", type=int, default=10, help="how many rounds to watch (10)")
    parser.add_argument("--timeout", type=float, default=10, help="seconds per request (10)")
    parser.add_argument("--expect", default="2xx",
                        help="status that counts as up: 200, 2xx... (2xx)")
    parser.add_argument("--log", type=Path, help="append every check to this CSV file")
    parser.add_argument("--min-uptime", type=float, help="exit 1 if any URL is below this %%")
    args = parser.parse_args(argv)
    if bool(args.report) == bool(args.urls):
        parser.error("give URLs to watch, or --report LOG.csv (not both)")
    if args.every < 0 or args.rounds < 1 or args.timeout <= 0:
        parser.error("--every can't be negative, --rounds must be at least 1, --timeout above 0")
    for url in args.urls:
        if urlparse(url).scheme not in ("http", "https"):
            parser.error(f"'{url}' must start with http:// or https://")

    try:
        if args.report:
            rows = read_log(args.report)
            if args.since and rows:
                since = parse_since(args.since, max(r["_t"] for r in rows))
                rows = [r for r in rows if r["_t"] >= since]
        else:
            rows, previous = [], {}
            for number in range(args.rounds):
                if number:
                    sleep(args.every)
                batch = [prober(url, args.timeout, args.expect) for url in args.urls]
                for row in batch:
                    up = row["ok"] == "yes"
                    note = ("" if previous.get(row["url"], up) == up
                            else "  <- RECOVERED" if up else "  <- DOWN")
                    previous[row["url"]] = up
                    print(f"{row['time']}  {'up  ' if up else 'DOWN'}  {row['status']:>3}  "
                          f"{row['ms']:>5} ms  {row['url']}{note}")
                if args.log:
                    append_log(args.log, batch)
                rows += [{**r, "_t": datetime.fromisoformat(r["time"]), "_ms": r["ms"]}
                         for r in batch]
            print()
    except (OSError, ValueError, KeyboardInterrupt) as err:
        print(f"Stopped: {err or 'interrupted'}", file=sys.stderr)
        return 1
    if not rows:
        print("No checks to report on.", file=sys.stderr)
        return 1
    stats = analyse(rows)
    print(render(stats))
    target = args.min_uptime
    low = [u for u, s in stats.items() if target is not None and s["uptime"] < target]
    for url in low:
        print(f"{url} is below the {args.min_uptime:g}% target.", file=sys.stderr)
    return 1 if low else 0


if __name__ == "__main__":
    sys.exit(main())

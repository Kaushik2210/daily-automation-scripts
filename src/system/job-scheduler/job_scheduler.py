#!/usr/bin/env python3
"""Run commands on a schedule described in a small JSON config file.

Jobs run either every so often ("every": "15m") or at a fixed time on chosen days ("at": "09:00").
Use --simulate to see when jobs would run, --run-due to run whatever is due right now (meant to be
called from cron or Task Scheduler once a minute), or --loop to keep it running yourself. Nothing
is executed unless you add --apply.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess  # web-ok: commands only run with --apply; --simulate and --validate work offline
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
STAMP = "%Y-%m-%d %H:%M"


def parse_interval(text: str) -> int:
    m = re.fullmatch(r"\s*(\d+)\s*([smhd])\s*", str(text).lower())
    if not m or int(m[1]) == 0:
        raise ValueError(f"'{text}' isn't an interval like 30s, 15m, 2h or 1d")
    return int(m[1]) * UNITS[m[2]]


def parse_clock(text: str) -> tuple[int, int]:
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", str(text))
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        raise ValueError(f"'{text}' isn't a time like 09:00 or 17:30")
    return int(m[1]), int(m[2])


def load_jobs(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Can't read {path}: {exc}") from exc
    raw = data.get("jobs") if isinstance(data, dict) else None
    if not isinstance(raw, list) or not raw:
        raise ValueError('The config needs a non-empty "jobs" list.')
    jobs, seen = [], set()
    for i, item in enumerate(raw, 1):
        where = f"job {i}"
        if not isinstance(item, dict):
            raise ValueError(f"{where} must be an object")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"{where} needs a name")
        where = f"job '{name}'"
        if name in seen:
            raise ValueError(f"{where} appears twice")
        seen.add(name)
        if not isinstance(item.get("command"), str) or not item["command"].strip():
            raise ValueError(f"{where} needs a command")
        if ("every" in item) == ("at" in item):
            raise ValueError(f"{where} needs exactly one of 'every' or 'at'")
        job = {"name": name, "command": item["command"], "timeout": item.get("timeout", 300),
               "days": DAYS}
        if "every" in item:
            job["every"] = parse_interval(item["every"])
        else:
            job["at"] = parse_clock(item["at"])
            days = [str(d).lower()[:3] for d in item.get("days", DAYS)]
            bad = [d for d in days if d not in DAYS]
            if bad:
                raise ValueError(f"{where} has unknown days: {', '.join(bad)}")
            job["days"] = days
        if not isinstance(job["timeout"], (int, float)) or job["timeout"] <= 0:
            raise ValueError(f"{where} has a bad timeout")
        jobs.append(job)
    return jobs


def parse_when(text: str) -> datetime:
    for fmt in (STAMP, "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text.strip(), fmt)
        except ValueError:
            continue
    raise ValueError(f"'{text}' isn't a date like '2026-11-30 08:00'")


def occurrences(job: dict, start: datetime, end: datetime) -> list[datetime]:
    """When the job would run in [start, end]."""
    out: list[datetime] = []
    if "every" in job:
        step = timedelta(seconds=job["every"])
        t = start
        while t <= end and len(out) < 10000:
            out.append(t)
            t += step
        return out
    hour, minute = job["at"]
    day = start.replace(hour=0, minute=0, second=0, microsecond=0)
    while day <= end:
        slot = day.replace(hour=hour, minute=minute)
        if DAYS[slot.weekday()] in job["days"] and start <= slot <= end:
            out.append(slot)
        day += timedelta(days=1)
    return out


def latest_slot(job: dict, now: datetime) -> datetime | None:
    """The most recent scheduled time at or before now for an 'at' job (looking back a week)."""
    hour, minute = job["at"]
    for back in range(8):
        slot = (now - timedelta(days=back)).replace(hour=hour, minute=minute, second=0,
                                                    microsecond=0)
        if slot <= now and DAYS[slot.weekday()] in job["days"]:
            return slot
    return None


def is_due(job: dict, last_run: datetime | None, now: datetime) -> tuple[bool, str]:
    if "every" in job:
        if last_run is None:
            return True, "never run"
        due_at = last_run + timedelta(seconds=job["every"])
        return now >= due_at, f"next at {due_at.strftime(STAMP)}"
    slot = latest_slot(job, now)
    if slot is None:
        return False, "no slot this week"
    if last_run is None or last_run < slot:
        return True, f"slot {slot.strftime(STAMP)} missed"
    return False, f"done for slot {slot.strftime(STAMP)}"


def load_state(path: Path | None) -> dict:
    if path is None or not path.exists():
        return {"jobs": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data.get("jobs"), dict):
            return data
    except (OSError, ValueError, AttributeError):
        pass
    raise ValueError(f"{path} isn't a state file made by this tool; pick another name")


def split_command(command: str) -> list[str]:
    """Split like a shell would, but keep Windows backslashes inside paths intact."""
    if sys.platform != "win32":
        return shlex.split(command)
    return [t[1:-1] if len(t) > 1 and t[0] == t[-1] and t[0] in "\"'" else t
            for t in shlex.split(command, posix=False)]


def run_job(job: dict) -> tuple[int, str]:
    try:
        result = subprocess.run(split_command(job["command"]), capture_output=True, text=True,
                                timeout=job["timeout"], check=False)
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {job['timeout']} seconds"
    except (OSError, ValueError) as exc:
        return 127, f"couldn't start: {exc}"
    tail = (result.stdout or result.stderr).strip().splitlines()
    return result.returncode, tail[-1][:100] if tail else ""


def run_due(jobs: list[dict], state: dict, now: datetime, apply: bool) -> list[dict]:
    results = []
    for job in jobs:
        entry = state["jobs"].get(job["name"], {})
        last = datetime.strptime(entry["last_run"], "%Y-%m-%d %H:%M:%S") if entry.get(
            "last_run") else None
        due, why = is_due(job, last, now)
        row = {"job": job["name"], "due": due, "why": why, "exit": None, "note": ""}
        if due and apply:
            row["exit"], row["note"] = run_job(job)
            state["jobs"][job["name"]] = {"last_run": now.strftime("%Y-%m-%d %H:%M:%S"),
                                          "last_exit": row["exit"]}
        results.append(row)
    return results


def print_due(rows: list[dict], apply: bool, now: datetime) -> None:
    print(f"Checked at {now.strftime(STAMP)}:")
    for r in rows:
        if r["due"] and apply:
            status = "ok" if r["exit"] == 0 else f"FAILED (exit {r['exit']})"
            print(f"  ran   {r['job']}: {status} {r['note']}".rstrip())
        elif r["due"]:
            print(f"  due   {r['job']} ({r['why']}) - would run with --apply")
        else:
            print(f"  wait  {r['job']} ({r['why']})")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Run commands on a schedule from a JSON config.")
    p.add_argument("config", help="the JSON file listing the jobs")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--validate", action="store_true", help="only check the config")
    mode.add_argument("--simulate", action="store_true",
                      help="list when jobs would run between --from and --until")
    mode.add_argument("--run-due", action="store_true", help="check which jobs are due now")
    mode.add_argument("--loop", type=int, metavar="SECONDS",
                      help="check for due jobs every SECONDS until stopped (needs --apply)")
    p.add_argument("--from", dest="start", metavar="'YYYY-MM-DD HH:MM'",
                   help="start of the simulated window (default: now)")
    p.add_argument("--until", metavar="'YYYY-MM-DD HH:MM'",
                   help="end of the window (default: 24 hours after --from)")
    p.add_argument("--now", metavar="'YYYY-MM-DD HH:MM'",
                   help="pretend it is this time (for testing --run-due)")
    p.add_argument("--state", help="JSON file remembering when each job last ran")
    p.add_argument("--apply", action="store_true", help="really run due jobs")
    return p.parse_args(argv)


def save_state(path: Path | None, state: dict) -> None:
    if path is not None:
        path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        jobs = load_jobs(Path(args.config))
        now = parse_when(args.now) if args.now else datetime.now().replace(microsecond=0)
        state_path = Path(args.state) if args.state else None
        if args.apply and (args.run_due or args.loop) and state_path is None:
            print("--apply needs --state FILE so jobs aren't run again on the next check.",
                  file=sys.stderr)
            return 2
        if args.loop is not None and (args.loop < 1 or not args.apply):
            print("--loop needs a positive number of seconds and --apply.", file=sys.stderr)
            return 2
        if args.simulate:
            start = parse_when(args.start) if args.start else now
            end = parse_when(args.until) if args.until else start + timedelta(hours=24)
            if end < start:
                print("--until is before --from.", file=sys.stderr)
                return 2
            runs = sorted((t, j["name"]) for j in jobs for t in occurrences(j, start, end))
            print(f"Schedule from {start.strftime(STAMP)} to {end.strftime(STAMP)}:")
            for t, name in runs:
                print(f"  {t.strftime(STAMP)} {DAYS[t.weekday()]}  {name}")
            print(f"{len(runs)} run(s) from {len(jobs)} job(s).")
            return 0
        if args.run_due or args.loop is not None:
            state = load_state(state_path)
            while True:
                rows = run_due(jobs, state, now, args.apply)
                print_due(rows, args.apply, now)
                if args.apply:
                    save_state(state_path, state)
                if args.loop is None:
                    return 1 if any(r["exit"] not in (None, 0) for r in rows) else 0
                time.sleep(args.loop)
                now = datetime.now().replace(microsecond=0)
        print(f"{args.config}: {len(jobs)} job(s) look fine.")
        for job in jobs:
            rule = f"every {job['every']}s" if "every" in job else (
                f"at {job['at'][0]:02d}:{job['at'][1]:02d} on {','.join(job['days'])}")
            print(f"  {job['name']}: {rule}")
        return 0
    except KeyboardInterrupt:
        print("Stopped.")
        return 0
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

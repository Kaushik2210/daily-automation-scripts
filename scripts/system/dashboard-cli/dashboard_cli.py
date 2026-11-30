#!/usr/bin/env python3
"""A terminal dashboard: disk space, your task list and the state of your git repositories.

Run it once for a snapshot, or with --watch to refresh every few seconds. Disks that are nearly full
and overdue tasks are flagged, and the exit code says whether anything needs attention, so it also
works as a quick health check in a script.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess  # web-ok: git only runs for --repo; --git-status-file works offline
import sys
import time
from datetime import date
from pathlib import Path

ANSI = re.compile(r"\x1b\[[0-9;]*m")
SIZE = re.compile(r"^\s*([\d.]+)\s*([kmgtp]?)i?b?\s*$", re.IGNORECASE)
UNITS = {"": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3, "t": 1024 ** 4, "p": 1024 ** 5}
RESET, RED, YELLOW, GREEN, DIM = "\033[0m", "\033[31m", "\033[33m", "\033[32m", "\033[2m"
TASK = re.compile(r"^\s*[-*]\s+\[( |x|X)\]\s+(.*\S)\s*$")
DUE = re.compile(r"(?:\bdue\s+|@)(\d{4}-\d{2}-\d{2})\b", re.IGNORECASE)


def parse_size(text: str) -> int:
    m = SIZE.match(text)
    if not m:
        raise ValueError(f"'{text}' isn't a size like 500G or 1.5T")
    return int(float(m.group(1)) * UNITS[m.group(2).lower()])


def human(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"  # pragma: no cover


def parse_disk_spec(spec: str) -> tuple[str, int, int]:
    name, sep, rest = spec.partition("=")
    used, sep2, total = rest.partition("/")
    if not sep or not sep2 or not name.strip():
        raise ValueError(f"'{spec}' should look like Data=420G/500G")
    u, t = parse_size(used), parse_size(total)
    if t <= 0 or u > t:
        raise ValueError(f"'{spec}': the total must be above zero and at least the used part")
    return name.strip(), u, t


def disks(args) -> list[tuple[str, int, int]]:
    out = [parse_disk_spec(s) for s in args.disk_usage]
    for path in args.disk:
        usage = shutil.disk_usage(path)
        out.append((path, usage.used, usage.total))
    return out


def bar(percent: float, width: int) -> str:
    filled = round(width * min(max(percent, 0), 100) / 100)
    return "[" + "#" * filled + "." * (width - filled) + "]"


def paint(text: str, colour: str, enabled: bool) -> str:
    return f"{colour}{text}{RESET}" if enabled else text


def parse_git_status(text: str) -> dict:
    """Summarise `git status --porcelain -b`."""
    info = {"branch": "?", "ahead": 0, "behind": 0, "changed": 0, "untracked": 0, "conflicts": 0}
    for line in text.splitlines():
        if line.startswith("## "):
            head = line[3:]
            if head.startswith("No commits yet on "):
                info["branch"] = head[len("No commits yet on "):]
                continue
            branch = re.split(r"\.\.\.|\s", head, maxsplit=1)[0]
            info["branch"] = branch
            for key in ("ahead", "behind"):
                m = re.search(rf"{key} (\d+)", head)
                info[key] = int(m.group(1)) if m else 0
        elif line.startswith("??"):
            info["untracked"] += 1
        elif len(line) > 2 and line.strip():
            x, y = line[0], line[1]
            if "U" in (x, y) or (x, y) in (("A", "A"), ("D", "D")):
                info["conflicts"] += 1
            else:
                info["changed"] += 1
    return info


def repo_status(path: str) -> str:
    result = subprocess.run(["git", "-C", path, "status", "--porcelain", "-b"],
                            capture_output=True, text=True, timeout=30, check=False)
    if result.returncode != 0:
        raise ValueError((result.stderr.strip().splitlines() or ["git failed"])[-1])
    return result.stdout


def describe_repo(info: dict) -> tuple[str, bool]:
    bits = []
    if info["conflicts"]:
        bits.append(f"{info['conflicts']} conflict(s)")
    if info["changed"]:
        bits.append(f"{info['changed']} changed")
    if info["untracked"]:
        bits.append(f"{info['untracked']} untracked")
    if info["ahead"]:
        bits.append(f"{info['ahead']} to push")
    if info["behind"]:
        bits.append(f"{info['behind']} to pull")
    return (", ".join(bits) if bits else "clean"), bool(info["conflicts"])


def parse_tasks(text: str, today: date) -> dict:
    open_n = done_n = overdue = due_today = 0
    for line in text.splitlines():
        m = TASK.match(line)
        if not m:
            continue
        if m.group(1) != " ":
            done_n += 1
            continue
        open_n += 1
        due = DUE.search(m.group(2))
        if due:
            try:
                when = date.fromisoformat(due.group(1))
            except ValueError:
                continue
            overdue += when < today
            due_today += when == today
    return {"open": open_n, "done": done_n, "overdue": overdue, "today": due_today}


def box(title: str, lines: list[str], width: int) -> list[str]:
    inner = width - 4
    top = f"+- {title} " + "-" * max(width - len(title) - 5, 0) + "+"
    body = []
    for line in lines or ["(nothing to show)"]:
        visible = re.sub(r"\033\[[0-9;]*m", "", line)
        pad = max(inner - len(visible), 0)
        body.append(f"| {line}{' ' * pad} |")
    return [top, *body, "+" + "-" * (width - 2) + "+"]


def render(args, today: date, use_colour: bool) -> tuple[str, bool]:
    width = max(args.width, 40)
    alert = False
    sections: list[tuple[str, list[str]]] = []
    disk_lines = []
    inner = width - 4
    for name, used, total in disks(args):
        percent = used * 100 / total
        colour = RED if percent >= args.crit else YELLOW if percent >= args.warn else GREEN
        alert |= percent >= args.crit
        flag = "  FULL" if percent >= args.crit else "  low" if percent >= args.warn else ""
        prefix = f"{name[:14]:<14} "
        suffix = f" {percent:3.0f}%  {human(used)} / {human(total)}{flag}"
        bar_width = max(inner - len(prefix) - len(suffix) - 2, 5)
        disk_lines.append(prefix + paint(bar(percent, bar_width), colour, use_colour) + suffix)
    if disk_lines:
        sections.append(("Disk", disk_lines))
    if args.tasks:
        t = parse_tasks(Path(args.tasks).read_text(encoding="utf-8"), today)
        alert |= t["overdue"] > 0
        lines = [f"{t['open']} open, {t['done']} done"]
        if t["overdue"]:
            lines.append(paint(f"{t['overdue']} overdue", RED, use_colour))
        if t["today"]:
            lines.append(paint(f"{t['today']} due today", YELLOW, use_colour))
        sections.append(("Tasks", lines))
    repo_lines = []
    for path in args.repo:
        try:
            info = parse_git_status(repo_status(path))
            text, bad = describe_repo(info)
            alert |= bad
            colour = RED if bad else GREEN if text == "clean" else YELLOW
            repo_lines.append(f"{(Path(path).resolve().name or path)[:20]:<20} "
                              f"{info['branch'][:18]:<18} {paint(text, colour, use_colour)}")
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            repo_lines.append(f"{path}: {paint('unavailable - ' + str(exc), DIM, use_colour)}")
    for path in args.git_status_file:
        info = parse_git_status(Path(path).read_text(encoding="utf-8"))
        text, bad = describe_repo(info)
        alert |= bad
        colour = RED if bad else GREEN if text == "clean" else YELLOW
        repo_lines.append(f"{Path(path).stem[:20]:<20} {info['branch'][:18]:<18} "
                          f"{paint(text, colour, use_colour)}")
    if repo_lines:
        sections.append(("Repositories", repo_lines))
    header = f"Dashboard - {today.strftime('%A %d %B %Y')}"
    out = [header, "=" * len(header)]
    longest = max((len(ANSI.sub("", ln)) for _t, ls in sections for ln in ls),
                  default=0)
    for title, lines in sections:
        out += box(title, lines, max(width, longest + 4))
    out.append("Needs attention" if alert else "All good")
    return "\n".join(out), alert


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="A terminal dashboard of disk, tasks and repositories.")
    p.add_argument("--disk", action="append", default=[], metavar="PATH",
                   help="show the disk holding PATH (repeatable)")
    p.add_argument("--disk-usage", action="append", default=[], metavar="NAME=USED/TOTAL",
                   help="show a disk you describe yourself, e.g. Data=420G/500G (repeatable)")
    p.add_argument("--tasks", metavar="FILE",
                   help="a markdown checklist: - [ ] text due 2026-12-01")
    p.add_argument("--repo", action="append", default=[], metavar="DIR",
                   help="a git repository to check (repeatable)")
    p.add_argument("--git-status-file", action="append", default=[], metavar="FILE",
                   help="saved output of: git status --porcelain -b (repeatable)")
    p.add_argument("--warn", type=float, default=80, help="disk %% that turns yellow (default 80)")
    p.add_argument("--crit", type=float, default=90, help="disk %% that turns red (default 90)")
    p.add_argument("--width", type=int, default=78, help="width of the dashboard (default 78)")
    p.add_argument("--color", choices=("auto", "always", "never"), default="auto")
    p.add_argument("--watch", type=float, metavar="SECONDS",
                   help="refresh every SECONDS until you press Ctrl+C")
    p.add_argument("--date", metavar="YYYY-MM-DD", help="treat this as today")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not (args.disk or args.disk_usage or args.tasks or args.repo or args.git_status_file):
        args.disk = ["."]
    if not 0 < args.warn <= args.crit <= 100:
        print("--warn and --crit must satisfy 0 < warn <= crit <= 100.", file=sys.stderr)
        return 2
    if args.watch is not None and args.watch <= 0:
        print("--watch needs a number of seconds above 0.", file=sys.stderr)
        return 2
    try:
        today = date.fromisoformat(args.date) if args.date else date.today()
    except ValueError:
        print("--date must look like 2026-11-30.", file=sys.stderr)
        return 2
    use_colour = args.color == "always" or (args.color == "auto" and sys.stdout.isatty())
    try:
        while True:
            text, alert = render(args, today, use_colour)
            if args.watch is not None and sys.stdout.isatty():
                print("\033[2J\033[H", end="")
            print(text)
            if args.watch is None:
                return 1 if alert else 0
            time.sleep(args.watch)
            today = date.fromisoformat(args.date) if args.date else date.today()
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError) as exc:
        print(f"Can't build the dashboard: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

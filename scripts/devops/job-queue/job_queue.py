#!/usr/bin/env python3
"""A small file-based job queue with retries and backoff.

Jobs are command lines stored as JSON files in a folder: pending, running, done and failed.
Add jobs, let a worker run them (a failing job is retried after a growing delay until it runs out
of retries), look at the queue, and requeue failed jobs. Everything that changes the queue needs
--apply; without it you only see what would happen.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess  # web-ok: commands only run for --work --apply; adding and listing work offline
import sys
from datetime import datetime, timedelta
from pathlib import Path

STATES = ("pending", "running", "done", "failed")
FMT = "%Y-%m-%d %H:%M:%S"


def split_command(command: str) -> list[str]:
    """Split like a shell would, keeping Windows backslashes in paths intact."""
    if sys.platform != "win32":
        return shlex.split(command)
    return [t[1:-1] if len(t) > 1 and t[0] == t[-1] and t[0] in "\"'" else t
            for t in shlex.split(command, posix=False)]


def folder(queue: Path, state: str) -> Path:
    return queue / state


def read_job(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_job(path: Path, job: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(job, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)  # a reader never sees a half-written job


def all_jobs(queue: Path) -> list[tuple[str, Path, dict]]:
    rows = []
    for state in STATES:
        for path in sorted(folder(queue, state).glob("*.json")):
            try:
                rows.append((state, path, read_job(path)))
            except (OSError, ValueError):
                rows.append((state, path, {"id": path.stem, "command": "(unreadable job file)"}))
    return rows


def new_id(queue: Path, now: datetime) -> str:
    base = now.strftime("%Y%m%d-%H%M%S")
    existing = {p.stem for _s, p, _j in all_jobs(queue)}
    n = 1
    while f"{base}-{n:03d}" in existing:
        n += 1
    return f"{base}-{n:03d}"


def make_job(queue: Path, command: str, now: datetime, retries: int, delay: int) -> dict:
    return {"id": new_id(queue, now), "command": command, "created": now.strftime(FMT),
            "attempts": 0, "max_retries": retries, "retry_delay": delay,
            "next_attempt": now.strftime(FMT), "last_error": "", "history": []}


def backoff(job: dict) -> timedelta:
    """Wait retry_delay, then twice that, then four times, ..."""
    return timedelta(seconds=job["retry_delay"] * 2 ** (job["attempts"] - 1))


def run_command(command: str, timeout: float) -> tuple[int, str]:
    try:
        result = subprocess.run(split_command(command), capture_output=True, text=True,
                                timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout:g} seconds"
    except (OSError, ValueError) as exc:
        return 127, f"couldn't start: {exc}"
    lines = (result.stderr if result.returncode else result.stdout).strip().splitlines()
    return result.returncode, (lines[-1][:150] if lines else "")


def work(queue: Path, now: datetime, timeout: float, limit: int, apply: bool) -> list[str]:
    messages = []
    ready = [(p, j) for s, p, j in all_jobs(queue) if s == "pending"
             and datetime.strptime(j.get("next_attempt", j["created"]), FMT) <= now]
    for path, job in ready[:limit]:
        label = f"{job['id']} ({job['command']})"
        if not apply:
            messages.append(f"would run {label}, attempt {job['attempts'] + 1} of "
                            f"{job['max_retries'] + 1}")
            continue
        running = folder(queue, "running") / path.name
        running.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.replace(path, running)  # claim it so a second worker can't take it too
        except OSError:
            continue
        code, note = run_command(job["command"], timeout)
        job["attempts"] += 1
        job["history"].append({"at": now.strftime(FMT), "exit": code, "note": note})
        if code == 0:
            write_job(folder(queue, "done") / path.name, job)
            messages.append(f"done    {label} {note}".rstrip())
        else:
            job["last_error"] = f"exit {code}: {note}".strip()
            if job["attempts"] > job["max_retries"]:
                write_job(folder(queue, "failed") / path.name, job)
                messages.append(f"FAILED  {label} after {job['attempts']} attempts "
                                f"({job['last_error']})")
            else:
                job["next_attempt"] = (now + backoff(job)).strftime(FMT)
                write_job(folder(queue, "pending") / path.name, job)
                messages.append(f"retry   {label}: {job['last_error']}; next try "
                                f"{job['next_attempt']}")
        running.unlink(missing_ok=True)
    if not ready:
        messages.append("nothing is ready to run")
    return messages


def requeue(queue: Path, which: str, now: datetime, apply: bool) -> list[str]:
    messages = []
    for state, path, job in all_jobs(queue):
        if state != "failed" or which not in ("all", job["id"]):
            continue
        verb = "requeued" if apply else "would requeue"
        messages.append(f"{verb} {job['id']} ({job['command']})")
        if apply:
            job.update(attempts=0, next_attempt=now.strftime(FMT), last_error="")
            write_job(folder(queue, "pending") / path.name, job)
            path.unlink()
    return messages or [f"no failed job matches '{which}'"]


def recover(queue: Path, apply: bool) -> list[str]:
    messages = []
    for path in sorted(folder(queue, "running").glob("*.json")):
        messages.append(f"{'moved back' if apply else 'would move back'} {path.stem} "
                        "(a worker stopped while running it)")
        if apply:
            os.replace(path, folder(queue, "pending") / path.name)
    return messages or ["no stuck jobs"]


def purge_done(queue: Path, apply: bool) -> list[str]:
    done = sorted(folder(queue, "done").glob("*.json"))
    if apply:
        for path in done:
            path.unlink()
    return [f"{'removed' if apply else 'would remove'} {len(done)} finished job(s)"]


def render_list(queue: Path) -> str:
    rows = all_jobs(queue)
    counts = {s: sum(1 for r in rows if r[0] == s) for s in STATES}
    lines = ["  ".join(f"{s}: {counts[s]}" for s in STATES)]
    for state, _path, job in rows:
        extra = ""
        if state == "pending":
            extra = f"attempt {job.get('attempts', 0) + 1}/{job.get('max_retries', 0) + 1}, " \
                    f"not before {job.get('next_attempt', '?')}"
        elif job.get("last_error"):
            extra = job["last_error"]
        lines.append(f"  {state:<8} {job.get('id', '?')}  {job.get('command', '')}"
                     + (f"  [{extra}]" if extra else ""))
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="A file-based job queue with retries.")
    p.add_argument("queue", help="the queue folder (created when you add the first job)")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--add", metavar="COMMAND", help="queue a command line")
    mode.add_argument("--work", action="store_true", help="run the jobs that are ready")
    mode.add_argument("--retry-failed", metavar="ID|all", help="put failed jobs back in the queue")
    mode.add_argument("--recover", action="store_true",
                      help="move jobs stuck in 'running' back to pending")
    mode.add_argument("--purge-done", action="store_true", help="delete finished job files")
    mode.add_argument("--list", action="store_true", help="show the queue (the default)")
    p.add_argument("--retries", type=int, default=2, help="retries after the first try (default 2)")
    p.add_argument("--delay", type=int, default=30,
                   help="seconds before the first retry; doubles each time (default 30)")
    p.add_argument("--timeout", type=float, default=300, help="seconds a job may run (default 300)")
    p.add_argument("--max-jobs", type=int, default=100, help="most jobs to run per --work")
    p.add_argument("--now", metavar="'YYYY-MM-DD HH:MM:SS'", help="pretend it is this time")
    p.add_argument("--apply", action="store_true", help="really change the queue / run jobs")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    queue = Path(args.queue)
    if args.retries < 0 or args.delay < 0 or args.timeout <= 0 or args.max_jobs < 1:
        print("--retries and --delay can't be negative; --timeout and --max-jobs must be above 0.",
              file=sys.stderr)
        return 2
    try:
        now = datetime.strptime(args.now, FMT) if args.now else datetime.now().replace(
            microsecond=0)
    except ValueError:
        print("--now must look like '2026-11-30 10:15:00'.", file=sys.stderr)
        return 2
    if args.add is not None:
        if not args.add.strip():
            print("The command is empty.", file=sys.stderr)
            return 2
        try:
            split_command(args.add)
        except ValueError as exc:
            print(f"Can't read the command: {exc}", file=sys.stderr)
            return 2
        job = make_job(queue, args.add, now, args.retries, args.delay)
        if args.apply:
            write_job(folder(queue, "pending") / f"{job['id']}.json", job)
        print(f"{'Queued' if args.apply else 'Would queue'} {job['id']}: {job['command']} "
              f"(up to {args.retries} retries, first retry after {args.delay}s)")
        if not args.apply:
            print("Dry run: nothing was written. Add --apply to queue it.")
        return 0
    if args.work or args.retry_failed or args.recover or args.purge_done:
        if args.work:
            messages = work(queue, now, args.timeout, args.max_jobs, args.apply)
        elif args.retry_failed:
            messages = requeue(queue, args.retry_failed, now, args.apply)
        elif args.recover:
            messages = recover(queue, args.apply)
        else:
            messages = purge_done(queue, args.apply)
        print("\n".join(messages))
        if not args.apply and messages and not messages[0].startswith(("no ", "nothing")):
            print("Dry run: nothing was changed. Add --apply to do it.")
        return 1 if any(m.startswith("FAILED") for m in messages) else 0
    if not queue.is_dir():
        print(f"No queue at {queue} yet. Add a job with --add.")
        return 0
    print(render_list(queue))
    return 0


if __name__ == "__main__":
    sys.exit(main())

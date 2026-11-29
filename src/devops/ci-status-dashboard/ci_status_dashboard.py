"""Show the latest GitHub Actions result for many repositories in one table."""
import argparse
import json
import os
import sys
import urllib.error  # web-ok: the network is only used for live repositories
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlencode

API = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
USER_AGENT = "daily-automation-scripts/1.0 (ci status dashboard)"
ORDER = {"FAIL": 0, "ERROR": 1, "RUNNING": 2, "CANCELLED": 3, "STALE": 4, "NO RUNS": 5, "PASS": 6}


def parse_time(text):
    return datetime.fromisoformat(text) if text else None


def age_text(then, now):
    if then is None:
        return "-"
    seconds = int((now - then).total_seconds())
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= size:
            return f"{seconds // size}{unit} ago"
    return "just now"


def fetch_latest(repo, branch, token):
    """The newest workflow run of a repository, or None if it has never run."""
    params = {"per_page": 1}
    if branch:
        params["branch"] = branch
    url = f"{API}/repos/{quote(repo, safe='/')}/actions/runs?{urlencode(params)}"
    headers = {"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as reply:
        runs = json.loads(reply.read()).get("workflow_runs") or []
    return runs[0] if runs else None


def classify(run, now, stale_days):
    """(label, detail) for a run dict (or None)."""
    if run is None:
        return "NO RUNS", "no workflow has run"
    when = parse_time(run.get("updated_at") or run.get("created_at"))
    status, conclusion = run.get("status"), run.get("conclusion")
    if status != "completed":
        return "RUNNING", status or "unknown"
    if conclusion == "success":
        label = "PASS"
    elif conclusion in ("failure", "timed_out", "startup_failure"):
        label = "FAIL"
    elif conclusion in ("cancelled", "skipped", "neutral", "stale"):
        label = "CANCELLED"
    else:
        label = "FAIL" if conclusion == "action_required" else "ERROR"
    if when and (now - when).days > stale_days:
        return "STALE", f"last run {(now - when).days} days ago ({conclusion})"
    return label, conclusion or ""


def row_for(repo, run, error, now, stale_days):
    if error:
        return {"repo": repo, "label": "ERROR", "detail": error, "workflow": "", "branch": "",
                "age": "-", "number": "", "url": ""}
    label, detail = classify(run, now, stale_days)
    when = parse_time((run or {}).get("updated_at") or (run or {}).get("created_at"))
    return {"repo": repo, "label": label, "detail": detail,
            "workflow": (run or {}).get("name", ""), "branch": (run or {}).get("head_branch", ""),
            "age": age_text(when, now), "number": (run or {}).get("run_number", ""),
            "url": (run or {}).get("html_url", "")}


def collect_live(repos, branch, token, jobs, now, stale_days):
    def one(repo):
        try:
            return row_for(repo, fetch_latest(repo, branch, token), None, now, stale_days)
        except urllib.error.HTTPError as err:
            reason = {404: "not found (or no access)", 403: "forbidden or rate limited",
                      401: "bad token"}.get(err.code, f"HTTP {err.code}")
            return row_for(repo, None, reason, now, stale_days)
        except (urllib.error.URLError, OSError, ValueError) as err:
            return row_for(repo, None, str(getattr(err, "reason", err))[:60], now, stale_days)

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        return list(pool.map(one, repos))


def render(rows, fmt, links):
    if fmt == "json":
        return json.dumps(rows, indent=1)
    if fmt == "markdown":
        lines = ["| Repository | Result | Workflow | Branch | When |", "|---|---|---|---|---|"]
        lines += [f"| {r['repo']} | {r['label']} | {r['workflow'] or '-'} | {r['branch'] or '-'} | "
                  f"{r['age']} |" for r in rows]
        return "\n".join(lines)
    width = max(len(r["repo"]) for r in rows)
    lines = [f"{'REPOSITORY':<{width}}  {'RESULT':<9} {'WORKFLOW':<14} {'BRANCH':<10} WHEN"]
    for r in rows:
        extra = f"  {r['url']}" if links and r["url"] else ""
        note = f"  ({r['detail']})" if r["label"] in ("ERROR", "STALE") else ""
        lines.append(f"{r['repo']:<{width}}  {r['label']:<9} {r['workflow'][:14]:<14} "
                     f"{r['branch'][:10]:<10} {r['age']}{note}{extra}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="CI status for many GitHub repositories.")
    parser.add_argument("repos", nargs="*", metavar="OWNER/NAME", help="repositories to check")
    parser.add_argument("--from-json", type=Path, dest="saved",
                        help="saved results {'repos': {name: [runs]}} instead of calling GitHub")
    parser.add_argument("--branch", help="only runs on this branch (default: any)")
    parser.add_argument("--stale-days", type=int, default=90,
                        help="call a run stale after this many days (90)")
    parser.add_argument("--now", help="treat this ISO time as now (for saved results)")
    parser.add_argument("--jobs", type=int, default=6, help="requests at once (6)")
    parser.add_argument("--links", action="store_true", help="show the run's web address")
    parser.add_argument("--fail-on", choices=["fail", "not-pass"], default="fail",
                        help="exit 1 on failures only, or on anything that isn't a pass")
    parser.add_argument("--format", choices=["text", "markdown", "json"], default="text")
    args = parser.parse_args(argv)
    if bool(args.saved) == bool(args.repos):
        parser.error("give repositories to check, or --from-json FILE (not both)")
    if args.jobs < 1 or args.stale_days < 1:
        parser.error("--jobs and --stale-days must be at least 1")
    try:
        now = (datetime.fromisoformat(args.now) if args.now else datetime.now(UTC))
        now = now if now.tzinfo else now.replace(tzinfo=UTC)
        if args.saved:
            data = json.loads(args.saved.read_text(encoding="utf-8"))["repos"]
            rows = [row_for(repo, (runs[0] if runs else None), None, now, args.stale_days)
                    for repo, runs in data.items()]
        else:
            token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
            rows = collect_live(args.repos, args.branch, token, args.jobs, now, args.stale_days)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as err:
        print(f"Can't build the dashboard: {err}", file=sys.stderr)
        return 1
    rows.sort(key=lambda r: (ORDER[r["label"]], r["repo"]))
    print(render(rows, args.format, args.links))
    counts = {label: sum(r["label"] == label for r in rows) for label in ORDER}
    if args.format == "text":
        print("\n" + ", ".join(f"{n} {label.lower()}" for label, n in counts.items() if n))
    failing = {"FAIL", "ERROR"} if args.fail_on == "fail" else set(ORDER) - {"PASS"}
    return 1 if any(r["label"] in failing for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())

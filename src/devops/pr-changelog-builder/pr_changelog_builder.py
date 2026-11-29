"""Build release notes from the pull requests merged in a period, grouped by label."""
import argparse
import json
import os
import re
import sys
import urllib.error  # web-ok: the network is only used for live repositories
import urllib.request
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote, urlencode

API = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
USER_AGENT = "daily-automation-scripts/1.0 (changelog builder)"
SECTIONS = [  # (heading, labels that put a pull request there); the first match wins
    ("Breaking changes", {"breaking", "breaking-change", "breaking change"}),
    ("Security", {"security"}),
    ("Features", {"feature", "enhancement", "feat"}),
    ("Bug fixes", {"bug", "fix", "bugfix", "regression"}),
    ("Performance", {"performance", "perf"}),
    ("Documentation", {"documentation", "docs"}),
    ("Dependencies", {"dependencies", "deps", "dependency"}),
    ("Maintenance", {"chore", "ci", "refactor", "maintenance", "tests", "test"})]
OTHER = "Other changes"
PREFIX = re.compile(r"^(feat|fix|docs|chore|perf|refactor|test|ci|build|style)(\([^)]*\))?!?:\s*",
                    re.IGNORECASE)


def parse_when(text, end_of_day=False):
    """A date or ISO time -> aware datetime. A bare date means its start (or end if asked)."""
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    if end_of_day and re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        moment += timedelta(days=1) - timedelta(seconds=1)
    return moment


def label_names(labels):
    """Lower-case label names from GitHub label objects or plain strings."""
    return {(label.get("name", "") if isinstance(label, dict) else str(label)).lower()
            for label in labels or []}


def section_for(labels):
    names = label_names(labels)
    for heading, wanted in SECTIONS:
        if names & wanted:
            return heading
    return OTHER


def tidy_title(title):
    cleaned = PREFIX.sub("", title.strip())
    return (cleaned[:1].upper() + cleaned[1:]) if cleaned else title.strip()


def select(prs, since, until, skip_labels, skip_bots):
    """Merged PRs inside the window, newest first, minus the ones the user excluded."""
    chosen = []
    for pr in prs:
        merged = pr.get("merged_at")
        if not merged:
            continue  # closed without merging
        when = parse_when(merged)
        if since and when < since or until and when > until:
            continue
        names = label_names(pr.get("labels"))
        user = (pr.get("user") or {}).get("login", "")
        if names & skip_labels or (skip_bots and (user.endswith("[bot]") or user == "dependabot")):
            continue
        chosen.append(pr)
    return sorted(chosen, key=lambda p: p["merged_at"], reverse=True)


def build(prs, heading):
    grouped = {}
    for pr in prs:
        grouped.setdefault(section_for(pr.get("labels") or []), []).append(pr)
    order = [name for name, _ in SECTIONS] + [OTHER]
    lines = [heading, ""]
    for name in order:
        if name not in grouped:
            continue
        lines += [f"### {name}", ""]
        for pr in grouped[name]:
            who = (pr.get("user") or {}).get("login")
            link = (f"[#{pr['number']}]({pr['html_url']})" if pr.get("html_url")
                    else f"#{pr['number']}")
            lines.append(f"- {tidy_title(pr['title'])} ({link})" + (f" by @{who}" if who else ""))
        lines.append("")
    people = sorted({(pr.get("user") or {}).get("login") for pr in prs} - {None, ""},
                    key=str.lower)
    if people:
        lines += ["### Contributors", "", ", ".join(f"@{p}" for p in people), ""]
    return "\n".join(lines).rstrip() + "\n", grouped


def api_get(path, params, token):
    url = f"{API}{path}" + (f"?{urlencode(params)}" if params else "")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as reply:
        return json.loads(reply.read())


def resolve_since(text, repo, token):
    """A date, or a tag/branch/commit whose date marks the start of the period."""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}([T ].*)?", text):
        return parse_when(text)
    commit = api_get(f"/repos/{repo}/commits/{quote(text, safe='')}", None, token)
    return parse_when(commit["commit"]["committer"]["date"])


def fetch_merged(repo, since, token, max_pages=10):
    found = []
    for page in range(1, max_pages + 1):
        batch = api_get(f"/repos/{repo}/pulls", {"state": "closed", "sort": "updated",
                                                 "direction": "desc", "per_page": 100,
                                                 "page": page}, token)
        found += batch
        oldest = min((parse_when(p["updated_at"]) for p in batch if p.get("updated_at")),
                     default=None)
        if len(batch) < 100 or (since and oldest and oldest < since):
            break
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build release notes from merged pull requests.")
    parser.add_argument("--repo", metavar="OWNER/NAME", help="the GitHub repository")
    parser.add_argument("--from-json", type=Path, dest="saved",
                        help="saved pull request list (JSON) instead of calling GitHub")
    parser.add_argument("--since", help="start of the period: a date, or a tag or commit")
    parser.add_argument("--until", help="end of the period: a date (whole day included)")
    parser.add_argument("--title", help="heading, e.g. v1.4.0 (default: the period)")
    parser.add_argument("--exclude-label", action="append", default=[], metavar="LABEL",
                        help="leave out pull requests with this label (repeatable)")
    parser.add_argument("--no-bots", action="store_true", help="leave out pull requests by bots")
    parser.add_argument("--output", type=Path, help="write to this new file instead of printing")
    parser.add_argument("--force", action="store_true", help="overwrite --output if it exists")
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown")
    args = parser.parse_args(argv)
    if bool(args.repo) == bool(args.saved):
        parser.error("give --repo OWNER/NAME, or --from-json FILE (not both)")
    if args.repo and not re.fullmatch(r"[\w.-]+/[\w.-]+", args.repo):
        parser.error("--repo must look like owner/name")
    if args.output and args.output.exists() and not args.force:
        print(f"{args.output} already exists; use --force to overwrite it.", file=sys.stderr)
        return 1
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    try:
        until = parse_when(args.until, end_of_day=True) if args.until else None
        if args.saved:
            since = parse_when(args.since) if args.since else None
            prs = json.loads(args.saved.read_text(encoding="utf-8"))
            if not isinstance(prs, list) or not all(isinstance(p, dict) for p in prs):
                raise ValueError("expected a JSON list of pull requests")
        else:
            since = resolve_since(args.since, args.repo, token) if args.since else None
            prs = fetch_merged(args.repo, since, token)
        chosen = select(prs, since, until, {n.lower() for n in args.exclude_label}, args.no_bots)
    except (OSError, ValueError, KeyError, TypeError, urllib.error.URLError) as err:
        print(f"Can't build the changelog: {getattr(err, 'reason', err)}", file=sys.stderr)
        return 1
    if not chosen:
        print("No merged pull requests in that period.", file=sys.stderr)
        return 1
    period = " to ".join(x[:10] for x in (since and since.isoformat(), until and until.isoformat())
                         if x) or date.today().isoformat()
    heading = f"## {args.title or 'Changes'} ({period})"
    text, grouped = build(chosen, heading)
    if args.format == "json":
        text = json.dumps({"heading": heading, "sections": {
            name: [{"number": p["number"], "title": tidy_title(p["title"]),
                    "author": (p.get("user") or {}).get("login")} for p in prs]
            for name, prs in grouped.items()}}, indent=1) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
        print(f"Wrote {args.output}: {len(chosen)} pull request(s) in {len(grouped)} section(s).")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())

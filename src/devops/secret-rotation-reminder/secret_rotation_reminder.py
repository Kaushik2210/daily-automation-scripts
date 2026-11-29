"""Flag secrets that are overdue for rotation, from an inventory that holds metadata only."""
import argparse
import csv
import json
import sys
from datetime import date, timedelta
from pathlib import Path

FORBIDDEN_COLUMNS = {"value", "secret", "password", "passwd", "token", "key", "api_key", "apikey",
                     "secret_value", "token_value", "private_key"}
ORDER = {"overdue": 0, "unknown": 1, "soon": 2, "ok": 3}


def parse_date(text):
    text = str(text or "").strip().replace("/", "-")
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def load(path):
    """Read the inventory (CSV or JSON) into a list of dicts with lower-case keys."""
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".json":
        data = json.loads(text)
        rows = data.get("secrets", []) if isinstance(data, dict) else data
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise ValueError("expected a list of secrets (or {\"secrets\": [...]})")
    else:
        rows = list(csv.DictReader(text.splitlines()))
    return [{str(k).strip().lower(): ("" if v is None else v) for k, v in row.items()}
            for row in rows]


def check_for_real_secrets(rows):
    """The inventory must hold names and dates only. Refuse a column that looks like a secret."""
    columns = {key for row in rows for key in row}
    bad = sorted(columns & FORBIDDEN_COLUMNS)
    if bad:
        raise ValueError(f"the file has a '{bad[0]}' column, which looks like the secrets "
                         "themselves. Remove it: this tool only needs names, owners and dates")


def assess(rows, today, default_days, warn_days):
    items = []
    for number, row in enumerate(rows, 1):
        name = str(row.get("name") or f"row {number}").strip()
        try:
            days = int(float(row.get("rotate_every_days") or default_days))
            if days < 1:
                raise ValueError
        except ValueError:
            days = default_days
        last = parse_date(row.get("last_rotated"))
        item = {"name": name, "owner": str(row.get("owner") or "").strip() or "(no owner)",
                "type": str(row.get("type") or "").strip(), "every_days": days,
                "last_rotated": last.isoformat() if last else None, "due": None,
                "days_left": None, "status": "unknown", "note": ""}
        if last is None:
            raw = str(row.get("last_rotated") or "").strip()
            item["note"] = ("no rotation date recorded"
                            if raw.lower() in ("", "not-recorded", "n/a", "never", "unknown")
                            else f"can't read the date '{raw}'")
        else:
            due = last + timedelta(days=days)
            item["due"] = due.isoformat()
            item["days_left"] = (due - today).days
            item["status"] = ("overdue" if item["days_left"] < 0
                              else "soon" if item["days_left"] <= warn_days else "ok")
        items.append(item)
    items.sort(key=lambda i: (ORDER[i["status"]], i["days_left"] if i["days_left"] is not None
                              else 0, i["name"]))
    return items


def when(item):
    if item["status"] == "unknown":
        return item["note"]
    left = item["days_left"]
    if left < 0:
        return f"overdue by {-left} day(s)"
    return "due today" if left == 0 else f"due in {left} day(s)"


def render(items, fmt, by_owner):
    if fmt == "json":
        return json.dumps(items, indent=1)
    if fmt == "csv":
        lines = ["name,owner,type,last_rotated,due,status,days_left"]
        for i in items:
            left = "" if i["days_left"] is None else i["days_left"]
            lines.append(f'"{i["name"]}","{i["owner"]}","{i["type"]}",{i["last_rotated"] or ""},'
                         f'{i["due"] or ""},{i["status"]},{left}')
        return "\n".join(lines)
    groups = {}
    for item in items:
        groups.setdefault(item["owner"] if by_owner else "", []).append(item)
    lines = []
    for owner, group in sorted(groups.items()):
        if by_owner:
            lines.append(f"\n{'## ' if fmt == 'markdown' else ''}{owner}")
        if fmt == "markdown":
            lines += ["| Secret | Type | Last rotated | Due | Status |", "|---|---|---|---|---|"]
            lines += [f"| {i['name']} | {i['type']} | {i['last_rotated'] or '-'} | "
                      f"{i['due'] or '-'} | {when(i)} |" for i in group]
        else:
            width = max(len(i["name"]) for i in group)
            lines += [f"  {i['status'].upper():<8} {i['name']:<{width}}  {when(i)}"
                      + (f"  (last {i['last_rotated']}, every {i['every_days']}d)"
                         if i["last_rotated"] else "") for i in group]
    return "\n".join(lines).lstrip("\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Flag secrets overdue for rotation.")
    parser.add_argument("inventory", type=Path,
                        help="CSV or JSON with name, owner, type, last_rotated, rotate_every_days")
    parser.add_argument("--default-days", type=int, default=90,
                        help="rotation window when a row has none (90)")
    parser.add_argument("--warn-days", type=int, default=14, help="warn this many days ahead (14)")
    parser.add_argument("--today", help="treat this date as today, YYYY-MM-DD")
    parser.add_argument("--owner", help="only this owner's secrets")
    parser.add_argument("--by-owner", action="store_true", help="group the report by owner")
    parser.add_argument("--fail-on", choices=["none", "soon", "unknown", "overdue"],
                        default="overdue", help="exit 1 at this level or worse (overdue)")
    parser.add_argument("--format", choices=["text", "markdown", "json", "csv"], default="text")
    args = parser.parse_args(argv)
    if args.default_days < 1 or args.warn_days < 0:
        parser.error("--default-days must be at least 1 and --warn-days can't be negative")
    today = parse_date(args.today) if args.today else date.today()
    if today is None:
        parser.error(f"--today must look like 2026-11-28, got '{args.today}'")
    try:
        rows = load(args.inventory)
        check_for_real_secrets(rows)
    except (OSError, ValueError, UnicodeDecodeError) as err:
        print(f"Can't use that inventory: {err}", file=sys.stderr)
        return 1
    if args.owner:
        rows = [r for r in rows if str(r.get("owner", "")).strip().lower() == args.owner.lower()]
    if not rows:
        print("No secrets listed.", file=sys.stderr)
        return 1
    items = assess(rows, today, args.default_days, args.warn_days)
    print(render(items, args.format, args.by_owner))
    counts = {s: sum(i["status"] == s for i in items) for s in ORDER}
    if args.format in ("text", "markdown"):
        print(f"\n{counts['overdue']} overdue, {counts['unknown']} with no usable date, "
              f"{counts['soon']} due within {args.warn_days} days, {counts['ok']} fine "
              f"(as of {today}).")
    limit = {"none": None, "soon": 2, "unknown": 1, "overdue": 0}[args.fail_on]
    bad = limit is not None and any(ORDER[i["status"]] <= limit for i in items)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

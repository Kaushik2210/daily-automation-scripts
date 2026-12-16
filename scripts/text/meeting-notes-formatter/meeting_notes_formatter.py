#!/usr/bin/env python3
"""Turn rough meeting notes into tidy minutes.

It looks for the usual cues in plain notes: "present:" and "absent:" lines, an "agenda" list,
"Decided:" and "agreed to ..." lines, "Action:", "TODO" and "[ ]" items (with an owner and a
"by Friday" style due date), questions, a "parking lot" and the next meeting. Anything else is
kept as discussion. The result is markdown, plain text or JSON.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
VERBS = {"check", "send", "update", "write", "fix", "review", "prepare", "schedule", "follow",
         "share", "create", "book", "email", "call", "ask", "draft", "confirm", "finish", "add",
         "remove", "test", "investigate", "contact", "set", "publish", "plan", "organise",
         "organize", "arrange", "reply", "resolve", "document", "collect", "order"}

PEOPLE_LINE = re.compile(
    r"^(present|attendees?|attending|here|absent|apologies|regrets)\s*:\s*(.*)$", re.IGNORECASE)
DECISION_LINE = re.compile(r"^(?:decided|decision|agreed|resolved)\s*:\s*(.+)$", re.IGNORECASE)
AGREED_TO = re.compile(r"^(agreed\s+(?:to|that)\b.+)$", re.IGNORECASE)
ACTION_PREFIX = re.compile(
    r"^(?:-\s*)?(?:(?:action(?:\s*items?)?\s*[:\-]|ai\s*:|task\s*:|to-?do\b\s*:?)\s*"
    r"|\[( |x|X)\]\s*)(.+)$", re.IGNORECASE)
QUESTION_PREFIX = re.compile(r"^(?:question|q|open question)\s*:\s*(.+)$", re.IGNORECASE)
PARKING = re.compile(r"^parking\s*lot\s*:\s*(.*)$", re.IGNORECASE)
NEXT = re.compile(r"^next\s+(?:meeting|sync|call)\s*:\s*(.+)$", re.IGNORECASE)
DATE_LINE = re.compile(r"^date\s*:\s*(.+)$", re.IGNORECASE)
AGENDA = re.compile(r"^agenda\s*:?\s*$", re.IGNORECASE)
DUE = re.compile(r"\s+(?:by|due|before|until)\s+([^,.;]+?)\s*[.]?$", re.IGNORECASE)
OWNER_WILL = re.compile(r"^@?([A-Z][\w'-]*)\s+(?:will|to|should|must|can|needs to)\s+(.+)$")
BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")


def parse_date(text: str, ref: date | None = None) -> date | None:
    """Understand '24 Nov 2026', '2026-11-24', '30/11', 'Friday' (next one after ref)."""
    t = text.strip().strip(".").lower()
    ref = ref or date.today()
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", t)
    try:
        if m:
            return date(int(m[1]), int(m[2]), int(m[3]))
        m = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3})[a-z]*\.?(?:,?\s+(\d{4}))?", t)
        if m and m[2] in MONTHS:
            return date(int(m[3] or ref.year), MONTHS[m[2]], int(m[1]))
        m = re.fullmatch(r"([a-z]{3})[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?", t)
        if m and m[1] in MONTHS:
            return date(int(m[3] or ref.year), MONTHS[m[1]], int(m[2]))
        m = re.fullmatch(r"(\d{1,2})[/.](\d{1,2})(?:[/.](\d{4}))?", t)
        if m:
            return date(int(m[3] or ref.year), int(m[2]), int(m[1]))  # day first
    except ValueError:
        return None
    word = re.sub(r"^(?:next|this)\s+", "", t)
    for i, name in enumerate(WEEKDAYS):
        if word in (name, name[:3]):
            ahead = (i - ref.weekday()) % 7 or 7
            return ref + timedelta(days=ahead)
    if t == "tomorrow":
        return ref + timedelta(days=1)
    return None


def split_names(text: str) -> list[str]:
    parts = re.split(r",|;|\band\b|&", text)
    return [p.strip() for p in parts if p.strip()]


def clean(text: str) -> str:
    text = " ".join(text.split())
    return text[:1].upper() + text[1:] if text else text


def find_date_in(text: str) -> tuple[date | None, str]:
    """Pull a date off the end of a title line like 'Weekly sync - 24 Nov 2026'."""
    m = re.search(r"\s*[-–—,|(]*\s*(\d{4}-\d{2}-\d{2}|\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9}"
                  r"\.?,?\s+\d{4}|[A-Za-z]{3,9}\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})\)?\s*$",
                  text)
    if m:
        found = parse_date(m.group(1), date.today())
        if found:
            return found, text[:m.start()].strip(" -–—|(,")
    return None, text.strip()


def parse_action(text: str, people: list[str], ref: date | None, done: bool = False) -> dict:
    text = text.strip().rstrip(".")
    due_text, due = None, None
    m = DUE.search(text)
    if m:
        due_text = m.group(1).strip()
        due = parse_date(due_text, ref)
        text = text[:m.start()].strip()
    owner = None
    lowered = {p.lower(): p for p in people}
    m = OWNER_WILL.match(text)
    if m:
        owner, text = m.group(1), m.group(2)
    else:
        first, _, rest = text.partition(" ")
        key = first.rstrip(":,").lower()
        if key in lowered and rest:
            owner, text = lowered[key], rest
            nxt = rest.split(None, 1)[0].lower()
            if nxt in ("will", "to") and " " in rest:
                text = rest.split(None, 1)[1]
    if owner and owner.lower() in lowered:
        owner = lowered[owner.lower()]
    return {"owner": owner, "task": clean(text), "due": due.isoformat() if due else None,
            "due_text": due_text, "done": done}


def parse_notes(raw: str, ref_date: date | None = None) -> dict:
    lines = [ln.rstrip() for ln in raw.splitlines()]
    meeting = {"title": "", "date": None, "present": [], "absent": [], "agenda": [],
               "discussion": [], "decisions": [], "actions": [], "questions": [],
               "parking_lot": [], "next_meeting": None}
    body = list(lines)
    while body and not body[0].strip():
        body.pop(0)
    if body and not (PEOPLE_LINE.match(body[0]) or AGENDA.match(body[0].strip())):
        found, title = find_date_in(body.pop(0).strip().lstrip("#").strip())
        meeting["title"], meeting["date"] = title, found
    in_agenda = False
    pending_actions: list[tuple[str, bool]] = []
    for line in body:
        text = line.strip()
        if not text:
            in_agenda = False
            continue
        if in_agenda and BULLET.match(text):
            meeting["agenda"].append(clean(BULLET.sub("", text)))
            continue
        in_agenda = False
        if AGENDA.match(text):
            in_agenda = True
            continue
        m = DATE_LINE.match(text)
        if m and not meeting["date"]:
            meeting["date"] = parse_date(m.group(1), date.today())
            continue
        m = PEOPLE_LINE.match(text)
        if m:
            key = "absent" if m.group(1).lower() in ("absent", "apologies", "regrets") \
                else "present"
            meeting[key].extend(split_names(m.group(2)))
            continue
        m = PARKING.match(text)
        if m:
            meeting["parking_lot"].extend(clean(x) for x in re.split(r",|;", m.group(1))
                                          if x.strip())
            continue
        m = NEXT.match(text)
        if m:
            meeting["next_meeting"] = clean(m.group(1))
            continue
        m = QUESTION_PREFIX.match(text)
        if m:
            meeting["questions"].append(clean(m.group(1)))
            continue
        m = DECISION_LINE.match(text)
        if m:
            meeting["decisions"].append(clean(m.group(1)).rstrip("."))
            continue
        m = AGREED_TO.match(text)
        if m:
            meeting["decisions"].append(clean(m.group(1)).rstrip("."))
            continue
        m = ACTION_PREFIX.match(text)
        if m:
            pending_actions.append((m.group(2), (m.group(1) or "").lower() == "x"))
            continue
        name, sep, rest = text.partition(":")
        if sep and rest.strip() and rest.split()[0].lower() in VERBS and len(name.split()) == 1:
            pending_actions.append((f"{name} {rest.strip()}", False))
            continue
        if text.endswith("?"):
            meeting["questions"].append(clean(text))
            continue
        meeting["discussion"].append(clean(BULLET.sub("", text)))
    people = meeting["present"] + meeting["absent"]
    ref = meeting["date"] or ref_date or date.today()
    meeting["actions"] = [parse_action(t, people, ref, done) for t, done in pending_actions]
    meeting["date"] = meeting["date"].isoformat() if meeting["date"] else None
    return meeting


def render_markdown(m: dict) -> str:
    out = [f"# {m['title'] or 'Meeting notes'}", ""]
    if m["date"]:
        day = datetime.strptime(m["date"], "%Y-%m-%d").strftime("%A")
        out.append(f"**Date:** {m['date']} ({day})  ")
    if m["present"]:
        out.append(f"**Attendees:** {', '.join(m['present'])}  ")
    if m["absent"]:
        out.append(f"**Absent:** {', '.join(m['absent'])}  ")
    if out[-1] != "":
        out.append("")

    def section(title: str, items: list[str], numbered: bool = False) -> None:
        if items:
            out.append(f"## {title}")
            out.extend(f"{i}. {x}" if numbered else f"- {x}" for i, x in enumerate(items, 1))
            out.append("")

    section("Agenda", m["agenda"], numbered=True)
    section("Discussion", m["discussion"])
    section("Decisions", m["decisions"])
    if m["actions"]:
        out += ["## Action items", "", "| Done | Owner | Task | Due |", "| --- | --- | --- | --- |"]
        for a in m["actions"]:
            due = a["due"] or a["due_text"] or ""
            if a["due"] and a["due_text"]:
                day = datetime.strptime(a["due"], "%Y-%m-%d").strftime("%a")
                due = f"{a['due']} ({day})"
            out.append(f"| {'x' if a['done'] else ' '} | {a['owner'] or '?'} | "
                       f"{a['task'].replace('|', '/')} | {due or '-'} |")
        out.append("")
    section("Open questions", m["questions"])
    section("Parking lot", m["parking_lot"])
    if m["next_meeting"]:
        out += ["## Next meeting", "", m["next_meeting"], ""]
    return "\n".join(out).rstrip() + "\n"


def render_text(m: dict) -> str:
    out = [(m["title"] or "Meeting notes").upper()]
    if m["date"]:
        out.append(f"Date: {m['date']}")
    if m["present"]:
        out.append("Attendees: " + ", ".join(m["present"]))
    if m["absent"]:
        out.append("Absent: " + ", ".join(m["absent"]))
    for title, key in (("AGENDA", "agenda"), ("DISCUSSION", "discussion"),
                       ("DECISIONS", "decisions")):
        if m[key]:
            out += ["", title] + [f"  - {x}" for x in m[key]]
    if m["actions"]:
        out += ["", "ACTION ITEMS"]
        for a in m["actions"]:
            due = a["due"] or a["due_text"]
            out.append(f"  [{'x' if a['done'] else ' '}] {a['owner'] or '?'}: {a['task']}"
                       + (f" (due {due})" if due else ""))
    for title, key in (("OPEN QUESTIONS", "questions"), ("PARKING LOT", "parking_lot")):
        if m[key]:
            out += ["", title] + [f"  - {x}" for x in m[key]]
    if m["next_meeting"]:
        out += ["", f"NEXT MEETING: {m['next_meeting']}"]
    return "\n".join(out) + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Turn rough meeting notes into tidy minutes.")
    p.add_argument("notes", help="the raw notes file (use - to read from standard input)")
    p.add_argument("--format", choices=("markdown", "text", "json"), default="markdown")
    p.add_argument("--output", "-o", help="write the minutes here instead of printing them")
    p.add_argument("--force", action="store_true", help="overwrite the output file if it exists")
    p.add_argument("--date", metavar="YYYY-MM-DD",
                   help="the meeting date, if the notes don't say (also used for 'by Friday')")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        # a Windows console or pipe can't encode every character
        sys.stdout.reconfigure(errors="replace")
    args = parse_args(argv)
    ref = None
    if args.date:
        try:
            ref = datetime.strptime(args.date, "%Y-%m-%d").date()
        except ValueError:
            print("--date must look like 2026-11-24.", file=sys.stderr)
            return 1
    try:
        raw = sys.stdin.read() if args.notes == "-" else Path(args.notes).read_text(
            encoding="utf-8", errors="replace")
    except OSError as exc:
        print(f"Can't read the notes: {exc}", file=sys.stderr)
        return 1
    if not raw.strip():
        print("The notes are empty.", file=sys.stderr)
        return 1
    meeting = parse_notes(raw, ref)
    if ref and not meeting["date"]:
        meeting["date"] = ref.isoformat()
    rendered = {"markdown": render_markdown, "text": render_text,
                "json": lambda m: json.dumps(m, indent=2, ensure_ascii=False) + "\n"}[
        args.format](meeting)
    if args.output:
        target = Path(args.output)
        if target.exists() and not args.force:
            print(f"{target} already exists; add --force to overwrite it.", file=sys.stderr)
            return 1
        target.write_text(rendered, encoding="utf-8", newline="")
        print(f"Wrote the minutes to {target}")
    else:
        sys.stdout.write(rendered)
    unowned = [a for a in meeting["actions"] if not a["owner"]]
    if unowned:
        print(f"Note: {len(unowned)} action item(s) have no owner.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

import json
from datetime import date

import meeting_notes_formatter as mnf
import pytest

RAW = """Design review - 24 Nov 2026
present: Ada, Sam and Mira
absent: Lee

agenda
- logo options
- colours

Ada showed three logo options. Sam prefers the second.
Decided: go with option two.
agreed to revisit the colours next week.

Action: Mira will export the logo files by Friday
TODO Sam to book the print shop due 30 Nov
[x] Ada send the brief to the printer
[ ] Lee check the budget
Sam: update the style guide
Someone should tidy the shared drive

Question: who owns the brand site?
Is the budget approved?
Parking lot: merch ideas; swag
next meeting: Tuesday at 10
"""


@pytest.fixture
def meeting():
    return mnf.parse_notes(RAW)


def test_title_date_and_people(meeting):
    assert meeting["title"] == "Design review" and meeting["date"] == "2026-11-24"
    assert meeting["present"] == ["Ada", "Sam", "Mira"] and meeting["absent"] == ["Lee"]


def test_agenda_decisions_questions_parking_and_next(meeting):
    assert meeting["agenda"] == ["Logo options", "Colours"]
    assert meeting["decisions"] == ["Go with option two",
                                    "Agreed to revisit the colours next week"]
    assert meeting["questions"] == ["Who owns the brand site?", "Is the budget approved?"]
    assert meeting["parking_lot"] == ["Merch ideas", "Swag"]
    assert meeting["next_meeting"] == "Tuesday at 10"


def test_everything_else_is_discussion(meeting):
    assert meeting["discussion"] == [
        "Ada showed three logo options. Sam prefers the second.",
        "Someone should tidy the shared drive"]


def test_action_items_owners_dates_and_status(meeting):
    got = [(a["owner"], a["task"], a["due"], a["done"]) for a in meeting["actions"]]
    assert got == [
        ("Mira", "Export the logo files", "2026-11-27", False),   # the Friday after Tue 24 Nov
        ("Sam", "Book the print shop", "2026-11-30", False),
        ("Ada", "Send the brief to the printer", None, True),
        ("Lee", "Check the budget", None, False),                 # absent people can own tasks
        ("Sam", "Update the style guide", None, False)]
    assert meeting["actions"][0]["due_text"] == "Friday"


@pytest.mark.parametrize("text,expected", [
    ("2026-12-25", date(2026, 12, 25)),
    ("3 Dec", date(2026, 12, 3)),
    ("3rd December 2027", date(2027, 12, 3)),
    ("Dec 3", date(2026, 12, 3)),
    ("30/11", date(2026, 11, 30)),
    ("30.11.2027", date(2027, 11, 30)),
    ("Friday", date(2026, 11, 27)),
    ("next Tuesday", date(2026, 12, 1)),
    ("tue", date(2026, 12, 1)),
    ("tomorrow", date(2026, 11, 25)),
    ("31/02", None),
    ("whenever", None),
    ("", None)])
def test_parse_date(text, expected):
    assert mnf.parse_date(text, date(2026, 11, 24)) == expected


def test_owner_forms():
    people = ["Ada", "Bo"]
    one = mnf.parse_action("@Bo will fix the build by 3 Dec.", people, date(2026, 11, 1))
    assert (one["owner"], one["task"], one["due"]) == ("Bo", "Fix the build", "2026-12-03")
    two = mnf.parse_action("nobody has this yet", people, None)
    assert two["owner"] is None and two["task"] == "Nobody has this yet"
    three = mnf.parse_action("ada: prepare slides", people, None)
    assert (three["owner"], three["task"]) == ("Ada", "Prepare slides")


def test_words_that_look_like_prefixes_are_not_actions():
    m = mnf.parse_notes("Sync\n\nAI tools came up again.\nAction plan is ready.\nTodoist rocks.\n")
    assert m["actions"] == [] and len(m["discussion"]) == 3


def test_markdown_output(meeting):
    text = mnf.render_markdown(meeting)
    assert text.startswith("# Design review\n\n**Date:** 2026-11-24 (Tuesday)  \n")
    assert "## Agenda\n1. Logo options\n2. Colours\n" in text
    assert "| x | Ada | Send the brief to the printer | - |" in text
    assert "|   | Mira | Export the logo files | 2026-11-27 (Fri) |" in text
    assert "## Next meeting\n\nTuesday at 10\n" in text


def test_empty_sections_are_left_out():
    text = mnf.render_markdown(mnf.parse_notes("Quick chat\n\nWe talked.\n"))
    assert text == "# Quick chat\n\n## Discussion\n- We talked.\n"
    assert "Action items" not in text and "Agenda" not in text


def test_cli_formats_and_output(tmp_path, capsys):
    notes = tmp_path / "n.txt"
    notes.write_text(RAW, encoding="utf-8")
    assert mnf.main([str(notes), "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["actions"][0]["owner"] == "Mira"
    assert mnf.main([str(notes), "--format", "text"]) == 0
    assert "ACTION ITEMS\n  [ ] Mira: Export the logo files (due 2026-11-27)" in (
        capsys.readouterr().out)
    out = tmp_path / "minutes.md"
    assert mnf.main([str(notes), "-o", str(out)]) == 0
    assert out.read_text(encoding="utf-8").startswith("# Design review")
    assert mnf.main([str(notes), "-o", str(out)]) == 1
    assert "--force" in capsys.readouterr().err
    assert mnf.main([str(notes), "-o", str(out), "--force"]) == 0


def test_date_option_for_notes_without_a_date(tmp_path, capsys):
    notes = tmp_path / "n.txt"
    notes.write_text("Standup\n\nAction: Ann will send it by Friday\n", encoding="utf-8")
    assert mnf.main([str(notes), "--date", "2026-11-24", "--format", "json"]) == 0
    captured = capsys.readouterr()
    data = json.loads(captured.out)
    assert data["date"] == "2026-11-24" and data["actions"][0]["due"] == "2026-11-27"
    assert data["actions"][0]["owner"] == "Ann" and captured.err == ""


def test_warns_about_actions_without_owner(tmp_path, capsys):
    notes = tmp_path / "n.txt"
    notes.write_text("Standup\n\nAction: somebody send the invoice\n", encoding="utf-8")
    assert mnf.main([str(notes)]) == 0
    assert "1 action item(s) have no owner" in capsys.readouterr().err


def test_errors(tmp_path, capsys):
    assert mnf.main([str(tmp_path / "missing.txt")]) == 1
    empty = tmp_path / "empty.txt"
    empty.write_text("  \n\n", encoding="utf-8")
    assert mnf.main([str(empty)]) == 1
    assert "The notes are empty." in capsys.readouterr().err
    assert mnf.main([str(empty), "--date", "24/11/2026"]) == 1


def test_output_survives_a_narrow_console_encoding(tmp_path, monkeypatch):
    import io
    import sys

    from meeting_notes_formatter import main as run

    source = tmp_path / "notes.txt"
    source.write_text(
        "# Weekly sync ☃\n- Decided to ship on Friday ☃\n- TODO Sam: test it "
        "☃\n",
        encoding="utf-8",
    )
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    run([str(source)])
    sys.stdout.flush()
    assert b"?" in raw.getvalue()

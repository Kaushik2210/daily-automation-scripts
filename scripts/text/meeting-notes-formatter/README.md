# meeting-notes-formatter

## Purpose
Turn the rough notes you type during a meeting into tidy minutes: who was there, the agenda,
what was decided, who has to do what by when, open questions and what was parked for later. You
write in plain sentences with a few simple cues; it does the layout.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
python meeting_notes_formatter.py notes.txt
python meeting_notes_formatter.py notes.txt -o minutes.md
python meeting_notes_formatter.py notes.txt --format text
python meeting_notes_formatter.py notes.txt --format json --date 2026-11-24
```

Cues it understands (capital letters don't matter):

| In your notes | Becomes |
| --- | --- |
| first line, optionally ending in a date: `Weekly sync - 24 Nov 2026` | title and date |
| `present: Ada, Sam and Mira` / `absent: Lee` | attendees / absent |
| `agenda` followed by `- item` lines | numbered agenda |
| `Decided: ...`, `Decision: ...`, `Agreed: ...`, `agreed to ...` | decisions |
| `Action: ...`, `TODO ...`, `[ ] ...`, `[x] ...` (done), `Name: <verb> ...` | action items |
| `Question: ...` or any line ending in `?` | open questions |
| `Parking lot: dark mode, mobile app` | parking lot |
| `next meeting: ...` | next meeting |
| anything else | discussion |

- **Owners:** `Mira will ...`, `Tom to ...`, `@Sam will ...`, or a name from the attendee list at the
  start of the item (`Ada send the press release`). Items with no owner show `?` and the tool
  warns about them on the screen.
- **Due dates:** a trailing `by Friday`, `due 27 Nov`, `before 30/11` is turned into a real date
  (`2026-11-27`). Weekdays mean the next one after the meeting; `30/11` is day first. Anything it
  can't read is kept as you wrote it.
- `--date YYYY-MM-DD` gives the meeting date when your notes don't have one.
- `-o FILE` writes the minutes to a file (not over an existing one unless you add `--force`).

## Example
`raw-meeting.txt`

```
# Weekly product sync

**Date:** 2026-11-24 (Tuesday)  
**Attendees:** Ada, Sam, Mira, Tom  
**Absent:** Lee  

## Agenda
1. Launch date
2. Pricing page
3. Support backlog

## Discussion
- Ada opened with the launch status. We are on track but the pricing page is late.
- Mira thinks the pricing copy is too long. Sam disagreed, wants to keep the comparison table.

## Decisions
- Launch moves to Thursday 3 Dec
- Agreed to ship the short version first and test the table later

## Action items

| Done | Owner | Task | Due |
| --- | --- | --- | --- |
|   | Mira | Rewrite the pricing copy | 2026-11-27 (Fri) |
|   | Tom | Update the support macros | 2026-11-27 (Fri) |
|   | Ada | Send the launch announcement to the press list | 2026-11-30 (Mon) |
|   | Sam | Check the invoice export bug | - |

## Open questions
- Do we need legal review for the new terms page?

## Parking lot
- Dark mode
- Mobile app roadmap

## Next meeting

Tuesday 1 Dec at 10:00
```

## Notes
- It never invents anything: a line it doesn't recognise goes to Discussion rather than being
  guessed at, so skim the Action items table before sending the minutes round.
- Names are only recognised as owners when they are in `present:`/`absent:` or written as
  `Name will/to ...`.
- The input file is only read, never changed.

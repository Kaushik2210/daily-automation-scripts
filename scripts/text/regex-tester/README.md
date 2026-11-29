# regex-tester

## Purpose
Try a regular expression on some text and see exactly what it does: every match, where it is
(line, column and character range), what each group captured, the text with the matches marked,
and optionally the result of a find-and-replace. It also refuses patterns that could hang your
computer.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
python regex_tester.py "(?P<user>\w+)@(\w+)\.com" --text "mail ann@site.com now"
python regex_tester.py "^ERROR" --file app.log --flags m
python regex_tester.py "(\d+)-(\d+)" --text "10-20" --replace "\2-\1"
python regex_tester.py "colou?r" --text "Color and colour" --flags i --format json
```

- Patterns use Python's `re` syntax. Quote them in your shell so it doesn't eat the backslashes.
- **Flags:** `i` ignore case, `m` `^` and `$` match at every line, `s` `.` matches newlines,
  `x` verbose patterns, `a` ASCII-only `\w`. Combine them, as in `--flags im`.
- **Replacement:** `--replace` takes `\1`, `\2` or `\g<name>` for groups, and shows the new text
  without changing any file.
- **Limits:** at most 50 matches are listed (`--max-matches`), and the text can be up to a million
  characters.
- **Safety check:** a repeat inside an unbounded repeat, like `(a+)+$` or `(\d+\s*)*x`, can take
  exponential time on text that almost matches. Those patterns are refused with an explanation;
  `--allow-slow` runs them anyway.
- **Exit codes:** 0 when something matched, 1 for no match, 2 for a bad pattern or options.

## Example
`"^ERROR (?P<date>\d{4}-\d{2}-\d{2}) (.+)$" --flags m --text "..." --replace "\g<date>: \2"`

```
2 match(es) for /^ERROR (?P<date>\d{4}-\d{2}-\d{2}) (.+)$/m:
  1. 'ERROR 2026-11-03 disk almost full' at line 2, column 1 (characters 24-57)
       group 1 (date): '2026-11-03'
       group 2: 'disk almost full'
  2. 'ERROR 2026-11-05 backup timed out' at line 4, column 1 (characters 85-118)
       group 1 (date): '2026-11-05'
       group 2: 'backup timed out'

Matches marked in the text:
INFO 2026-11-03 started
[[ERROR 2026-11-03 disk almost full]]
INFO 2026-11-04 cleaned up
[[ERROR 2026-11-05 backup timed out]]

After replacing:
INFO 2026-11-03 started
2026-11-03: disk almost full
INFO 2026-11-04 cleaned up
2026-11-05: backup timed out
```

## Notes
- Positions are counted in characters, starting at 1 for lines and columns and at 0 for the
  character range.
- The safety check looks at the shape of the pattern, so it can't catch every slow pattern, and it
  occasionally refuses one that would have been fine; that is what `--allow-slow` is for.
- Nothing is written to disk.

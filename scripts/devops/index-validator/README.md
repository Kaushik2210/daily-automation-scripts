# index-validator

## Purpose
Check that a repository's three records of its scripts tell the same story: the checklist in
`PLAN.md`, the script folders on disk, and the table in the README. It catches the small slips that
build up over hundreds of commits, like a ticked box with no script, a folder with no tests, or a
README row that was never added.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
python index_validator.py                      # check the repository in the current folder
python index_validator.py --root ~/code/my-repo
python index_validator.py --ignore no-tests --ignore orphan
python index_validator.py --format json        # for other programs
python index_validator.py --codes              # explain every kind of problem
```

It expects the layout this repository uses: a `PLAN.md` with `## Day NN - Title` headings and lines
like `- [x] 03. folder-organizer - Sort files into subfolders (files)`, scripts in
`scripts/<category>/<name>/<name_with_underscores>.py`, and a README table between
`<!-- INDEX:START -->` and `<!-- INDEX:END -->` with a `**Progress: N/M done**` line. A script
counts as finished when its `.py` file exists.

What it reports (each line starts with a short code):

| Code | Meaning |
| --- | --- |
| `plan-format`, `plan-duplicate`, `plan-numbering` | a malformed plan line, a name planned twice, numbers that aren't 01, 02, 03 ... in a day |
| `checkbox` | a tick that doesn't match whether the script exists |
| `no-readme`, `no-tests`, `no-requirements` | a finished script missing its README, a `test_*.py` file, or a `requirements.txt` although it imports an add-on package (imports guarded by `except ImportError` or `suppress(ImportError)` count as optional) |
| `orphan` | a script folder the plan doesn't list, or lists under another category |
| `index-markers`, `index-progress` | the README has no INDEX markers, or its progress count is wrong |
| `index-missing`, `index-stale`, `index-duplicate`, `index-link` | a finished script without a row, a row for something unfinished or unplanned, a script listed twice, a row linking to the wrong folder |

- `--ignore CODE` (repeatable) turns off a kind of check.
- Exit codes: 0 everything agrees, 1 problems found, 2 the repository couldn't be read.
- Most index problems are fixed by running the repository's `tools/update_index.py`.

## Example
`--root mini-repo`

```
checkbox         text/line-deduper: line_deduper.py exists but PLAN.md line 5 isn't ticked
no-tests         text/line-deduper: there is no test_*.py file
no-readme        files/file-sorter: README.md is missing
checkbox         devops/health-poller: health_poller.py exists but PLAN.md line 10 isn't ticked
orphan           files/old-tool: not listed in PLAN.md (or listed under a different category)
index-progress   README.md: says 5/5 but 4/5 scripts are finished
index-stale      README.md:12: 'csv-merger' is listed but isn't finished

7 problem(s) found.
```

## Notes
- It only reads files. Run it before a release, or in CI to stop the records drifting apart.
- It looks at imports with Python's own parser and doesn't run any of the scripts.
- Package names are taken from the import name, so a package whose pip name differs (`yaml` is
  `PyYAML`) is only checked for having a `requirements.txt`, not for the right name inside it.

# dashboard-cli

## Purpose
A one-screen dashboard for your terminal: how full your disks are, how your task list stands, and
whether your git repositories have changes you haven't committed or pushed. Anything that needs
attention is flagged, and the exit code tells a script whether it did.

## Install
No dependencies beyond Python 3.11+ (and `git` if you use `--repo`).

## Usage
```
python dashboard_cli.py                                    # the disk holding this folder
python dashboard_cli.py --disk / --disk ~/Backups --tasks todo.md --repo ~/code/app --repo ~/code/site
python dashboard_cli.py --disk . --watch 5                 # refresh every 5 seconds (Ctrl+C to stop)
python dashboard_cli.py --disk . --warn 70 --crit 85 --color never
```

- **Disk:** a bar and the percentage used for each `--disk PATH`. Yellow from `--warn` (default 80%),
  red and marked FULL from `--crit` (default 90%).
- **Tasks:** `--tasks FILE` is a markdown checklist such as `- [ ] Pay rent due 2026-12-01`. It shows
  the open and done counts, and how many are overdue or due today.
- **Repositories:** for each `--repo DIR`, the branch and a summary like `2 changed, 1 untracked, 2 to
  push, 1 to pull`, or `clean`. A merge conflict is flagged red. `--git-status-file` reads a saved
  `git status --porcelain -b` instead (handy on a machine without git).
- **`--disk-usage Data=420G/500G`** shows a disk you describe yourself, for testing or for drives the
  computer can't measure.
- `--date` treats another day as today. `--color` is `auto` (colours only in a terminal), `always` or
  `never`. `--width` sets the minimum width; the boxes grow if a line needs more room.
- **Exit codes:** 0 when everything is fine, 1 when a disk is past `--crit`, a task is overdue or a
  repository has a conflict, 2 for a problem with the options or files.

## Example
`--disk-usage System=412G/476G --disk-usage Photos=475G/476G --tasks digest-tasks.md --git-status-file status-app.txt --git-status-file status-site.txt --git-status-file status-api.txt --date 2026-11-30`

```
Dashboard - Monday 30 November 2026
===================================
+- Disk ----------------------------------------------------------------------+
| System         [#######################...]  87%  412.0 GB / 476.0 GB  low  |
| Photos         [#########################] 100%  475.0 GB / 476.0 GB  FULL  |
+-----------------------------------------------------------------------------+
+- Tasks ---------------------------------------------------------------------+
| 6 open, 1 done                                                              |
| 1 overdue                                                                   |
| 1 due today                                                                 |
+-----------------------------------------------------------------------------+
+- Repositories --------------------------------------------------------------+
| status-app           main               2 changed, 1 untracked, 2 to push   |
| status-site          main               clean                               |
| status-api           feature/login      1 conflict(s), 1 changed, 1 to pull |
+-----------------------------------------------------------------------------+
Needs attention
```

## Notes
- It only reads: disk sizes, your task file and `git status`. Nothing is changed.
- A repository's "to push" and "to pull" counts come from what git last knew about the remote; run
  `git fetch` first for fresh numbers.
- Sizes use powers of 1024, so a "500 GB" disk may be shown a little smaller.

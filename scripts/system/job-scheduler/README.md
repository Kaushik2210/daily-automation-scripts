# job-scheduler

## Purpose
Run your own commands on a schedule from one small JSON file, without setting up cron or Task
Scheduler entries for each one. See what is going to run and when, then let it run what's due.
Nothing runs unless you add `--apply`.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
python job_scheduler.py schedule.json                      # check the config and list the jobs
python job_scheduler.py schedule.json --simulate --from "2026-11-30 00:00"
python job_scheduler.py schedule.json --run-due --state jobs-state.json          # preview
python job_scheduler.py schedule.json --run-due --state jobs-state.json --apply  # really run
python job_scheduler.py schedule.json --loop 60 --state jobs-state.json --apply  # keep running
```

The config:
```json
{"jobs": [
  {"name": "backup", "command": "python backup.py --apply", "at": "02:30"},
  {"name": "health-check", "command": "python check.py urls.txt", "every": "6h"},
  {"name": "weekly-report", "command": "python report.py", "at": "09:00",
   "days": ["mon"], "timeout": 600}
]}
```

- Each job has a `name`, a `command` and exactly one of `every` (`30s`, `15m`, `2h`, `1d`) or `at`
  (`HH:MM`, 24-hour, optionally limited to `days` such as `["mon", "fri"]`). `timeout` is in
  seconds (default 300).
- **Commands** are split into words like a shell would but run directly, with no shell, so pipes and
  `&&` don't work: put those in a small script and run that.
- **`--simulate`** lists the runs between `--from` and `--until` (default: the next 24 hours) and
  runs nothing. The end time is included.
- **`--run-due`** checks which jobs are due at the moment. With `--apply` it runs them and records the
  time in `--state`. An `every` job runs when its interval has passed since the last run; an `at`
  job runs once for the most recent slot it missed (looking back a week), so a computer that was off
  at 02:30 catches up when it wakes.
- Call `--run-due --apply` from cron or Task Scheduler every minute, or use `--loop SECONDS` to
  keep it running yourself. `--now "2026-11-30 10:00"` pretends it is another time, for testing.
- Exit codes: 0 fine, 1 some job failed, 2 a problem with the config or options.

## Example
`schedule.json --simulate --from "2026-11-30 00:00" --until "2026-12-01 00:00"`

```
Schedule from 2026-11-30 00:00 to 2026-12-01 00:00:
  2026-11-30 00:00 mon  health-check
  2026-11-30 02:30 mon  backup
  2026-11-30 06:00 mon  health-check
  2026-11-30 09:00 mon  weekly-report
  2026-11-30 12:00 mon  health-check
  2026-11-30 18:00 mon  health-check
  2026-12-01 00:00 tue  health-check
7 run(s) from 3 job(s).
```

## Notes
- Times are your computer's local time and are not adjusted for daylight saving.
- A failed or timed-out job is recorded as run, so it isn't retried every minute; the failure
  shows in the output and the exit code.
- The state file is plain JSON and is only written with `--apply`.

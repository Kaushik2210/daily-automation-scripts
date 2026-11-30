# job-queue

## Purpose
A small job queue that lives in a folder. Put command lines in the queue, run a worker whenever you
like, and failed jobs are retried after a growing delay until they succeed or run out of tries.
There is no server or database: each job is one JSON file you can read, move or delete by hand.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
python job_queue.py queue/ --add "python resize.py photo1.jpg" --apply      # queue a job
python job_queue.py queue/ --add "python resize.py photo2.jpg" --retries 4 --delay 10 --apply
python job_queue.py queue/                       # show the queue
python job_queue.py queue/ --work                # preview what a worker would run
python job_queue.py queue/ --work --apply        # run every job that is ready
python job_queue.py queue/ --retry-failed all --apply
python job_queue.py queue/ --recover --apply     # unstick jobs a stopped worker left behind
python job_queue.py queue/ --purge-done --apply  # delete finished job files
```

- **Folders:** `pending/`, `running/`, `done/` and `failed/` inside the queue folder, created when
  needed. A job file holds the command, how many times it was tried, when to try next and a history of
  every attempt.
- **Retries:** `--retries N` (default 2) tries after the first one, with the first wait set by
  `--delay` seconds (default 30), doubling each time: 30s, 60s, 120s. When the retries are used up
  the job moves to `failed/` and `--work` exits with 1.
- **Running jobs:** commands are split into words and started directly, with no shell, so `&&` and pipes
  need a small script. `--timeout` (default 300 seconds) stops a job that hangs, and counts it as a
  failure. A worker moves a job into `running/` before starting it, so two workers don't take the
  same job. If a worker is killed, `--recover` puts its job back in `pending/`.
- **Nothing changes without `--apply`:** adding, working, requeueing, recovering and purging all show
  what they would do first. `--max-jobs` limits how many jobs one `--work` runs.
- `--now "2026-11-30 10:00:00"` pretends it is another time, which is handy for trying out retries.

## Example
`queue --add "python resize.py photo1.jpg" --retries 3 --delay 10 --now "2026-11-30 10:00:00"`

```
Would queue 20261130-100000-001: python resize.py photo1.jpg (up to 3 retries, first retry after 10s)
Dry run: nothing was written. Add --apply to queue it.
```

## Notes
- Commands run with your permissions, so only queue things you trust.
- It is meant for one machine and a handful of workers; for more than that use a real queue.
- A job's output isn't kept, only the last line of it in the history.

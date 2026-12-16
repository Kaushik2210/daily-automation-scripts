# daily-digest

## Purpose
One short page for the start of your day: the weather, what changed in your git repositories, which
tasks are overdue or due today, and the newest items from the feeds you follow. Every part is
optional, and a part that can't be read is noted on the page while the rest still appears.

## Install
No dependencies beyond Python 3.11+ (and `git` if you use `--repo`).

## Usage
```
python daily_digest.py --tasks todo.md --feed https://example.com/feed.xml
python daily_digest.py --lat 51.5 --lon -0.12 --repo ~/code/app --repo ~/code/site --tasks todo.md
python daily_digest.py --weather-file forecast.json --git-log-file log.txt --feed blog.xml -o digest.md
```

- **Weather:** `--lat` and `--lon` fetch a three-day forecast from the free Open-Meteo service (no
  account needed). Or give `--weather-file` with a forecast you saved from it.
- **Git:** `--repo DIR` (repeatable) lists the commits from the last 24 hours (`--since "3 days ago"`
  to change that), up to five per repository. Or give `--git-log-file` with a saved log made by
  `git log --pretty=format:'%h|%an|%ad|%s' --date=short`.
- **Tasks:** `--tasks` reads a markdown checklist: `- [ ] Pay rent due 2026-12-01`. It shows the
  open and done counts, then the overdue, due-today and due-within-three-days tasks, and a few with
  no date. `@2026-12-01` works as well as `due 2026-12-01`.
- **Feeds:** `--feed` takes RSS or Atom, as a file or an `http(s)` address, repeatable; the newest
  `--feed-items` (default 3) of each are shown as links.
- `--date 2026-11-30` treats another day as today. `-o FILE` writes the digest to a file instead of
  printing it, and refuses to overwrite one without `--force`.
- Run it from a morning cron job or Task Scheduler entry, or pipe it into your notes.

## Example
`--weather-file digest-weather.json --git-log-file digest-git-log.txt --tasks digest-tasks.md --feed feed.xml --date 2026-11-30`

```
# Daily digest - Monday 30 November 2026

## Weather
- **Today:** overcast, 5° to 11°C
- **Tue 01 Dec:** light rain, 5° to 10°C, 6.4 mm of rain
- **Wed 02 Dec:** clear sky, 3° to 12°C

## Git activity
- **digest-git-log:** 7 commit(s)
  - `c12902b` script-launcher: browse and run the scripts from one place (Kaushik, 2026-11-30)
  - `fe2b0aa` job-scheduler: run commands on a schedule from a JSON config (Kaushik, 2026-11-30)
  - `fdc051e` config-manager: read and change shared settings (Kaushik, 2026-11-29)
  - `248a95a` plugin-loader: list plugins safely and run one (Kaushik, 2026-11-29)
  - `a8c42a0` job-queue: retry failing jobs with growing delays (Kaushik, 2026-11-29)
  - ...and 2 more

## Tasks
- 6 open, 1 done
  - **Overdue:** Send the invoice to Acme (2026-11-27)
  - **Due today:** Book the dentist (2026-11-30)
  - **Due soon:** Prepare the Friday demo (2026-12-02)
  - Read the security report
  - Tidy the shared drive

## Reading
- **ACME Blog**
  - [Launching widgets 2.0](https://example.com/blog/widgets-2)
  - [How we test our widgets](https://example.com/blog/testing)
  - [Holiday opening hours](https://example.com/blog/holidays)
```

## Notes
- Only the weather lookup and feed addresses use the internet; everything else is read from your
  computer. Nothing is sent about you except the coordinates you give for the forecast.
- Feeds that declare a DOCTYPE or entities are refused, which protects against a known kind of
  malicious XML.
- Times in feeds are used only to put the newest first; they are not shown.

# uptime-monitor

## Purpose
Keep an eye on your websites and APIs over time: check them on a schedule, log every result to a
CSV, and report each URL's uptime percentage, average and slowest response times, and every outage
with when it started, when it ended and how long it lasted.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
# watch: 60 rounds, one a minute, logging everything
python uptime_monitor.py https://example.com/health https://api.example.com/ping \
    --rounds 60 --every 60 --log uptime.csv

# report on a log you built up (a cron job running the command above works well)
python uptime_monitor.py --report uptime.csv
python uptime_monitor.py --report uptime.csv --since 24h
python uptime_monitor.py --report uptime.csv --since 7d --min-uptime 99.9
```

- While watching, each check prints one line, and a change of state is marked `<- DOWN` or
  `<- RECOVERED` so you can spot it at a glance. Ctrl+C stops it and still prints the summary.
- `--expect` sets what counts as "up": `2xx` (default), `200`, `3xx`, and so on. Timeouts and
  connection errors count as down.
- `--log` appends to a CSV with the columns `time,url,status,ms,ok,error`. They are the same columns
  `health-check-poller` writes, so the two tools can share a log.
- `--since` limits a report to the last `30m`, `24h` or `7d` before the newest entry in the log, or
  to anything after a date.
- `--min-uptime 99.9` makes the exit code 1 if any URL falls below that percentage.

## Example
`--report uptime-log.csv --min-uptime 99`

```
https://example.com/health
  100.00% up   144 checks, 0 failed   avg 137 ms, p95 123 ms   2026-11-26 08:00 to 2026-11-27 19:45
  no outages
https://api.example.com/ping
  95.83% up   144 checks, 6 failed   avg 200 ms, p95 179 ms   2026-11-26 08:00 to 2026-11-27 19:45
  outage 2026-11-26 18:00 to 19:30  (1h 30m, 6 failed check(s))
https://shop.example.com/
  97.92% up   144 checks, 3 failed   avg 369 ms, p95 298 ms   2026-11-26 08:00 to 2026-11-27 19:45
  outage 2026-11-27 06:30 to 07:00  (30m 0s, 2 failed check(s))
  outage 2026-11-27 14:00 to 14:15  (15m 0s, 1 failed check(s))
https://api.example.com/ping is below the 99% target.
https://shop.example.com/ is below the 99% target.
```

## Notes
- Uptime is the share of checks that succeeded, so a check every minute resolves outages to about a
  minute. A shorter interval gives finer figures.
- An outage's length is the time from its first failed check to the first success afterwards, which
  can overstate it by up to one interval.
- Latency figures use successful checks only, so a timeout doesn't hide a slowdown.
- The browser demo reads a saved log; it can't make requests.

# ci-status-dashboard

## Purpose
See the state of CI for many GitHub repositories in one table: which latest runs passed, which
failed, which are still running and which haven't run in months. The broken ones are listed first.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
python ci_status_dashboard.py octo/api-server octo/web-app octo/data-tools
python ci_status_dashboard.py octo/api-server octo/web-app --branch main --links
python ci_status_dashboard.py $(cat repos.txt) --format markdown
python ci_status_dashboard.py octo/api-server --fail-on not-pass       # also fail on running or stale
python ci_status_dashboard.py --from-json saved-runs.json
```

Each row shows the newest GitHub Actions run of the repository (on one branch with `--branch`):

| Result | Meaning |
|---|---|
| `FAIL` | the run failed, timed out or needs action |
| `ERROR` | the repository couldn't be read (not found, no access, rate limited, offline) |
| `RUNNING` | a run is queued or in progress |
| `CANCELLED` | cancelled, skipped or neutral |
| `STALE` | the last run is older than `--stale-days` (90) |
| `NO RUNS` | the repository has no workflow runs |
| `PASS` | the latest run succeeded |

- Set `GITHUB_TOKEN` (or `GH_TOKEN`) for private repositories and a higher rate limit. The token is
  sent only to the GitHub API host. `GITHUB_API_URL` points at GitHub Enterprise.
- The exit code is 1 if anything is `FAIL` or `ERROR`; `--fail-on not-pass` makes everything except
  `PASS` count.
- Repositories are checked a few at a time (`--jobs`, default 6).
- `--from-json FILE` reads saved results shaped like `{"repos": {"owner/name": [<run>, ...]}}`.

## Example
`--from-json gh-actions-runs.json --now 2026-11-28T12:00:00Z --links`

```
REPOSITORY             RESULT    WORKFLOW       BRANCH     WHEN
octo-demo/web-app      FAIL      CI             main       1d ago  https://github.com/octo-demo/web-app/actions/runs/288
octo-demo/data-tools   RUNNING   Tests          main       12m ago  https://github.com/octo-demo/data-tools/actions/runs/97
octo-demo/forked-docs  CANCELLED Build          main       2d ago  https://github.com/octo-demo/forked-docs/actions/runs/52
octo-demo/old-lib      STALE     CI             main       190d ago  (last run 190 days ago (success))  https://github.com/octo-demo/old-lib/actions/runs/15
octo-demo/dotfiles     NO RUNS                             -
octo-demo/api-server   PASS      CI             main       3h ago  https://github.com/octo-demo/api-server/actions/runs/412

1 fail, 1 running, 1 cancelled, 1 stale, 1 no runs, 1 pass
```

## Notes
- It shows the latest run overall, which may be a different workflow from the one you care about;
  use `--branch` to narrow it down.
- It only reads from GitHub. It never re-runs or cancels anything.
- The saved example uses invented repositories.

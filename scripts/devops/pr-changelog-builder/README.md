# pr-changelog-builder

## Purpose
Write release notes from the pull requests that were merged since the last release. PRs are grouped
by their labels (breaking changes first), titles are tidied, and each line links to the PR and names
its author, with a contributors list at the end.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
python pr_changelog_builder.py --repo octo/api-server --since v1.3.0 --title v1.4.0
python pr_changelog_builder.py --repo octo/api-server --since 2026-11-01 --until 2026-11-30
python pr_changelog_builder.py --repo octo/api-server --since v1.3.0 --no-bots --exclude-label skip-changelog
python pr_changelog_builder.py --repo octo/api-server --since v1.3.0 --output notes.md
python pr_changelog_builder.py --from-json merged-prs.json --since 2026-11-16 --format json
```

- `--since` is a date or a **tag, branch or commit**: for a tag it uses that commit's date, so
  `--since v1.3.0` means "everything merged after v1.3.0". `--until` includes the whole day.
- Set `GITHUB_TOKEN` (or `GH_TOKEN`) for private repositories and a higher rate limit. The token is
  only sent to the GitHub API host. `GITHUB_API_URL` points at GitHub Enterprise.
- Sections, in order: Breaking changes, Security, Features, Bug fixes, Performance, Documentation,
  Dependencies, Maintenance, and Other changes for PRs with none of the usual labels
  (`breaking`, `security`, `feature`/`enhancement`, `bug`/`fix`, `performance`, `documentation`,
  `dependencies`, `chore`/`ci`/`refactor`...). A PR with several labels is listed once, under the
  first matching section.
- Titles like `feat: add search` or `fix(api): handle nulls` lose their prefix and start with a
  capital letter, since the section already says what kind of change it is.
- `--exclude-label NAME` drops PRs with that label (for example `skip-changelog`), and `--no-bots`
  drops PRs opened by bots such as Dependabot. PRs that were closed without merging never appear.
- `--output` writes a new file and refuses to overwrite one unless you add `--force`.

## Example
`--from-json gh-merged-prs.json --since 2026-11-16 --until 2026-11-24 --title v1.4.0 --no-bots`

```
## v1.4.0 (2026-11-16 to 2026-11-24)

### Breaking changes

- Rename the /v1/items route ([#238](https://github.com/octo-demo/api-server/pull/238)) by @tom

### Security

- Handle timeouts from the payment provider ([#230](https://github.com/octo-demo/api-server/pull/230)) by @tom

### Features

- Add cursor pagination to /users ([#241](https://github.com/octo-demo/api-server/pull/241)) by @mira

### Bug fixes

- Fix crash when the cart is empty ([#239](https://github.com/octo-demo/api-server/pull/239)) by @sam

### Performance

- Speed up the search query ([#233](https://github.com/octo-demo/api-server/pull/233)) by @sam

### Documentation

- Document the rate limits ([#235](https://github.com/octo-demo/api-server/pull/235)) by @lee

### Maintenance

- Tidy the CI workflow ([#231](https://github.com/octo-demo/api-server/pull/231)) by @mira

### Other changes

- Add dark mode to the dashboard ([#228](https://github.com/octo-demo/api-server/pull/228)) by @lee

### Contributors

@lee, @mira, @sam, @tom
```

## Notes
- It reads the most recently updated closed PRs (up to 1000), which covers any normal release.
- Release notes are only as good as the PR titles and labels; a quick read before publishing is
  worth it.
- The saved example uses invented pull requests.

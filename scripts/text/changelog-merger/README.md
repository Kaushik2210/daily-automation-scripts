# changelog-merger

## Purpose
Merge several "Keep a Changelog" files into one. Useful when a project is made of several parts
(an API, a web app, a command line tool), each with its own CHANGELOG, and you want a single set of
release notes. Releases with the same version are combined, sections such as Added and Fixed are
merged, an entry that appears in more than one file is listed once, and every entry says where it
came from.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
python changelog_merger.py changelog-api.md changelog-web.md changelog-cli.md
python changelog_merger.py api/CHANGELOG.md web/CHANGELOG.md --labels api,web -o CHANGELOG.md
python changelog_merger.py a.md b.md --since 1.4.0 --no-unreleased
python changelog_merger.py a.md b.md --no-labels --title "Release notes" --format json
```

- **Reads** both heading styles, `## [1.4.0] - 2026-11-20` and `## 1.4.0 (2026-11-20)`, bullets
  with `-` or `*`, a `v` before the version, and entries that wrap onto a second line.
- **Order:** newest version first, with Unreleased on top (so `1.10.0` correctly comes after
  `1.9.0`). Sections follow Added, Changed, Deprecated, Removed, Fixed, Security, then any others.
- **Labels:** each entry ends with the files it came from, such as `(api, web)`. The label is the
  part of the file name after `changelog-`; set your own with `--labels a,b,c` (in the same order
  as the files) or turn them off with `--no-labels`. With a single file there are none.
- **Same entry twice:** entries that match once capital letters and punctuation are ignored count
  as one. Entries that merely look alike stay separate, so nothing is lost.
- **Dates:** if the files give different dates for one version, the latest is used and a note
  is printed on the screen.
- `--since VERSION` drops older releases, `--no-unreleased` drops the Unreleased part.
- `-o FILE` writes the result to a file, but not over an existing one unless you add `--force`.

## Example
`changelog-api.md changelog-web.md changelog-cli.md`

```
# Changelog

## [Unreleased]

### Added
- Rate limit headers on every response (api)

## [1.4.0] - 2026-11-21

### Added
- Cursor pagination for `/users` (api)
- `GET /health` endpoint (api)
- Dark mode (web)
- Cursor pagination for `/users` in the user list (web)
- `--json` output for every command (cli)
- Shell completion for bash and zsh (cli)

### Deprecated
- The `--legacy` flag (cli)

### Fixed
- Crash when the cart is empty (api, web)
- Layout shift on the pricing page (web)

## [1.3.1] - 2026-11-02

### Fixed
- Wrong exit code on timeout (cli)

## [1.3.0] - 2026-10-30

### Changed
- Responses are now gzip compressed (api)

### Security
- Reject tokens signed with `alg: none` (api)

## [1.2.0] - 2026-10-15

### Added
- Pricing page (web)
```

## Notes
- Only the version and section headings and the bullets under them are read. Introductory text and
  the link list at the bottom of a changelog are left out of the merged file.
- The input files are never changed.
- Version numbers are ordered by their numbers; a pre-release like `1.0.0-rc1` sorts before `1.0.0`.

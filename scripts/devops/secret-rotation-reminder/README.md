# secret-rotation-reminder

## Purpose
Keep track of when each API key, password, token and certificate was last rotated, and flag the
ones that are overdue or due soon. It works from an inventory of **names, owners and dates**: the
secrets themselves never go in the file.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
python secret_rotation_reminder.py secrets.csv
python secret_rotation_reminder.py secrets.csv --warn-days 30
python secret_rotation_reminder.py secrets.csv --by-owner --format markdown     # for a ticket or chat
python secret_rotation_reminder.py secrets.csv --owner platform
python secret_rotation_reminder.py secrets.json --format json
python secret_rotation_reminder.py secrets.csv --fail-on none        # report only, never fail
```

The inventory is a CSV (or a JSON list) with these columns:

| Column | Meaning |
|---|---|
| `name` | what the secret is called, such as `stripe-api-key` |
| `owner` | the person or team who rotates it |
| `type` | api key, password, token, certificate... (optional) |
| `last_rotated` | `YYYY-MM-DD`; leave it blank or write `not-recorded` if nobody knows |
| `rotate_every_days` | the rotation window; blank uses `--default-days` (90) |

- Each secret is **overdue**, **due soon** (within `--warn-days`, default 14), **ok**, or **unknown**
  when there is no usable date. Unknown is shown rather than hidden, since a secret nobody has
  rotated is a risk too.
- The most urgent ones come first. `--fail-on` (default `overdue`) sets when the exit code is 1:
  `overdue`, `unknown` (those or worse) or `soon`.
- **Safety check:** if the file has a column named `value`, `secret`, `password`, `token`, `key`,
  `api_key` or `private_key`, the tool refuses to run, because that looks like the secrets
  themselves. Keep those in a password manager or secrets service.
- `--today 2026-11-28` pretends it is another day, useful for planning ahead.

## Example
`secrets-inventory.csv --today 2026-11-28`

```
OVERDUE  ssh-deploy-key       overdue by 91 day(s)  (last 2026-03-02, every 180d)
  OVERDUE  stripe-api-key       overdue by 90 day(s)  (last 2026-06-01, every 90d)
  OVERDUE  github-deploy-token  overdue by 4 day(s)  (last 2026-10-25, every 30d)
  UNKNOWN  analytics-token      no rotation date recorded
  SOON     tls-private-key      due in 3 day(s)  (last 2025-12-01, every 365d)
  OK       database-password    due in 21 day(s)  (last 2026-09-20, every 90d)
  OK       jwt-signing-key      due in 72 day(s)  (last 2026-11-10, every 90d)
  OK       sendgrid-api-key     due in 75 day(s)  (last 2026-08-15, every 180d)

3 overdue, 1 with no usable date, 1 due within 14 days, 3 fine (as of 2026-11-28).
```

## Notes
- Rotation windows are your policy. Common starting points are 30 days for tokens, 90 for passwords
  and API keys, and a year for certificates.
- Run it weekly from a scheduler and send the markdown report to the owners.
- The sample inventory is invented.

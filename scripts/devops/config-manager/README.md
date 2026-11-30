# config-manager

## Purpose
Keep the settings your scripts share (mail server, report format, folders) in one JSON file, and
read or change them from the command line without hand-editing JSON. It hides passwords when
listing, shows exactly what a change will do before it does it, checks changes against a schema,
and keeps a backup of the file it replaces.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
python config_manager.py settings.json                          # list everything
python config_manager.py settings.json --get smtp.host
python config_manager.py settings.json --set smtp.port=2525 --set debug=true      # preview
python config_manager.py settings.json --set smtp.port=2525 --apply               # write it
python config_manager.py settings.json --unset report.keep_days --apply
python config_manager.py settings.json --schema schema.json --set report.format=html --apply
python config_manager.py settings.json --env-prefix APP        # let APP_SMTP_HOST override
```

- **Keys** are paths with dots: `smtp.host` is `host` inside the `smtp` group. Setting a key creates
  its groups; removing the last key of a group removes the group.
- **Values** are read as JSON when they can be, so `587` is a number, `true` a boolean,
  `'["a","b"]'` a list, and anything else (`mail.example.com`) plain text.
- **Secrets:** keys ending in password, secret, token, api_key or credential show as `********` in
  lists, previews and `--get`. `--show-secrets` shows them.
- **Changes** are only written with `--apply`; without it you get a preview of each add, change and
  removal. When it replaces an existing file the old one is copied to `settings.json.bak`.
- **Schema** (`--schema FILE`) is a JSON object of rules per key: `type` (str, int, float, bool, list,
  dict), `required`, `choices`, `min`, `max` and `pattern`. A change that would break the schema is
  refused and nothing is written. Without changes it just reports problems in the current file.
- **`--env-prefix APP`** shows the effective settings with environment variables such as
  `APP_SMTP_PORT` taking priority, and marks which values came from the environment. It never writes
  them into the file.
- Exit codes: 0 fine, 1 key not found or schema problems, 2 unreadable files or bad options.

## Example
`settings.json --schema settings-schema.json`

```
api_token = "********"
debug = false
report.format = "markdown"
report.keep_days = 30
smtp.host = "mail.example.com"
smtp.password = "********"
smtp.port = 587
smtp.user = "bot"
```

## Notes
- The file must hold a JSON object at the top level. Comments are not allowed in JSON, so keep notes
  in a separate README.
- Writing re-formats the file with two-space indentation.
- Don't commit a settings file with real passwords; use `--env-prefix` or keep it out of git.

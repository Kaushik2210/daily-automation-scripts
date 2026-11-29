# config-drift-detector

## Purpose
Find the differences between the config files of your environments (dev, staging, production)
before they cause an outage: a setting that exists in one environment but was never added to
another, or a value that quietly differs. Secrets are masked in the report.

## Install
```
pip install -r requirements.txt
```
It needs PyYAML (for YAML files) and Python 3.11+.

## Usage
```
python config_drift_detector.py dev.env staging.env prod.env
python config_drift_detector.py dev.env staging.env prod.env --labels dev staging prod
python config_drift_detector.py config.dev.yaml config.prod.yaml --ignore "db.host" --ignore "APP_ENV"
python config_drift_detector.py a.env b.json --format json
python config_drift_detector.py dev.env prod.env --exit-zero            # report only
```

- Supported files: `.env` (including `export KEY=value`, quotes and `#` comments), `.json`, `.yaml` /
  `.yml` and `.ini` / `.cfg`. You can mix formats: nested JSON and YAML become dotted keys such as
  `db.host`, and values are compared as text, so `80` and `"80"` match.
- The report has three parts. **Missing** lists keys that some environments lack. **Different** lists
  keys whose values disagree. **Ignored** lists differences you said are expected.
- `--ignore PATTERN` (repeatable, wildcards allowed) is for things that *should* differ, such as
  `APP_ENV`, hostnames or `DB_*`. Ignored keys never cause a failing exit code.
- Values of keys that look secret (`PASSWORD`, `TOKEN`, `SECRET`, `API_KEY`, `DSN`...) show as `***`,
  and passwords inside URLs such as `postgres://app:***@db/shop` are hidden too. `--show-secrets`
  prints them.
- The exit code is 1 when there is drift, so it works as a CI check; `--exit-zero` turns that off.

## Example
`app-dev.env app-staging.env app-prod.env --labels dev staging prod --ignore APP_ENV --ignore LOG_LEVEL`

```
Compared 3 environments (dev, staging, prod): 7 drifting key(s), 2 ignored, 0 identical.

MISSING FROM SOME ENVIRONMENTS (a dash means the key is absent) (3)
                        dev   staging  prod
  DEBUG                 -     -        true
  FEATURE_NEW_CHECKOUT  true  true     -
  SENTRY_DSN            -     ***      ***

DIFFERENT VALUES (4)
                  dev                             staging                         prod
  CACHE_TTL       60                              300                             300
  DATABASE_URL    postgres://dev:***@localhost:~  postgres://app:***@db-staging~  postgres://app:***@db-prod:54~
  MAX_UPLOAD_MB   10                              10                              25
  STRIPE_API_KEY  ***                             ***                             ***  (secret values differ)

DIFFERENCES YOU CHOSE TO IGNORE (2)
             dev          staging  prod
  APP_ENV    development  staging  production
  LOG_LEVEL  debug        info     warning
```

## Notes
- It compares config *files*. It can't see values that are set another way (a secrets manager,
  environment variables on the server).
- Even masked, reports show which keys exist, so share them with the same care as the config.
- The sample files are invented.

# compose-validator

## Purpose
Check a `docker-compose.yml` for the mistakes that cause confusing failures later, and for settings
that quietly weaken security. It points to the line or service and suggests the fix.

## Install
```
pip install -r requirements.txt
```
It needs PyYAML and Python 3.11+. It doesn't need Docker.

## Usage
```
python compose_validator.py                         # checks ./docker-compose.yml
python compose_validator.py deploy/compose.prod.yml
python compose_validator.py docker-compose.yml --check-files    # also check env_file paths exist
python compose_validator.py docker-compose.yml --strict         # warnings fail too
python compose_validator.py docker-compose.yml --format json
```

Exit code 1 means there is at least one **error** (or a warning with `--strict`), so it fits a CI
check or a pre-commit hook.

**Errors** (things that will break or conflict): a service with neither `image` nor `build`; a
`depends_on` that names a missing service; volumes or networks a service uses but the file never
declares; two services publishing the same host port (ranges are expanded, so `9000-9002` clashes
with `9002`); duplicate `container_name`; invalid YAML.

**Warnings** (risky or sloppy): images with no tag or `:latest`; unquoted ports like `22:22` that
YAML may read as a base-60 number; `privileged`, `network_mode: host`, `pid: host`, broad
capabilities, the Docker socket mounted into a container; passwords, tokens and keys written
directly in `environment`; databases (MySQL, PostgreSQL, Redis, MongoDB and others) published on
every network interface.

**Suggestions:** the obsolete `version:` key, no restart policy, no healthcheck on a service others
wait for, `links:`, and volumes or networks that nothing uses.

## Example
`compose-broken.yml`

```
compose-broken.yml: 5 error(s), 9 warning(s), 6 suggestion(s)

[ERROR] api: uses the network 'frontend', which isn't declared under top-level networks:
    fix: add 'frontend:' under networks:

[ERROR] api & db: all publish host port 5432/tcp
    fix: give each service its own host port

[ERROR] api & db: share the container_name 'shop'
    fix: container names must be unique

[ERROR] web: depends_on 'cache', which isn't a service
    fix: check the spelling or add the service

[ERROR] web: uses the volume 'webdata', which isn't declared under top-level volumes:
    fix: add 'webdata:' under volumes:

[WARNING] line 7: '22:22' is unquoted and YAML may read it as a base-60 number
    fix: quote it: "22:22"

[WARNING] api: DB_PASSWORD has a secret written into the file
    fix: use ${VARIABLE} with an .env file, or Docker secrets

[WARNING] api: image 'api:latest' isn't pinned to a version
    fix: pin an exact tag, for example api:<version>

[WARNING] api: publishes PostgreSQL (port 5432) on every network interface
    fix: bind it to localhost: "127.0.0.1:5432:5432"

[WARNING] db: publishes PostgreSQL (port 5432) on every network interface
    fix: bind it to localhost: "127.0.0.1:5432:5432"

[WARNING] web: image 'nginx' isn't pinned to a version
    fix: pin an exact tag, for example nginx:<version>

[WARNING] web: mounts the Docker socket, which gives the container control of the host
    fix: avoid it, or use a socket proxy

[WARNING] web: runs privileged, with almost full access to the host
    fix: drop privileged and add only the capabilities you need

[WARNING] worker: uses the host network, bypassing network isolation
    fix: publish the ports you need instead

[INFO] the version: key is obsolete
    fix: remove it

[INFO] volume 'logs' is declared but no service uses it

[INFO] api: no restart policy
    fix: add restart: unless-stopped

[INFO] api: other services wait for it but it has no healthcheck
    fix: add a healthcheck and use condition: service_healthy

[INFO] db: no restart policy
    fix: add restart: unless-stopped

[INFO] web: no restart policy
    fix: add restart: unless-stopped
```

## Notes
- A `${VARIABLE}` reference is treated as fine; only literal secret values are flagged.
- It reads the file as written. It doesn't merge `extends`, profiles or multiple `-f` files.
- Docker's own `docker compose config` is the final authority on validity; this tool adds checks
  for risky choices that Docker accepts without complaint.

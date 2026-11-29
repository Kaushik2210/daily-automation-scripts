"""Validate a docker-compose file and point out common mistakes and risky settings."""
import argparse
import json
import re
import sys
from pathlib import Path

import yaml

SECRET_NAME = re.compile(r"(PASSWORD|PASSWD|SECRET|TOKEN|API_?KEY|PRIVATE_?KEY|CREDENTIAL)",
                         re.IGNORECASE)
DATABASE_PORTS = {3306: "MySQL", 5432: "PostgreSQL", 6379: "Redis", 27017: "MongoDB",
                  9200: "Elasticsearch", 11211: "Memcached", 5672: "RabbitMQ", 1433: "SQL Server"}
BASE60 = re.compile(r"^\s*-\s+(\d{1,2}):(\d{1,2})\s*$")
ORDER = {"error": 0, "warning": 1, "info": 2}


def issue(level, service, message, fix=""):
    return {"level": level, "service": service, "message": message, "fix": fix}


def as_list(value):
    """environment and depends_on may be a list or a mapping; return a plain list of names."""
    if isinstance(value, dict):
        return list(value)
    return list(value or [])


def parse_port(item):
    """[(host_ip, host_port, protocol)] that a ports entry publishes; [] if it publishes none."""
    if isinstance(item, dict):
        published = item.get("published")
        if published is None:
            return []
        return [(item.get("host_ip", ""), port, item.get("protocol", "tcp"))
                for port in expand(str(published))]
    text = str(item)
    protocol = "tcp"
    if "/" in text:
        text, protocol = text.rsplit("/", 1)
    parts = text.split(":")
    if len(parts) == 1:
        return []  # only the container port: Docker picks a random host port
    host_ip = parts[0] if len(parts) == 3 else ""
    return [(host_ip, port, protocol) for port in expand(parts[-2])]


def expand(spec):
    spec = spec.strip()
    if re.fullmatch(r"\d+-\d+", spec):
        low, high = map(int, spec.split("-"))
        return list(range(low, min(high, low + 1000) + 1))
    return [int(spec)] if spec.isdigit() else []


def volume_source(entry):
    """The named volume a service mount uses, or None for bind mounts and anonymous volumes."""
    if isinstance(entry, dict):
        return entry.get("source") if entry.get("type", "volume") == "volume" else None
    parts = str(entry).split(":")
    if len(parts) < 2:
        return None
    source = parts[0]
    if source.startswith((".", "/", "~", "$")) or re.match(r"^[A-Za-z]$", source):
        return None
    return source


def check_service(name, svc, services, declared_volumes, declared_networks):
    found = []
    if not isinstance(svc, dict):
        return [issue("error", name, "the service definition isn't a mapping")]
    image, build = svc.get("image"), svc.get("build")
    if not image and not build:
        found.append(issue("error", name, "needs either image or build",
                           "add an image: name or a build: context"))
    if image:
        tag = str(image).split("@")[0].rsplit("/", 1)[-1]
        if "@sha256:" not in str(image) and (":" not in tag or tag.endswith(":latest")):
            repo = str(image).split("@")[0].removesuffix(":latest")
            found.append(issue("warning", name, f"image '{image}' isn't pinned to a version",
                               f"pin an exact tag, for example {repo}:<version>"))
    if svc.get("privileged") is True:
        found.append(issue("warning", name, "runs privileged, with almost full access to the host",
                           "drop privileged and add only the capabilities you need"))
    if svc.get("network_mode") == "host":
        found.append(issue("warning", name, "uses the host network, bypassing network isolation",
                           "publish the ports you need instead"))
    if svc.get("pid") == "host":
        found.append(issue("warning", name, "shares the host's process namespace"))
    if {"ALL", "SYS_ADMIN"} & {str(c).upper() for c in svc.get("cap_add") or []}:
        found.append(issue("warning", name,
                           "adds very broad Linux capabilities (ALL or SYS_ADMIN)"))
    for mount in svc.get("volumes") or []:
        text = mount.get("source", "") if isinstance(mount, dict) else str(mount)
        if "docker.sock" in text:
            found.append(issue("warning", name, "mounts the Docker socket, which gives the "
                               "container control of the host", "avoid it, or use a socket proxy"))
        source = volume_source(mount)
        if source and source not in declared_volumes:
            found.append(issue("error", name, f"uses the volume '{source}', which isn't declared "
                               "under top-level volumes:", f"add '{source}:' under volumes:"))
    for net in as_list(svc.get("networks")):
        if net not in declared_networks and net != "default":
            found.append(issue("error", name, f"uses the network '{net}', which isn't declared "
                               "under top-level networks:", f"add '{net}:' under networks:"))
    environment = svc.get("environment") or {}
    pairs = (environment.items() if isinstance(environment, dict)
             else (str(e).split("=", 1) + [""] for e in environment))
    for pair in pairs:
        key, value = pair[0], pair[1] if len(pair) > 1 else ""
        text = "" if value is None else str(value)
        if SECRET_NAME.search(str(key)) and text and not text.startswith("${"):
            found.append(issue("warning", name, f"{key} has a secret written into the file",
                               "use ${VARIABLE} with an .env file, or Docker secrets"))
    for port in svc.get("ports") or []:
        for host_ip, number, _ in parse_port(port):
            if number in DATABASE_PORTS and host_ip in ("", "0.0.0.0", "::"):
                found.append(issue("warning", name, f"publishes {DATABASE_PORTS[number]} (port "
                                   f"{number}) on every network interface",
                                   f"bind it to localhost: \"127.0.0.1:{number}:{number}\""))
                break
    if "links" in svc:
        found.append(issue("info", name, "links: is deprecated",
                           "services share a network already"))
    if "restart" not in svc and "deploy" not in svc and (image or build):
        found.append(issue("info", name, "no restart policy", "add restart: unless-stopped"))
    return found


def validate(text, base=None):
    """Return a list of issues for the compose text. `base` enables env_file existence checks."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as err:
        mark = getattr(err, "problem_mark", None)
        where = f" (line {mark.line + 1})" if mark else ""
        return [issue("error", "", f"not valid YAML{where}: {getattr(err, 'problem', err)}")]
    if not isinstance(data, dict) or not isinstance(data.get("services"), dict) \
            or not data["services"]:
        return [issue("error", "", "no services: section found", "a compose file needs services:")]
    found = []
    services = data["services"]
    declared_volumes = set(data.get("volumes") or {})
    declared_networks = set(data.get("networks") or {})
    if "version" in data:
        found.append(issue("info", "", "the version: key is obsolete", "remove it"))
    for line_no, line in enumerate(text.splitlines(), 1):
        match = BASE60.match(line)
        if match and int(match.group(1)) < 60 and int(match.group(2)) < 60:
            shown = line.strip()[2:]
            found.append(issue("warning", "", f"line {line_no}: '{shown}' is unquoted and YAML "
                               "may read it as a base-60 number", "quote it: \"22:22\""))
    for name, svc in services.items():
        found += check_service(name, svc, services, declared_volumes, declared_networks)
    publishers, names = {}, {}
    used_volumes, used_networks = set(), set()
    for name, svc in services.items():
        if not isinstance(svc, dict):
            continue
        for port in svc.get("ports") or []:
            for key in parse_port(port):
                publishers.setdefault((key[1], key[2]), []).append((key[0], name))
        for dep in as_list(svc.get("depends_on")):
            if dep not in services:
                found.append(issue("error", name, f"depends_on '{dep}', which isn't a service",
                                   "check the spelling or add the service"))
        if svc.get("container_name"):
            names.setdefault(svc["container_name"], []).append(name)
        used_volumes |= {v for m in svc.get("volumes") or [] if (v := volume_source(m))}
        used_networks |= set(as_list(svc.get("networks")))
        if base and svc.get("env_file"):
            files = svc["env_file"] if isinstance(svc["env_file"], list) else [svc["env_file"]]
            for entry in files:
                target = entry.get("path") if isinstance(entry, dict) else entry
                if target and not (Path(base) / target).exists():
                    found.append(issue("error", name, f"env_file '{target}' doesn't exist"))
    for (port, protocol), owners in sorted(publishers.items()):
        services_using = sorted({service for _, service in owners})
        if len(services_using) > 1:
            found.append(issue("error", " & ".join(services_using),
                               f"all publish host port {port}/{protocol}",
                               "give each service its own host port"))
    for container, owners in names.items():
        if len(owners) > 1:
            found.append(issue("error", " & ".join(owners),
                               f"share the container_name '{container}'",
                               "container names must be unique"))
    needed = {d for svc in services.values() if isinstance(svc, dict)
              for d in as_list(svc.get("depends_on"))}
    for name in sorted(needed & set(services)):
        if isinstance(services[name], dict) and "healthcheck" not in services[name]:
            found.append(issue("info", name, "other services wait for it but it has no "
                               "healthcheck",
                               "add a healthcheck and use condition: service_healthy"))
    for volume in sorted(declared_volumes - used_volumes):
        found.append(issue("info", "", f"volume '{volume}' is declared but no service uses it"))
    for network in sorted(declared_networks - used_networks):
        found.append(issue("info", "", f"network '{network}' is declared but no service uses it"))
    found.sort(key=lambda f: (ORDER[f["level"]], f["service"], f["message"]))
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate a docker-compose file.")
    parser.add_argument("file", type=Path, nargs="?", default=Path("docker-compose.yml"),
                        help="the compose file (docker-compose.yml)")
    parser.add_argument("--check-files", action="store_true",
                        help="also check that env_file paths exist, relative to the compose file")
    parser.add_argument("--strict", action="store_true", help="exit 1 on warnings too")
    parser.add_argument("--format", choices=["text", "json"], default="text")
    args = parser.parse_args(argv)
    try:
        text = args.file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as err:
        print(f"Can't read {args.file}: {err}", file=sys.stderr)
        return 1
    found = validate(text, args.file.parent if args.check_files else None)
    counts = {level: sum(f["level"] == level for f in found) for level in ORDER}
    if args.format == "json":
        print(json.dumps({"file": str(args.file), "counts": counts, "issues": found}, indent=1))
    else:
        print(f"{args.file}: {counts['error']} error(s), {counts['warning']} warning(s), "
              f"{counts['info']} suggestion(s)")
        for f in found:
            where = f"{f['service']}: " if f["service"] else ""
            print(f"\n[{f['level'].upper()}] {where}{f['message']}")
            if f["fix"]:
                print(f"    fix: {f['fix']}")
        if not found:
            print("No problems found.")
    return 1 if counts["error"] or (args.strict and counts["warning"]) else 0


if __name__ == "__main__":
    sys.exit(main())

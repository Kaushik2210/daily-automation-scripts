import json

import compose_validator as cv
import pytest

BROKEN = """version: "3.8"
services:
  web:
    image: nginx
    ports:
      - 80:80
      - 22:22
    depends_on:
      - api
      - cache
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
      - webdata:/usr/share/nginx/html
    privileged: true
  api:
    image: api:latest
    container_name: shop
    environment:
      DB_PASSWORD: hunter2
      API_TOKEN: ${API_TOKEN}
    ports:
      - "0.0.0.0:5432:5432"
    networks:
      - backend
      - frontend
  db:
    image: postgres:16
    container_name: shop
    ports:
      - "5432:5432"
    healthcheck:
      test: ["CMD", "pg_isready"]
  worker:
    build: ./worker
    network_mode: host
    restart: always
volumes:
  logs: {}
networks:
  backend: {}
"""


def messages(found, level=None):
    return [(f["service"], f["message"]) for f in found if level in (None, f["level"])]


def has(found, level, fragment, service=None):
    return any(f["level"] == level and fragment in f["message"]
               and (service is None or f["service"] == service) for f in found)


def test_broken_file_reports_every_kind_of_problem():
    found = cv.validate(BROKEN)
    assert has(found, "error", "depends_on 'cache'", "web")
    assert has(found, "error", "volume 'webdata'", "web")
    assert has(found, "error", "network 'frontend'", "api")
    assert has(found, "error", "all publish host port 5432/tcp", "api & db")
    assert has(found, "error", "share the container_name 'shop'", "api & db")
    assert has(found, "warning", "image 'nginx' isn't pinned", "web")
    assert has(found, "warning", "image 'api:latest' isn't pinned", "api")
    assert has(found, "warning", "line 7: '22:22' is unquoted")
    assert has(found, "warning", "mounts the Docker socket", "web")
    assert has(found, "warning", "runs privileged", "web")
    assert has(found, "warning", "DB_PASSWORD has a secret written", "api")
    assert has(found, "warning", "PostgreSQL (port 5432) on every network", "api")
    assert has(found, "warning", "host network", "worker")
    assert has(found, "info", "version: key is obsolete")
    assert has(found, "info", "volume 'logs' is declared but no service uses it")
    assert has(found, "info", "no restart policy", "web")


def test_things_that_are_fine_stay_quiet():
    found = cv.validate(BROKEN)
    assert not has(found, "warning", "API_TOKEN")  # ${VARIABLE} references are fine
    assert not has(found, "warning", "postgres:16")  # pinned
    assert not has(found, "info", "restart", "worker")  # already has a policy
    assert not has(found, "error", "network 'backend'")
    assert not has(found, "warning", "line 6")  # 80:80 is not a base-60 risk (80 > 59)


def test_issues_are_sorted_errors_first():
    levels = [f["level"] for f in cv.validate(BROKEN)]
    assert levels == sorted(levels, key=cv.ORDER.get)


def test_a_clean_file_has_no_problems():
    clean = """services:
  web:
    image: nginx:1.27
    restart: unless-stopped
    ports:
      - "8080:80"
    depends_on: [db]
  db:
    image: postgres:16
    restart: unless-stopped
    healthcheck: {test: ["CMD", "true"]}
    ports:
      - "127.0.0.1:5432:5432"
    volumes:
      - dbdata:/var/lib/postgresql/data
      - ./init:/docker-entrypoint-initdb.d
volumes:
  dbdata:
"""
    assert cv.validate(clean) == []


@pytest.mark.parametrize("text,fragment", [
    ("services: [1, 2]", "no services"), ("not: compose", "no services"),
    ("services:\n  a: {}\n  b: 3\n", "needs either image or build"),
    ("services:\n  a:\n    image: x\n   bad: indent", "not valid YAML"),
    ("", "no services")])
def test_structural_errors(text, fragment):
    found = cv.validate(text)
    assert any(fragment in f["message"] for f in found)
    assert found[0]["level"] == "error"


@pytest.mark.parametrize("entry,expected", [
    ("80", []), ("8080:80", [("", 8080, "tcp")]),
    ("127.0.0.1:8080:80", [("127.0.0.1", 8080, "tcp")]),
    ("5353:5353/udp", [("", 5353, "udp")]), ("9000-9002:9000-9002", [("", p, "tcp") for p in
                                                                    (9000, 9001, 9002)]),
    (8080, []), ({"target": 80, "published": 8080, "protocol": "udp"}, [("", 8080, "udp")]),
    ({"target": 80}, [])])
def test_parse_port(entry, expected):
    assert cv.parse_port(entry) == expected


def test_overlapping_port_ranges_conflict():
    text = """services:
  a:
    image: x:1
    ports: ["9000-9002:9000-9002"]
  b:
    image: y:1
    ports: ["9002:80"]
"""
    assert has(cv.validate(text), "error", "all publish host port 9002/tcp", "a & b")


@pytest.mark.parametrize("entry,expected", [
    ("data:/var/lib", "data"), ("./data:/var/lib", None), ("/abs:/x", None), ("~/x:/y", None),
    ("$HOME/x:/y", None), ("C:/x:/y", None), ("/anonymous", None),
    ({"type": "volume", "source": "named", "target": "/x"}, "named"),
    ({"type": "bind", "source": "/host", "target": "/x"}, None)])
def test_volume_source(entry, expected):
    assert cv.volume_source(entry) == expected


def test_depends_on_mapping_and_unknown_service():
    text = """services:
  a:
    image: x:1
    depends_on:
      db: {condition: service_healthy}
  db:
    image: y:1
    healthcheck: {test: ["CMD", "true"]}
"""
    assert not [f for f in cv.validate(text) if f["level"] != "info"]  # nothing wrong
    broken = text.replace("  db:\n    image: y:1", "  database:\n    image: y:1")
    assert has(cv.validate(broken), "error", "depends_on 'db'", "a")


def test_env_file_check(tmp_path):
    text = "services:\n  a:\n    image: x:1\n    env_file: [.env, missing.env]\n    restart: no\n"
    (tmp_path / ".env").write_text("A=1")
    assert not has(cv.validate(text), "error", "env_file")  # off unless asked
    found = cv.validate(text, tmp_path)
    assert has(found, "error", "env_file 'missing.env'") and not has(found, "error", "'.env'")


def test_environment_as_a_list():
    text = "services:\n  a:\n    image: x:1\n    restart: no\n    environment:\n" \
           "      - DB_PASSWORD=hunter2\n      - MODE=prod\n      - API_KEY=${KEY}\n"
    found = cv.validate(text)
    assert has(found, "warning", "DB_PASSWORD has a secret") and not has(found, "warning", "MODE")
    assert not has(found, "warning", "API_KEY")


def test_cli(tmp_path, capsys):
    path = tmp_path / "docker-compose.yml"
    path.write_text(BROKEN, encoding="utf-8")
    assert cv.main([str(path)]) == 1
    out = capsys.readouterr().out
    assert "error(s)" in out and "[ERROR] web: depends_on 'cache'" in out and "fix:" in out
    assert cv.main([str(path), "--format", "json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["counts"]["error"] >= 5 and data["issues"][0]["level"] == "error"
    ok = tmp_path / "ok.yml"
    ok.write_text("services:\n  a:\n    image: x:1\n    restart: no\n    privileged: true\n")
    assert cv.main([str(ok)]) == 0
    assert cv.main([str(ok), "--strict"]) == 1  # a warning fails in strict mode
    capsys.readouterr()
    assert cv.main([str(tmp_path / "missing.yml")]) == 1
    assert "Can't read" in capsys.readouterr().err

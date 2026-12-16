import json
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import ci_status_dashboard as csd
import pytest

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


def run(status="completed", conclusion="success", hours_ago=3, **extra):
    when = (datetime(2026, 11, 28, 12, 0) - timedelta(hours=hours_ago)).isoformat() + "Z"
    return {"name": "CI", "head_branch": "main", "status": status, "conclusion": conclusion,
            "run_number": 7, "created_at": when, "updated_at": when,
            "html_url": "https://github.com/o/r/actions/runs/7", **extra}


@pytest.mark.parametrize("seconds,text", [(5, "just now"), (120, "2m ago"), (7200, "2h ago"),
                                          (3 * 86400, "3d ago")])
def test_age_text(seconds, text):
    then = datetime.fromtimestamp(NOW.timestamp() - seconds, UTC)
    assert csd.age_text(then, NOW) == text
    assert csd.age_text(None, NOW) == "-"


@pytest.mark.parametrize("kwargs,label", [
    ({}, "PASS"), ({"conclusion": "failure"}, "FAIL"), ({"conclusion": "timed_out"}, "FAIL"),
    ({"conclusion": "cancelled"}, "CANCELLED"), ({"conclusion": "skipped"}, "CANCELLED"),
    ({"status": "in_progress", "conclusion": None}, "RUNNING"),
    ({"status": "queued", "conclusion": None}, "RUNNING"),
    ({"conclusion": "action_required"}, "FAIL"), ({"conclusion": "mystery"}, "ERROR"),
    ({"hours_ago": 24 * 100}, "STALE")])
def test_classify(kwargs, label):
    assert csd.classify(run(**kwargs), NOW, 90)[0] == label


def test_no_runs_and_error_rows():
    assert csd.classify(None, NOW, 90) == ("NO RUNS", "no workflow has run")
    row = csd.row_for("o/r", None, "not found", NOW, 90)
    assert row["label"] == "ERROR" and row["detail"] == "not found" and row["age"] == "-"


def test_rows_carry_the_details():
    row = csd.row_for("o/r", run(conclusion="failure", hours_ago=26), None, NOW, 90)
    assert (row["label"], row["workflow"], row["branch"], row["age"], row["number"]) == (
        "FAIL", "CI", "main", "1d ago", 7)
    assert row["url"].endswith("/actions/runs/7")


def test_render_text_and_markdown():
    rows = [csd.row_for("octo/api", run(), None, NOW, 90),
            csd.row_for("octo/web", run(conclusion="failure"), None, NOW, 90),
            csd.row_for("octo/gone", None, "not found (or no access)", NOW, 90)]
    text = csd.render(rows, "text", True)
    assert text.splitlines()[0].split() == ["REPOSITORY", "RESULT", "WORKFLOW", "BRANCH", "WHEN"]
    assert "octo/gone  ERROR" in text and "(not found (or no access))" in text
    assert "https://github.com/o/r/actions/runs/7" in text
    assert "https://" not in csd.render(rows, "text", False)
    md = csd.render(rows, "markdown", False)
    assert md.splitlines()[2] == "| octo/api | PASS | CI | main | 3h ago |"
    assert json.loads(csd.render(rows, "json", False))[1]["label"] == "FAIL"


def test_saved_results_sorted_worst_first(tmp_path, capsys):
    saved = tmp_path / "runs.json"
    saved.write_text(json.dumps({"repos": {
        "o/ok": [run()], "o/bad": [run(conclusion="failure")], "o/never": [],
        "o/going": [run(status="in_progress", conclusion=None)],
        "o/old": [run(hours_ago=24 * 200)]}}))
    assert csd.main(["--from-json", str(saved), "--now", "2026-11-28T12:00:00Z"]) == 1
    out = capsys.readouterr().out
    order = [line.split()[0] for line in out.splitlines()[1:6]]
    assert order == ["o/bad", "o/going", "o/old", "o/never", "o/ok"]
    assert "1 fail, 1 running, 1 stale, 1 no runs, 1 pass" in out
    healthy = tmp_path / "healthy.json"
    healthy.write_text(json.dumps({"repos": {"o/ok": [run()], "o/going": [
        run(status="in_progress", conclusion=None)]}}))
    assert csd.main(["--from-json", str(healthy), "--now", "2026-11-28T12:00:00Z"]) == 0
    assert csd.main(["--from-json", str(healthy), "--now", "2026-11-28T12:00:00Z",
                     "--fail-on", "not-pass"]) == 1


class FakeGitHub(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        FakeGitHub.seen.append((self.path, self.headers.get("Authorization")))
        if "/missing/" in self.path:
            self.send_error(404)
            return
        body = {"workflow_runs": [] if "/empty/" in self.path else [
            run(conclusion="failure" if "/broken/" in self.path else "success")]}
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def github(monkeypatch):
    FakeGitHub.seen.clear()
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGitHub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(csd, "API", f"http://127.0.0.1:{server.server_address[1]}")
    yield
    server.shutdown()


def test_live_lookup_with_branch_and_token(github, monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_TOKEN", "t0ken")
    code = csd.main(["good/app", "broken/app", "empty/app", "missing/app", "--branch", "main",
                     "--now", "2026-11-28T12:00:00Z"])
    out = capsys.readouterr().out
    assert code == 1  # a failed run and a repository that couldn't be read
    labels = {line.split()[0]: line.split()[1] for line in out.splitlines()[1:5]}
    assert labels == {"broken/app": "FAIL", "missing/app": "ERROR", "empty/app": "NO",
                      "good/app": "PASS"}
    assert "not found (or no access)" in out
    paths = [p for p, _ in FakeGitHub.seen]
    assert all("per_page=1" in p and "branch=main" in p for p in paths)
    assert all(auth == "Bearer t0ken" for _, auth in FakeGitHub.seen)


def test_unreachable_github_is_reported_per_repo(monkeypatch, capsys):
    monkeypatch.setattr(csd, "API", "http://127.0.0.1:9")
    assert csd.main(["o/a", "--now", "2026-11-28T12:00:00Z"]) == 1
    assert "ERROR" in capsys.readouterr().out


def test_argument_errors(tmp_path, capsys):
    for argv in ([], ["o/a", "--from-json", "x.json"], ["o/a", "--jobs", "0"]):
        with pytest.raises(SystemExit):
            csd.main(argv)
    assert csd.main(["--from-json", str(tmp_path / "missing.json")]) == 1
    bad = tmp_path / "bad.json"
    bad.write_text('{"nope": 1}')
    assert csd.main(["--from-json", str(bad)]) == 1
    assert "Can't build the dashboard" in capsys.readouterr().err

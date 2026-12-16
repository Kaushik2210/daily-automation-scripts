import json
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pr_changelog_builder as pcb
import pytest


def pr(number, title, user="mira", labels=(), merged="2026-11-20T10:00:00Z", **extra):
    return {"number": number, "title": title, "user": {"login": user},
            "labels": [{"name": n} for n in labels], "merged_at": merged, "updated_at": merged,
            "html_url": f"https://github.com/o/r/pull/{number}", **extra}


PRS = [pr(1, "feat: add search", labels=["feature"], merged="2026-11-24T10:00:00Z"),
       pr(2, "Fix crash on empty cart", "sam", ["bug"], "2026-11-23T10:00:00Z"),
       pr(3, "Rename a route", "tom", ["breaking", "feature"], "2026-11-22T10:00:00Z"),
       pr(4, "Bump requests", "dependabot[bot]", ["dependencies"], "2026-11-21T10:00:00Z"),
       pr(5, "Tidy CI", labels=["chore"], merged="2026-11-20T10:00:00Z"),
       pr(6, "Dark mode", "lee", [], "2026-11-19T10:00:00Z"),
       pr(7, "Old change", merged="2026-10-01T10:00:00Z"),
       pr(8, "Closed, never merged", "tom", ["bug"], None),
       pr(9, "Skip me", labels=["skip-changelog", "feature"], merged="2026-11-18T10:00:00Z")]


@pytest.mark.parametrize("labels,heading", [
    (["feature"], "Features"), (["bug", "feature"], "Features"),
    (["breaking", "feature"], "Breaking changes"), (["Security", "bug"], "Security"),
    (["documentation"], "Documentation"), (["chore"], "Maintenance"), ([], "Other changes"),
    (["question"], "Other changes"), (["DEPENDENCIES"], "Dependencies")])
def test_section_for(labels, heading):
    assert pcb.section_for([{"name": n} for n in labels]) == heading
    assert pcb.section_for(labels) == heading  # plain strings work too


@pytest.mark.parametrize("title,tidy", [
    ("feat: add search", "Add search"), ("fix(api)!: handle nulls", "Handle nulls"),
    ("Fix crash", "Fix crash"), ("  docs:   update readme ", "Update readme"),
    ("feature flags rework", "Feature flags rework"), ("chore:", "chore:")])
def test_tidy_title(title, tidy):
    assert pcb.tidy_title(title) == tidy


def test_parse_when():
    assert pcb.parse_when("2026-11-20") == datetime(2026, 11, 20, tzinfo=UTC)
    assert pcb.parse_when("2026-11-20", end_of_day=True) == datetime(2026, 11, 20, 23, 59, 59,
                                                                     tzinfo=UTC)
    assert pcb.parse_when("2026-11-20T10:00:00Z") == datetime(2026, 11, 20, 10, tzinfo=UTC)
    assert pcb.parse_when("2026-11-20T10:00:00", end_of_day=True).hour == 10  # a time is exact


def test_select_filters_and_orders():
    since, until = pcb.parse_when("2026-11-16"), pcb.parse_when("2026-11-24", end_of_day=True)
    numbers = [p["number"] for p in pcb.select(PRS, since, until, {"skip-changelog"}, False)]
    assert numbers == [1, 2, 3, 4, 5, 6]  # newest first; unmerged, old and skipped ones are gone
    assert [p["number"] for p in pcb.select(PRS, since, until, set(), True)] == [1, 2, 3, 5, 6, 9]
    assert [p["number"] for p in pcb.select(PRS, pcb.parse_when("2026-11-23"), None, set(),
                                            False)] == [1, 2]
    until_19th = pcb.parse_when("2026-11-19", end_of_day=True)
    assert [p["number"] for p in pcb.select(PRS, None, until_19th, set(), False)] == [6, 9, 7]


def test_build_sections_links_and_contributors():
    chosen = pcb.select(PRS, pcb.parse_when("2026-11-16"), None, {"skip-changelog"}, False)
    text, grouped = pcb.build(chosen, "## v1.0 (2026-11-16)")
    sections = [line[4:] for line in text.splitlines() if line.startswith("### ")]
    assert sections == ["Breaking changes", "Features", "Bug fixes", "Dependencies", "Maintenance",
                        "Other changes", "Contributors"]
    assert "- Add search ([#1](https://github.com/o/r/pull/1)) by @mira" in text
    assert "- Rename a route ([#3](https://github.com/o/r/pull/3)) by @tom" in text
    assert text.count("Rename a route") == 1  # a PR with two labels is listed once
    assert text.splitlines()[-1] == "@dependabot[bot], @lee, @mira, @sam, @tom"
    assert sorted(grouped) == ["Breaking changes", "Bug fixes", "Dependencies", "Features",
                               "Maintenance", "Other changes"]


def test_cli_from_saved_json(tmp_path, capsys):
    saved = tmp_path / "prs.json"
    saved.write_text(json.dumps(PRS))
    argv = ["--from-json", str(saved), "--since", "2026-11-16", "--until", "2026-11-24",
            "--title", "v1.4.0", "--exclude-label", "skip-changelog", "--no-bots"]
    assert pcb.main(argv) == 0
    out = capsys.readouterr().out
    assert out.startswith("## v1.4.0 (2026-11-16 to 2026-11-24)") and "### Dependencies" not in out
    assert "bot" not in out and "Skip me" not in out and "Closed, never merged" not in out
    assert pcb.main([*argv, "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["sections"]["Features"][0] == {"number": 1, "title": "Add search", "author": "mira"}


def test_output_file_is_never_overwritten_without_force(tmp_path, capsys):
    saved = tmp_path / "prs.json"
    saved.write_text(json.dumps(PRS))
    out = tmp_path / "CHANGELOG.md"
    argv = ["--from-json", str(saved), "--since", "2026-11-16", "--output", str(out)]
    assert pcb.main(argv) == 0
    assert "pull request(s)" in capsys.readouterr().out and out.read_text().startswith("## Changes")
    out.write_text("keep me")
    assert pcb.main(argv) == 1 and out.read_text() == "keep me"
    assert pcb.main([*argv, "--force"]) == 0 and out.read_text().startswith("## Changes")


class FakeGitHub(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        FakeGitHub.seen.append((self.path, self.headers.get("Authorization")))
        if "/commits/v1.3.0" in self.path:
            body = {"commit": {"committer": {"date": "2026-11-18T00:00:00Z"}}}
        elif "/pulls" in self.path:
            page = 2 if "page=2" in self.path else 1
            body = [pr(100 + i + (page - 1) * 100, f"change {i}", labels=["feature"],
                       merged="2026-11-22T10:00:00Z") for i in range(100 if page == 1 else 3)]
        else:
            self.send_error(404)
            return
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
    monkeypatch.setattr(pcb, "API", f"http://127.0.0.1:{server.server_address[1]}")
    yield
    server.shutdown()


def test_live_lookup_resolves_a_tag_and_pages(github, monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_TOKEN", "t0ken")
    assert pcb.main(["--repo", "o/r", "--since", "v1.3.0", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data["sections"]["Features"]) == 103  # two pages of results
    assert data["heading"].startswith("## Changes (2026-11-18")
    paths = [p for p, _ in FakeGitHub.seen]
    assert paths[0].endswith("/commits/v1.3.0") and any("page=2" in p for p in paths)
    assert all(auth == "Bearer t0ken" for _, auth in FakeGitHub.seen)


def test_errors(tmp_path, capsys):
    for argv in ([], ["--repo", "o/r", "--from-json", "x.json"], ["--repo", "nope"]):
        with pytest.raises(SystemExit):
            pcb.main(argv)
    assert pcb.main(["--from-json", str(tmp_path / "missing.json")]) == 1
    empty = tmp_path / "empty.json"
    empty.write_text("[]")
    assert pcb.main(["--from-json", str(empty)]) == 1
    assert "No merged pull requests" in capsys.readouterr().err
    bad = tmp_path / "bad.json"
    bad.write_text('{"not": "a list"}')
    assert pcb.main(["--from-json", str(bad)]) == 1
    assert pcb.main(["--from-json", str(empty), "--since", "yesterday"]) == 1

import json
import shutil
import subprocess
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer

import daily_digest as dd
import pytest

TODAY = date(2026, 11, 30)

WEATHER = {"daily": {"time": ["2026-11-30", "2026-12-01"], "weathercode": [3, 61],
                     "temperature_2m_max": [11.4, 9.8], "temperature_2m_min": [5.2, 4.6],
                     "precipitation_sum": [0.0, 6.44]}}

RSS = """<?xml version="1.0"?><rss version="2.0"><channel><title>News</title>
<item><title>Older &amp; wiser</title><link>https://x.test/old</link>
<pubDate>Mon, 12 Jan 2026 15:30:00 +0000</pubDate></item>
<item><title>Newest</title><link>https://x.test/new</link>
<pubDate>Tue, 13 Jan 2026 09:00:00 +0000</pubDate></item>
<item><title>No date</title></item></channel></rss>"""

ATOM = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>Atomic</title>
<entry><title>One</title><link href="https://a.test/1"/><updated>2026-01-02T10:00:00Z</updated>
</entry></feed>"""

LOG = ("aaa111|Ann|2026-11-30|Fix the thing\nbbb222|Bo|2026-11-29|Add the other thing\n"
       "bad line without pipes\n")


def test_weather_lines():
    lines = dd.weather_section(WEATHER, TODAY)
    assert lines == ["- **Today:** overcast, 5° to 11°C",
                     "- **Tue 01 Dec:** light rain, 5° to 10°C, 6.4 mm of rain"]
    with pytest.raises(ValueError, match="no daily data"):
        dd.weather_section({}, TODAY)


def test_weather_url_has_the_coordinates():
    url = dd.weather_url(51.5, -0.12)
    assert "latitude=51.5" in url and "longitude=-0.12" in url and "daily=" in url


def test_git_log_parsing_and_section():
    commits = dd.parse_git_log(LOG)
    assert [c["hash"] for c in commits] == ["aaa111", "bbb222"]
    assert dd.git_section("app", commits) == [
        "- **app:** 2 commit(s)", "  - `aaa111` Fix the thing (Ann, 2026-11-30)",
        "  - `bbb222` Add the other thing (Bo, 2026-11-29)"]
    assert dd.git_section("app", []) == ["- **app:** no new commits"]
    many = [{"hash": str(i), "author": "a", "date": "d", "subject": "s"} for i in range(8)]
    assert dd.git_section("app", many)[-1] == "  - ...and 3 more"


def test_tasks_parse_and_sections():
    text = ("- [ ] Pay rent due 2026-11-28\n- [ ] Call Bo due 2026-11-30\n"
            "* [x] Done thing due 2026-11-01\n- [ ] Demo @2026-12-02\n- [ ] Someday\n"
            "- [ ] Far away due 2027-01-01\n- [ ] Bad date due 2026-13-45\nplain text line\n")
    tasks = dd.parse_tasks(text)
    assert len(tasks) == 7 and tasks[2]["done"] is True
    assert tasks[3]["due"] == date(2026, 12, 2) and tasks[3]["text"] == "Demo"
    assert tasks[6]["due"] is None  # an impossible date is ignored
    lines = dd.tasks_section(tasks, TODAY)
    assert lines[0] == "- 6 open, 1 done"
    assert "  - **Overdue:** Pay rent (2026-11-28)" in lines
    assert "  - **Due today:** Call Bo (2026-11-30)" in lines
    assert "  - **Due soon:** Demo (2026-12-02)" in lines
    assert "  - Someday" in lines and not any("Far away (" in x for x in lines)


def test_feed_parsing_sorts_newest_first():
    title, items = dd.parse_feed(RSS)
    assert title == "News" and [i["title"] for i in items] == ["Newest", "Older & wiser",
                                                               "No date"]
    assert dd.feed_section(title, items, 2) == [
        "- **News**", "  - [Newest](https://x.test/new)", "  - [Older & wiser](https://x.test/old)"]
    atom_title, atom_items = dd.parse_feed(ATOM)
    assert atom_title == "Atomic" and atom_items[0]["link"] == "https://a.test/1"


def test_unsafe_or_wrong_feeds_are_rejected():
    with pytest.raises(ValueError, match="DOCTYPE"):
        dd.parse_feed('<!DOCTYPE x [<!ENTITY a "b">]><rss/>')
    with pytest.raises(ValueError, match="doesn't look like"):
        dd.parse_feed("<html></html>")


def files(tmp_path):
    (tmp_path / "weather.json").write_text(json.dumps(WEATHER), encoding="utf-8")
    (tmp_path / "tasks.md").write_text("- [ ] Call Bo due 2026-11-30\n", encoding="utf-8")
    (tmp_path / "log.txt").write_text(LOG, encoding="utf-8")
    (tmp_path / "feed.xml").write_text(RSS, encoding="utf-8")
    return tmp_path


def test_full_digest_from_files(tmp_path, capsys):
    d = files(tmp_path)
    assert dd.main(["--weather-file", str(d / "weather.json"), "--git-log-file",
                    str(d / "log.txt"), "--tasks", str(d / "tasks.md"), "--feed",
                    str(d / "feed.xml"), "--feed-items", "1", "--date", "2026-11-30"]) == 0
    out = capsys.readouterr().out
    heads = [line for line in out.splitlines() if line.startswith("#")]
    assert heads == ["# Daily digest - Monday 30 November 2026", "## Weather", "## Git activity",
                     "## Tasks", "## Reading"]
    assert "- **log:** 2 commit(s)" in out and "  - **Due today:** Call Bo (2026-11-30)" in out
    assert "[Newest](https://x.test/new)" in out and "Older" not in out


def test_a_broken_part_is_noted_and_the_rest_still_appears(tmp_path, capsys):
    d = files(tmp_path)
    (d / "bad.json").write_text("{nope", encoding="utf-8")
    assert dd.main(["--weather-file", str(d / "bad.json"), "--tasks", str(d / "tasks.md"),
                    "--feed", str(d / "missing.xml"), "--date", "2026-11-30"]) == 0
    out = capsys.readouterr().out
    assert "_The forecast unavailable:" in out and "_" + str(d / "missing.xml") in out
    assert "**Due today:** Call Bo" in out


def test_output_file(tmp_path, capsys):
    d = files(tmp_path)
    target = tmp_path / "digest.md"
    args = ["--tasks", str(d / "tasks.md"), "--date", "2026-11-30", "-o", str(target)]
    assert dd.main(args) == 0
    assert target.read_text(encoding="utf-8").startswith("# Daily digest")
    assert dd.main(args) == 1
    assert "--force" in capsys.readouterr().err
    assert dd.main(args + ["--force"]) == 0


def serve(routes):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = routes.get(self.path.split("?")[0])
            if body is None:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_feed_urls_and_live_forecast_use_the_network_code(monkeypatch, tmp_path, capsys):
    server = serve({"/feed": RSS, "/forecast": json.dumps(WEATHER)})
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        assert dd.main(["--feed", f"{base}/feed", "--feed", f"{base}/nope",
                        "--date", "2026-11-30"]) == 0
        out = capsys.readouterr().out
        assert "- **News**" in out and "HTTP Error 404" in out
        monkeypatch.setattr(dd, "weather_url", lambda lat, lon: f"{base}/forecast")
        assert dd.main(["--lat", "1", "--lon", "2", "--date", "2026-11-30"]) == 0
        assert "overcast" in capsys.readouterr().out
    finally:
        server.shutdown()


@pytest.mark.skipif(shutil.which("git") is None, reason="git isn't installed")
def test_real_git_repository(tmp_path, capsys):
    repo = tmp_path / "proj"
    repo.mkdir()
    env = ["-c", "user.name=Test", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "a.txt").write_text("x", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", *env, "-C", str(repo), "commit", "-q", "-m", "First change"],
                   check=True)
    assert dd.main(["--repo", str(repo), "--since", "1 day ago"]) == 0
    out = capsys.readouterr().out
    assert "- **proj:** 1 commit(s)" in out and "First change (Test," in out
    assert dd.main(["--repo", str(tmp_path / "not-a-repo")]) == 0
    assert "unavailable" in capsys.readouterr().out


def test_usage_errors(capsys):
    assert dd.main([]) == 2
    assert "Choose at least one source" in capsys.readouterr().err
    assert dd.main(["--lat", "1"]) == 2
    assert dd.main(["--tasks", "x", "--date", "tomorrow"]) == 2
    assert dd.main(["--tasks", "x", "--feed-items", "0"]) == 2

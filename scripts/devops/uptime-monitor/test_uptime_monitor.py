import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import uptime_monitor as um


def row(minute, url="https://a.example/", ok="yes", ms=100, status=200):
    when = datetime(2026, 11, 26, 8, 0).replace(minute=minute % 60, hour=8 + minute // 60)
    return {"time": when.isoformat(), "url": url, "status": status, "ms": str(ms), "ok": ok,
            "error": "", "_t": when, "_ms": ms}


def test_matches():
    assert um.matches(204, "2xx") and um.matches(200, "200") and not um.matches(301, "2xx")
    assert um.matches(503, "5xx") and not um.matches(0, "2xx")


@pytest.mark.parametrize("text,expected", [
    ("24h", datetime(2026, 11, 25, 12, 0)), ("7d", datetime(2026, 11, 19, 12, 0)),
    ("30m", datetime(2026, 11, 26, 11, 30)), ("2026-11-20", datetime(2026, 11, 20))])
def test_parse_since(text, expected):
    assert um.parse_since(text, datetime(2026, 11, 26, 12, 0)) == expected


def test_outages_find_runs_of_failures():
    rows = [row(0), row(1, ok="no"), row(2, ok="no"), row(3), row(4, ok="no"), ]
    down = um.outages(rows)
    assert [(o["checks"], o["end"] is None) for o in down] == [(2, False), (1, True)]
    assert down[0]["duration"] == 120  # minute 1 to the recovery at minute 3
    assert down[1]["duration"] == 0  # a single failed check at the very end, still down
    assert um.outages([row(0), row(1)]) == []


def test_analyse_uptime_and_latency():
    rows = [row(m, ms=100 + m) for m in range(20)] + [row(20, ok="no", ms=5000, status=503)]
    stats = um.analyse(rows)["https://a.example/"]
    assert stats["checks"] == 21 and stats["failed"] == 1 and stats["uptime"] == 95.238
    assert stats["avg_ms"] == 110 and stats["p95_ms"] == 118  # failures don't skew latency
    assert stats["outages"][0]["end"] is None
    assert um.analyse([row(0, url="a"), row(1, url="b")]).keys() == {"a", "b"}


def test_span():
    assert [um.span(s) for s in (5, 75, 3700, 7260)] == ["5s", "1m 15s", "1h 1m", "2h 1m"]


def test_render_lists_outages():
    rows = [row(0), row(1, ok="no"), row(2), row(3, ok="no")]
    text = um.render(um.analyse(rows))
    assert "50.00% up" in text and "outage 2026-11-26 08:01 to 08:02  (1m 0s, 1 failed" in text
    assert "still down" in text
    assert "no outages" in um.render(um.analyse([row(0)]))


class Site(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        code = 503 if self.path.startswith("/down") else 200
        self.send_response(code)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")


@pytest.fixture
def site():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def test_probe_up_down_and_unreachable(site):
    good = um.probe(site + "/health", 5)
    assert good["status"] == 200 and good["ok"] == "yes" and good["error"] == ""
    bad = um.probe(site + "/down", 5)
    assert bad["status"] == 503 and bad["ok"] == "no" and bad["error"] == "HTTP 503"
    assert um.probe(site + "/down", 5, expect="503")["ok"] == "yes"
    gone = um.probe("http://127.0.0.1:9/", 2)
    assert gone["status"] == 0 and gone["ok"] == "no" and gone["error"]


def test_log_header_is_written_once(tmp_path):
    log = tmp_path / "log.csv"
    um.append_log(log, [{"time": "t", "url": "u", "status": 200, "ms": 5, "ok": "yes",
                         "error": "", "extra": "ignored"}])
    um.append_log(log, [{"time": "t2", "url": "u", "status": 200, "ms": 6, "ok": "yes",
                         "error": ""}])
    assert log.read_text().splitlines()[0] == "time,url,status,ms,ok,error"
    assert len(log.read_text().splitlines()) == 3


def test_read_log_skips_bad_rows(tmp_path):
    log = tmp_path / "log.csv"
    log.write_text("time,url,status,ms,ok,error\n2026-11-26T08:00:00,u,200,10,yes,\n"
                   "garbage,u,200,10,yes,\n2026-11-26T08:01:00,,200,10,yes,\n")
    assert [r["url"] for r in um.read_log(log)] == ["u"]


def test_watch_notes_state_changes_and_logs(tmp_path, capsys):
    outcomes = iter(["yes", "no", "no", "yes"])
    sleeps = []

    def fake_probe(url, timeout, expect):
        ok = next(outcomes)
        return {"time": f"2026-11-26T08:0{len(sleeps)}:00", "url": url,
                "status": 200 if ok == "yes" else 503, "ms": 50, "ok": ok, "error": ""}

    log = tmp_path / "log.csv"
    code = um.main(["https://a.example/", "--rounds", "4", "--every", "30", "--log", str(log)],
                   sleep=sleeps.append, prober=fake_probe)
    out = capsys.readouterr().out
    assert code == 0 and sleeps == [30, 30, 30]
    assert "<- DOWN" in out and "<- RECOVERED" in out and out.count("<-") == 2
    assert "50.00% up" in out and len(log.read_text().splitlines()) == 5


def test_min_uptime_sets_the_exit_code(capsys):
    def always_down(url, timeout, expect):
        return {"time": "2026-11-26T08:00:00", "url": url, "status": 0, "ms": 1, "ok": "no",
                "error": "refused"}

    assert um.main(["https://a.example/", "--rounds", "2", "--every", "0", "--min-uptime", "99"],
                   sleep=lambda s: None, prober=always_down) == 1
    assert "below the 99% target" in capsys.readouterr().err


def test_report_mode_with_a_window(tmp_path, capsys):
    log = tmp_path / "log.csv"
    lines = ["time,url,status,ms,ok,error"]
    for minute in range(60):
        ok = "no" if 10 <= minute < 15 else "yes"
        status = 200 if ok == "yes" else 503
        lines.append(f"2026-11-26T08:{minute:02d}:00,https://a.example/,{status},100,{ok},")
    log.write_text("\n".join(lines) + "\n")
    assert um.main(["--report", str(log)]) == 0
    assert "91.67% up" in capsys.readouterr().out
    assert um.main(["--report", str(log), "--since", "30m"]) == 0
    assert "100.00% up" in capsys.readouterr().out  # the outage is before the window
    assert um.main(["--report", str(log), "--min-uptime", "95"]) == 1


def test_argument_and_input_errors(tmp_path, capsys):
    for argv in ([], ["--report", "x.csv", "https://a.example/"], ["ftp://a.example/"],
                 ["https://a.example/", "--rounds", "0"]):
        with pytest.raises(SystemExit):
            um.main(argv)
    assert um.main(["--report", str(tmp_path / "missing.csv")]) == 1
    empty = tmp_path / "empty.csv"
    empty.write_text("time,url,status,ms,ok,error\n")
    assert um.main(["--report", str(empty)]) == 1
    assert "No checks to report" in capsys.readouterr().err

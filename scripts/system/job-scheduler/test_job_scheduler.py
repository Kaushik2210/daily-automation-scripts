import json
import sys
from datetime import datetime

import job_scheduler as js
import pytest


def at(text):
    return js.parse_when(text)


def write_config(path, jobs):
    path.write_text(json.dumps({"jobs": jobs}), encoding="utf-8")
    return str(path)


PY = json.dumps(sys.executable)[1:-1].replace("\\\\", "/")


def py_job(name, code, **schedule):
    return {"name": name, "command": f'"{PY}" -c "{code}"', **schedule}


@pytest.mark.parametrize("text,seconds", [("30s", 30), ("15m", 900), ("2h", 7200), ("1d", 86400),
                                          (" 5 M ", 300)])
def test_parse_interval(text, seconds):
    assert js.parse_interval(text) == seconds


@pytest.mark.parametrize("bad", ["0m", "5", "m", "5x", "-1h", ""])
def test_bad_intervals(bad):
    with pytest.raises(ValueError, match="isn't an interval"):
        js.parse_interval(bad)


def test_parse_clock():
    assert js.parse_clock("09:05") == (9, 5) and js.parse_clock("9:05") == (9, 5)
    for bad in ("24:00", "9:60", "noon", "9"):
        with pytest.raises(ValueError, match="isn't a time"):
            js.parse_clock(bad)


def test_config_validation(tmp_path):
    good = write_config(tmp_path / "g.json", [{"name": "a", "command": "x", "every": "5m"},
                                              {"name": "b", "command": "y", "at": "07:00",
                                               "days": ["Mon", "friday"]}])
    jobs = js.load_jobs(tmp_path / "g.json")
    assert jobs[0]["every"] == 300 and jobs[1]["days"] == ["mon", "fri"] and good
    cases = [([], "non-empty"), ([{"command": "x", "every": "1m"}], "needs a name"),
             ([{"name": "a", "every": "1m"}], "needs a command"),
             ([{"name": "a", "command": "x"}], "exactly one of"),
             ([{"name": "a", "command": "x", "every": "1m", "at": "09:00"}], "exactly one of"),
             ([{"name": "a", "command": "x", "at": "09:00", "days": ["funday"]}], "unknown days"),
             ([{"name": "a", "command": "x", "every": "1m", "timeout": 0}], "bad timeout"),
             ([{"name": "a", "command": "x", "every": "1m"},
               {"name": "a", "command": "x", "every": "1m"}], "twice")]
    for jobs_in, message in cases:
        write_config(tmp_path / "b.json", jobs_in)
        with pytest.raises(ValueError, match=message):
            js.load_jobs(tmp_path / "b.json")
    (tmp_path / "broken.json").write_text("{nope", encoding="utf-8")
    with pytest.raises(ValueError, match="Can't read"):
        js.load_jobs(tmp_path / "broken.json")


def test_occurrences_every_and_at():
    every = {"every": 6 * 3600, "days": js.DAYS}
    times = js.occurrences(every, at("2026-11-30 08:00"), at("2026-12-01 08:00"))
    assert [t.strftime("%d %H:%M") for t in times] == ["30 08:00", "30 14:00", "30 20:00",
                                                       "01 02:00", "01 08:00"]
    monday = {"at": (9, 0), "days": ["mon"]}  # 30 Nov 2026 is a Monday
    got = js.occurrences(monday, at("2026-11-29 00:00"), at("2026-12-08 00:00"))
    assert [t.strftime("%Y-%m-%d") for t in got] == ["2026-11-30", "2026-12-07"]
    assert js.occurrences({"at": (2, 30), "days": js.DAYS}, at("2026-11-30 03:00"),
                          at("2026-11-30 23:00")) == []


def test_every_job_due_logic():
    job = {"every": 3600, "days": js.DAYS}
    now = at("2026-11-30 10:00")
    assert js.is_due(job, None, now) == (True, "never run")
    assert js.is_due(job, at("2026-11-30 09:30"), now)[0] is False
    assert js.is_due(job, at("2026-11-30 09:00"), now)[0] is True


def test_at_job_due_logic_catches_up_once():
    job = {"at": (9, 0), "days": js.DAYS}
    before, after = at("2026-11-30 08:59"), at("2026-11-30 09:01")
    assert js.latest_slot(job, before) == at("2026-11-29 09:00")
    assert js.is_due(job, at("2026-11-29 09:00"), before)[0] is False
    assert js.is_due(job, at("2026-11-29 09:00"), after)[0] is True
    assert js.is_due(job, at("2026-11-30 09:00"), after)[0] is False
    monday_only = {"at": (9, 0), "days": ["mon"]}
    assert js.latest_slot(monday_only, at("2026-12-02 12:00")) == at("2026-11-30 09:00")


def test_simulate_prints_a_sorted_schedule(tmp_path, capsys):
    cfg = write_config(tmp_path / "c.json", [
        {"name": "backup", "command": "x", "at": "02:30"},
        {"name": "check", "command": "y", "every": "12h"}])
    assert js.main([cfg, "--simulate", "--from", "2026-11-30 00:00"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "Schedule from 2026-11-30 00:00 to 2026-12-01 00:00:"
    assert out[1:4] == ["  2026-11-30 00:00 mon  check", "  2026-11-30 02:30 mon  backup",
                        "  2026-11-30 12:00 mon  check"]
    assert out[4] == "  2026-12-01 00:00 tue  check"  # the end of the window is included
    assert out[-1] == "4 run(s) from 2 job(s)."
    assert js.main([cfg, "--simulate", "--from", "2026-11-30", "--until", "2026-11-29"]) == 2


def test_run_due_without_apply_runs_nothing(tmp_path, capsys):
    marker = tmp_path / "ran.txt"
    code = f"open(r'{marker}', 'w').write('x')"
    cfg = write_config(tmp_path / "c.json", [py_job("touch", code, every="1h")])
    assert js.main([cfg, "--run-due", "--now", "2026-11-30 10:00"]) == 0
    assert "due   touch (never run) - would run with --apply" in capsys.readouterr().out
    assert not marker.exists()


def test_apply_runs_due_jobs_and_remembers(tmp_path, capsys):
    marker = tmp_path / "ran.txt"
    code = f"open(r'{marker}', 'a').write('x'); print('did it')"
    cfg = write_config(tmp_path / "c.json", [py_job("touch", code, every="1h"),
                                            py_job("fails", "raise SystemExit(5)", every="1h")])
    state = tmp_path / "state.json"
    args = [cfg, "--run-due", "--apply", "--state", str(state)]
    assert js.main(args + ["--now", "2026-11-30 10:00"]) == 1  # one job failed
    out = capsys.readouterr().out
    assert "ran   touch: ok did it" in out and "ran   fails: FAILED (exit 5)" in out
    assert marker.read_text() == "x"
    saved = json.loads(state.read_text(encoding="utf-8"))["jobs"]
    assert saved["touch"] == {"last_run": "2026-11-30 10:00:00", "last_exit": 0}
    assert saved["fails"]["last_exit"] == 5
    assert js.main(args + ["--now", "2026-11-30 10:30"]) == 0  # nothing due again yet
    assert "wait  touch (next at 2026-11-30 11:00)" in capsys.readouterr().out
    assert marker.read_text() == "x"
    js.main(args + ["--now", "2026-11-30 11:05"])
    assert marker.read_text() == "xx"


def test_missing_programs_and_timeouts_are_failures(tmp_path):
    assert js.run_job({"command": "definitely-not-a-program-xyz", "timeout": 5})[0] == 127
    slow = py_job("slow", "import time; time.sleep(5)", every="1h")
    slow["timeout"] = 0.5
    code, note = js.run_job(slow)
    assert code == 124 and "timed out" in note


def test_apply_needs_a_state_file_and_loop_rules(tmp_path, capsys):
    cfg = write_config(tmp_path / "c.json", [{"name": "a", "command": "x", "every": "1h"}])
    assert js.main([cfg, "--run-due", "--apply"]) == 2
    assert "--state" in capsys.readouterr().err
    assert js.main([cfg, "--loop", "5"]) == 2  # looping without --apply
    other = tmp_path / "other.json"
    other.write_text('{"something": 1}', encoding="utf-8")
    assert js.main([cfg, "--run-due", "--state", str(other)]) == 2


def test_validate_lists_the_jobs(tmp_path, capsys):
    cfg = write_config(tmp_path / "c.json", [{"name": "a", "command": "x", "every": "90s"},
                                            {"name": "b", "command": "y", "at": "07:05",
                                             "days": ["sat"]}])
    assert js.main([cfg]) == 0
    out = capsys.readouterr().out
    assert "2 job(s) look fine." in out
    assert "a: every 90s" in out and "b: at 07:05 on sat" in out
    assert js.main([str(tmp_path / "missing.json")]) == 2


def test_now_parsing():
    assert js.parse_when("2026-11-30") == datetime(2026, 11, 30)
    assert js.parse_when("2026-11-30T09:15") == datetime(2026, 11, 30, 9, 15)
    with pytest.raises(ValueError):
        js.parse_when("next tuesday")

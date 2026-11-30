import json
import sys

import job_queue as jq

T0 = "2026-11-30 10:00:00"
PY = sys.executable.replace("\\", "/")


def py(code):
    return f'"{PY}" -c "{code}"'


def run(queue, *args, now=T0):
    return jq.main([str(queue), *args, "--now", now])


def state_files(queue, state):
    return sorted(p.stem for p in (queue / state).glob("*.json")) if (queue / state).exists() \
        else []


def test_add_is_a_preview_until_applied(tmp_path, capsys):
    queue = tmp_path / "q"
    assert run(queue, "--add", "echo hi") == 0
    assert "Would queue 20261130-100000-001: echo hi" in capsys.readouterr().out
    assert not queue.exists()
    assert run(queue, "--add", "echo hi", "--apply") == 0
    assert state_files(queue, "pending") == ["20261130-100000-001"]
    assert run(queue, "--add", "echo again", "--apply") == 0
    assert state_files(queue, "pending") == ["20261130-100000-001", "20261130-100000-002"]
    job = json.loads((queue / "pending" / "20261130-100000-001.json").read_text())
    assert job["command"] == "echo hi" and job["max_retries"] == 2 and job["retry_delay"] == 30


def test_list_shows_counts_and_jobs(tmp_path, capsys):
    queue = tmp_path / "q"
    assert jq.main([str(queue)]) == 0
    assert "No queue at" in capsys.readouterr().out
    run(queue, "--add", "echo hi", "--apply", "--retries", "1")
    capsys.readouterr()
    assert jq.main([str(queue)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "pending: 1  running: 0  done: 0  failed: 0"
    assert out[1] == ("  pending  20261130-100000-001  echo hi  "
                      "[attempt 1/2, not before 2026-11-30 10:00:00]")


def test_backoff_doubles():
    job = {"retry_delay": 30, "attempts": 1}
    assert jq.backoff(job).total_seconds() == 30
    job["attempts"] = 3
    assert jq.backoff(job).total_seconds() == 120


def test_a_working_job_goes_to_done(tmp_path, capsys):
    queue = tmp_path / "q"
    run(queue, "--add", py("print('all good')"), "--apply")
    capsys.readouterr()
    assert run(queue, "--work", "--apply") == 0
    assert "done    20261130-100000-001" in capsys.readouterr().out
    assert state_files(queue, "done") == ["20261130-100000-001"]
    assert state_files(queue, "pending") == [] and state_files(queue, "running") == []
    done = json.loads((queue / "done" / "20261130-100000-001.json").read_text())
    assert done["attempts"] == 1 and done["history"][0] == {
        "at": T0, "exit": 0, "note": "all good"}


def test_work_without_apply_runs_nothing(tmp_path, capsys):
    queue = tmp_path / "q"
    marker = tmp_path / "ran.txt"
    run(queue, "--add", py(f"open(r'{marker}', 'w').write('x')"), "--apply")
    capsys.readouterr()
    assert run(queue, "--work") == 0
    out = capsys.readouterr().out
    assert "would run 20261130-100000-001" in out and "attempt 1 of 3" in out
    assert not marker.exists() and state_files(queue, "pending") == ["20261130-100000-001"]


def test_a_failing_job_is_retried_with_backoff_then_fails(tmp_path, capsys):
    queue = tmp_path / "q"
    run(queue, "--add", py("import sys; sys.stderr.write('nope'); sys.exit(3)"), "--apply",
        "--retries", "1", "--delay", "60")
    capsys.readouterr()
    assert run(queue, "--work", "--apply") == 0
    out = capsys.readouterr().out
    assert "retry   20261130-100000-001" in out and "exit 3: nope" in out
    job = json.loads((queue / "pending" / "20261130-100000-001.json").read_text())
    assert job["attempts"] == 1 and job["next_attempt"] == "2026-11-30 10:01:00"
    # Not due yet a few seconds later, so nothing runs.
    assert run(queue, "--work", "--apply", now="2026-11-30 10:00:30") == 0
    assert "nothing is ready to run" in capsys.readouterr().out
    assert run(queue, "--work", "--apply", now="2026-11-30 10:01:00") == 1  # out of retries
    assert "after 2 attempts (exit 3: nope)" in capsys.readouterr().out
    assert state_files(queue, "failed") == ["20261130-100000-001"]
    failed = json.loads((queue / "failed" / "20261130-100000-001.json").read_text())
    assert [h["exit"] for h in failed["history"]] == [3, 3]


def test_requeue_failed_jobs(tmp_path, capsys):
    queue = tmp_path / "q"
    run(queue, "--add", py("import sys; sys.exit(1)"), "--apply", "--retries", "0")
    run(queue, "--work", "--apply")
    capsys.readouterr()
    assert state_files(queue, "failed") == ["20261130-100000-001"]
    assert run(queue, "--retry-failed", "all") == 0
    out = capsys.readouterr().out
    assert "would requeue 20261130-100000-001" in out and "Dry run" in out
    assert state_files(queue, "failed") == ["20261130-100000-001"]
    assert run(queue, "--retry-failed", "20261130-100000-001", "--apply") == 0
    assert state_files(queue, "pending") == ["20261130-100000-001"] and state_files(
        queue, "failed") == []
    assert json.loads((queue / "pending" / "20261130-100000-001.json").read_text())[
        "attempts"] == 0
    assert run(queue, "--retry-failed", "nope", "--apply") == 0
    assert "no failed job matches 'nope'" in capsys.readouterr().out


def test_limit_and_order_of_work(tmp_path):
    queue = tmp_path / "q"
    for i in range(3):
        run(queue, "--add", py(f"print({i})"), "--apply", now=f"2026-11-30 10:00:0{i}")
    assert run(queue, "--work", "--apply", "--max-jobs", "2", now="2026-11-30 10:00:10") == 0
    assert state_files(queue, "done") == ["20261130-100000-001", "20261130-100001-001"]
    assert state_files(queue, "pending") == ["20261130-100002-001"]


def test_future_jobs_wait(tmp_path, capsys):
    queue = tmp_path / "q"
    run(queue, "--add", py("print(1)"), "--apply", now="2026-11-30 12:00:00")
    capsys.readouterr()
    assert run(queue, "--work", "--apply", now="2026-11-30 11:00:00") == 0
    assert "nothing is ready to run" in capsys.readouterr().out


def test_timeouts_and_missing_programs_count_as_failures():
    assert jq.run_command("definitely-not-a-program-xyz", 5)[0] == 127
    code, note = jq.run_command(py("import time; time.sleep(5)"), 0.5)
    assert code == 124 and "timed out" in note


def test_recover_and_purge(tmp_path, capsys):
    queue = tmp_path / "q"
    run(queue, "--add", "echo hi", "--apply")
    (queue / "running").mkdir()
    (queue / "pending" / "20261130-100000-001.json").rename(
        queue / "running" / "20261130-100000-001.json")
    capsys.readouterr()
    assert run(queue, "--recover") == 0
    assert "would move back 20261130-100000-001" in capsys.readouterr().out
    assert state_files(queue, "running") == ["20261130-100000-001"]
    assert run(queue, "--recover", "--apply") == 0
    assert state_files(queue, "pending") == ["20261130-100000-001"]
    assert run(queue, "--recover", "--apply") == 0
    assert "no stuck jobs" in capsys.readouterr().out
    (queue / "done").mkdir()
    (queue / "done" / "x.json").write_text("{}", encoding="utf-8")
    assert run(queue, "--purge-done") == 0
    assert (queue / "done" / "x.json").exists()
    assert run(queue, "--purge-done", "--apply") == 0
    assert not (queue / "done" / "x.json").exists()


def test_unreadable_job_files_dont_break_listing(tmp_path, capsys):
    queue = tmp_path / "q"
    (queue / "pending").mkdir(parents=True)
    (queue / "pending" / "broken.json").write_text("{nope", encoding="utf-8")
    assert jq.main([str(queue)]) == 0
    assert "(unreadable job file)" in capsys.readouterr().out


def test_usage_errors(tmp_path, capsys):
    queue = tmp_path / "q"
    assert run(queue, "--add", "  ") == 2
    assert run(queue, "--add", "echo 'unclosed") == 2
    assert run(queue, "--add", "x", "--retries", "-1") == 2
    assert jq.main([str(queue), "--now", "yesterday"]) == 2
    assert "--now must look like" in capsys.readouterr().err

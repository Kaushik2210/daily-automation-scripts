import re
import shutil
import subprocess
from datetime import date

import dashboard_cli as dc
import pytest

TODAY = date(2026, 11, 30)
STATUS = "## main...origin/main [ahead 2, behind 1]\n M a.py\nA  b.py\n?? c.tmp\nUU d.py\n"


@pytest.mark.parametrize("text,expected", [("500", 500), ("1k", 1024), ("1.5G", 1610612736),
                                           ("2 TB", 2 * 1024 ** 4), ("10mib", 10 * 1024 ** 2)])
def test_parse_size(text, expected):
    assert dc.parse_size(text) == expected


@pytest.mark.parametrize("bad", ["", "big", "-5G", "5X"])
def test_bad_sizes(bad):
    with pytest.raises(ValueError, match="isn't a size"):
        dc.parse_size(bad)


def test_human():
    assert [dc.human(x) for x in (0, 512, 1536, 5 * 1024 ** 3, 3 * 1024 ** 4)] == [
        "0 B", "512 B", "1.5 KB", "5.0 GB", "3.0 TB"]


def test_disk_spec():
    assert dc.parse_disk_spec("Data=420G/500G") == ("Data", 420 * 1024 ** 3, 500 * 1024 ** 3)
    for bad in ("Data", "Data=420G", "=1G/2G", "Data=3G/2G", "Data=1G/0"):
        with pytest.raises(ValueError):
            dc.parse_disk_spec(bad)


def test_bar():
    assert dc.bar(50, 10) == "[#####.....]" and dc.bar(0, 4) == "[....]"
    assert dc.bar(250, 4) == "[####]" and dc.bar(-5, 4) == "[....]"


def test_git_status_summary():
    info = dc.parse_git_status(STATUS)
    assert info == {"branch": "main", "ahead": 2, "behind": 1, "changed": 2, "untracked": 1,
                    "conflicts": 1}
    assert dc.describe_repo(info) == ("1 conflict(s), 2 changed, 1 untracked, 2 to push, "
                                      "1 to pull", True)
    assert dc.describe_repo(dc.parse_git_status("## main...origin/main\n")) == ("clean", False)
    fresh = dc.parse_git_status("## No commits yet on trunk\n?? a.txt\n")
    assert fresh["branch"] == "trunk" and fresh["untracked"] == 1
    assert dc.parse_git_status("## feature/x\n")["branch"] == "feature/x"


def test_task_counts():
    text = ("- [ ] late due 2026-11-01\n- [ ] now due 2026-11-30\n- [x] done due 2026-01-01\n"
            "- [ ] later @2026-12-31\n- [ ] no date\n- [ ] bad due 2026-99-99\nnot a task\n")
    assert dc.parse_tasks(text, TODAY) == {"open": 5, "done": 1, "overdue": 1, "today": 1}


def run(capsys, *argv):
    code = dc.main([*argv, "--date", "2026-11-30", "--color", "never"])
    return code, capsys.readouterr().out


def test_dashboard_layout_is_aligned(tmp_path, capsys):
    (tmp_path / "t.md").write_text("- [ ] a due 2026-11-01\n", encoding="utf-8")
    (tmp_path / "s.txt").write_text(STATUS, encoding="utf-8")
    code, out = run(capsys, "--disk-usage", "System=412G/476G", "--disk-usage",
                    "Photos=475G/476G", "--tasks", str(tmp_path / "t.md"),
                    "--git-status-file", str(tmp_path / "s.txt"))
    assert code == 1
    lines = out.splitlines()
    assert lines[0] == "Dashboard - Monday 30 November 2026" and lines[-1] == "Needs attention"
    boxed = [ln for ln in lines if ln[:1] in "+|"]
    assert len({len(ln) for ln in boxed}) == 1  # every box line has the same width
    assert any("System" in ln and " 87%" in ln and "low" in ln for ln in boxed)
    assert any("Photos" in ln and "100%" in ln and "FULL" in ln for ln in boxed)
    assert any("1 overdue" in ln for ln in boxed)
    assert any("s " in ln and "1 conflict(s)" in ln for ln in boxed)


def test_everything_fine_exits_zero(tmp_path, capsys):
    (tmp_path / "ok.txt").write_text("## main...origin/main\n", encoding="utf-8")
    (tmp_path / "t.md").write_text("- [ ] a due 2026-12-25\n- [x] b\n", encoding="utf-8")
    code, out = run(capsys, "--disk-usage", "Data=100G/500G", "--tasks", str(tmp_path / "t.md"),
                    "--git-status-file", str(tmp_path / "ok.txt"))
    assert code == 0 and out.splitlines()[-1] == "All good"
    assert "1 open, 1 done" in out and "clean" in out and "overdue" not in out


def test_thresholds_can_be_changed(capsys):
    code, out = run(capsys, "--disk-usage", "D=70G/100G")
    assert code == 0 and "low" not in out
    code, out = run(capsys, "--disk-usage", "D=70G/100G", "--warn", "60", "--crit", "65")
    assert code == 1 and "FULL" in out


def test_colours(capsys):
    code = dc.main(["--disk-usage", "D=95G/100G", "--color", "always", "--date", "2026-11-30"])
    out = capsys.readouterr().out
    assert code == 1 and "\033[31m[" in out and "\033[0m" in out
    dc.main(["--disk-usage", "D=10G/100G", "--color", "always", "--date", "2026-11-30"])
    assert "\033[32m[" in capsys.readouterr().out
    assert "\033" not in run(capsys, "--disk-usage", "D=10G/100G")[1]


def test_real_disk_path(tmp_path, capsys):
    code, out = run(capsys, "--disk", str(tmp_path))
    assert code in (0, 1) and re.search(r"\d+%", out) and str(tmp_path)[:14] in out


@pytest.mark.skipif(shutil.which("git") is None, reason="git isn't installed")
def test_real_repository(tmp_path, capsys):
    repo = tmp_path / "proj"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "new.txt").write_text("x", encoding="utf-8")
    code, out = run(capsys, "--repo", str(repo))
    assert code == 0 and "proj" in out and "1 untracked" in out
    code, out = run(capsys, "--repo", str(tmp_path / "nowhere"))
    assert "unavailable" in out


def test_usage_errors(capsys):
    assert dc.main(["--warn", "95", "--crit", "90"]) == 2
    assert dc.main(["--watch", "0"]) == 2
    assert dc.main(["--date", "soon"]) == 2
    assert dc.main(["--disk-usage", "nonsense"]) == 2
    assert dc.main(["--tasks", "missing.md"]) == 2
    assert "Can't build the dashboard" in capsys.readouterr().err

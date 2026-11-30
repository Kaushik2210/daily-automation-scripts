import json

import plugin_loader as pl
import pytest

HELLO = '''"""Say hello."""
NAME = "hello"
DESCRIPTION = "Greet people"
VERSION = "1.2"

def run(args):
    print("Hello,", " ".join(args) or "world")
    return 0
'''


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "hello.py").write_text(HELLO, encoding="utf-8")
    (tmp_path / "shout.py").write_text('"""Shout it."""\ndef run(args):\n'
                                       '    return " ".join(args).upper()\n', encoding="utf-8")
    (tmp_path / "exits.py").write_text("import sys\ndef run(args):\n    sys.exit(7)\n",
                                       encoding="utf-8")
    (tmp_path / "boom.py").write_text("def run(args):\n    raise RuntimeError('bad day')\n",
                                      encoding="utf-8")
    (tmp_path / "_private.py").write_text("def run(args):\n    return 0\n", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("not a plugin", encoding="utf-8")
    return tmp_path


def test_inspect_reads_metadata_without_running(tmp_path):
    marker = tmp_path / "ran.txt"
    code = f"open(r'{marker}', 'w').write('x')\nNAME = 'side'\ndef run(args):\n    pass\n"
    path = tmp_path / "side.py"
    path.write_text(code, encoding="utf-8")
    info = pl.inspect_plugin(path)
    assert info["name"] == "side" and info["has_run"] is True and info["problem"] == ""
    assert not marker.exists()  # listing never executes plugin code


def test_inspect_fields(folder):
    info = pl.inspect_plugin(folder / "hello.py")
    assert info == {"file": "hello.py", "name": "hello", "description": "Greet people",
                    "version": "1.2", "has_run": True, "problem": ""}
    shout = pl.inspect_plugin(folder / "shout.py")
    assert shout["name"] == "shout" and shout["description"] == "Shout it."  # docstring fallback


def test_problems_are_described(tmp_path):
    (tmp_path / "bad.py").write_text("def run(args)\n    pass\n", encoding="utf-8")
    (tmp_path / "norun.py").write_text("NAME = 'x'\n", encoding="utf-8")
    assert "can't be read (line 1:" in pl.inspect_plugin(tmp_path / "bad.py")["problem"]
    assert pl.inspect_plugin(tmp_path / "norun.py")["problem"] == "has no run(args) function"


def test_non_literal_metadata_is_ignored(tmp_path):
    (tmp_path / "dyn.py").write_text("import os\nNAME = os.getcwd()\ndef run(a):\n    pass\n",
                                     encoding="utf-8")
    assert pl.inspect_plugin(tmp_path / "dyn.py")["name"] == "dyn"


def test_find_skips_private_and_flags_duplicates(folder):
    (folder / "hello2.py").write_text(HELLO, encoding="utf-8")
    found = pl.find_plugins(folder)
    assert [p["file"] for p in found] == ["boom.py", "exits.py", "hello.py", "hello2.py",
                                          "shout.py"]
    dup = next(p for p in found if p["file"] == "hello2.py")
    assert dup["problem"] == "name 'hello' is already used by hello.py"


def test_list_output(folder, capsys):
    assert pl.main([str(folder)]) == 0
    out = capsys.readouterr().out
    assert "hello  Greet people v1.2" in out and "shout  Shout it." in out
    assert "4 plugin(s)." in out and "_private" not in out
    assert pl.main([str(folder), "--format", "json"]) == 0
    assert {p["name"] for p in json.loads(capsys.readouterr().out)} >= {"hello", "shout"}


def test_check_mode_reports_problems_through_the_exit_code(folder, tmp_path, capsys):
    assert pl.main([str(folder), "--check"]) == 0
    (folder / "broken.py").write_text("def run(", encoding="utf-8")
    assert pl.main([str(folder), "--check"]) == 1
    assert "[PROBLEM: can't be read" in capsys.readouterr().out


def test_run_with_arguments(folder, capsys):
    assert pl.main([str(folder), "--run", "hello", "--args", "Ada 'Grace Hopper'"]) == 0
    assert capsys.readouterr().out == "Hello, Ada Grace Hopper\n"
    assert pl.main([str(folder), "--run", "hello"]) == 0
    assert "Hello, world" in capsys.readouterr().out


def test_returned_text_is_printed_and_exit_codes_pass_through(folder, capsys):
    assert pl.main([str(folder), "--run", "shout", "--args", "quiet words"]) == 0
    assert capsys.readouterr().out == "QUIET WORDS\n"
    assert pl.main([str(folder), "--run", "exits"]) == 7


def test_a_crashing_plugin_is_reported_not_raised(folder, capsys):
    assert pl.main([str(folder), "--run", "boom"]) == 1
    assert "Plugin boom failed: RuntimeError: bad day" in capsys.readouterr().err


def test_can_run_by_file_name_and_unknown_names_fail(folder, capsys):
    assert pl.main([str(folder), "--run", "hello.py"]) == 0
    capsys.readouterr()
    assert pl.main([str(folder), "--run", "nothing"]) == 2
    assert "Available: boom, exits, hello, shout" in capsys.readouterr().err


def test_problem_plugins_are_not_run(folder, tmp_path, capsys):
    marker = tmp_path / "ran.txt"
    (folder / "norun.py").write_text(f"open(r'{marker}', 'w').write('x')\n", encoding="utf-8")
    assert pl.main([str(folder), "--run", "norun"]) == 2
    assert "Won't run norun" in capsys.readouterr().err and not marker.exists()


def test_usage_errors(tmp_path, capsys):
    assert pl.main([str(tmp_path / "missing")]) == 2
    assert pl.main([str(tmp_path), "--args", "'open"]) == 2
    assert pl.main([str(tmp_path)]) == 0
    assert "No plugins found" in capsys.readouterr().out

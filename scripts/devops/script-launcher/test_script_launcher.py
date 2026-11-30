import json

import pytest
import script_launcher as sl


def make_script(root, category, name, purpose, body=None):
    folder = root / "scripts" / category / name
    folder.mkdir(parents=True)
    (folder / f"{name.replace('-', '_')}.py").write_text(
        body or "import sys\nprint('hello', sys.argv[1:])\nraise SystemExit(3)\n", encoding="utf-8")
    (folder / "README.md").write_text(
        f"# {name}\n\n## Purpose\n{purpose}\n\n## Usage\n```\npython {name}.py FILE\n```\n",
        encoding="utf-8")


@pytest.fixture
def repo(tmp_path):
    make_script(tmp_path, "text", "word-counter", "Count words in text files. Also top words.")
    make_script(tmp_path, "text", "word-wrapper", "Wrap long lines to a width.")
    make_script(tmp_path, "files", "file-sorter", "Sort files into folders by type.")
    (tmp_path / "scripts" / "files" / "not-a-script").mkdir()  # no entry file
    (tmp_path / "scripts" / "text" / "stray.py").write_text("x = 1\n", encoding="utf-8")
    return tmp_path


def test_first_sentence():
    assert sl.first_sentence("Count words. Also more.") == "Count words."
    assert sl.first_sentence("no full stop here") == "no full stop here"
    assert sl.first_sentence("word " * 40, 30).endswith("...") and len(
        sl.first_sentence("word " * 40, 30)) <= 30


def test_discover_finds_only_real_scripts_in_order(repo):
    found = sl.discover(repo)
    assert [(s["category"], s["name"]) for s in found] == [
        ("files", "file-sorter"), ("text", "word-counter"), ("text", "word-wrapper")]
    assert found[1]["purpose"] == "Count words in text files."
    assert found[1]["has_readme"] is True and found[1]["has_tests"] is False
    assert sl.discover(repo / "nowhere") == []


def test_resolve_exact_unique_part_and_ambiguous(repo):
    scripts = sl.discover(repo)
    assert sl.resolve(scripts, "file-sorter")[0]["name"] == "file-sorter"
    assert sl.resolve(scripts, "sorter")[0]["name"] == "file-sorter"
    none, candidates = sl.resolve(scripts, "word")
    assert none is None and [c["name"] for c in candidates] == ["word-counter", "word-wrapper"]
    assert sl.resolve(scripts, "zzz") == (None, [])


def test_list_search_and_category(repo, capsys):
    assert sl.main(["--root", str(repo)]) == 0
    out = capsys.readouterr().out
    assert out.index("files") < out.index("file-sorter") < out.index("text")
    assert "word-counter  Count words in text files." in out and "3 script(s)" in out
    assert sl.main(["--root", str(repo), "--category", "files"]) == 0
    assert "word-counter" not in capsys.readouterr().out
    assert sl.main(["--root", str(repo), "--search", "wrap"]) == 0
    out = capsys.readouterr().out
    assert "word-wrapper" in out and "file-sorter" not in out
    assert sl.main(["--root", str(repo), "--search", "nothing-like-this"]) == 1


def test_json_listing(repo, capsys):
    assert sl.main(["--root", str(repo), "--format", "json", "--search", "sorter"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [d["name"] for d in data] == ["file-sorter"]


def test_show(repo, capsys):
    assert sl.main(["--root", str(repo), "--show", "sorter"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("file-sorter  (files)") and "python file-sorter.py FILE" in out
    assert "Sort files into folders by type." in out


def test_run_passes_arguments_and_the_exit_code(repo, capfd):
    code = sl.main(["--root", str(repo), "--run", "counter", "--args", "a.txt --top 3"])
    out = capfd.readouterr().out
    assert code == 3  # the script's own exit code comes back
    assert "Running: " in out and "hello ['a.txt', '--top', '3']" in out


def test_dry_run_does_not_start_anything(repo, capsys):
    assert sl.main(["--root", str(repo), "--run", "counter", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "word_counter.py" in out and "nothing was started" in out and "hello" not in out


def test_unknown_and_ambiguous_names(repo, capsys):
    assert sl.main(["--root", str(repo), "--run", "zzz"]) == 2
    assert "No script called 'zzz'" in capsys.readouterr().err
    assert sl.main(["--root", str(repo), "--show", "word"]) == 2
    assert "word-counter, word-wrapper" in capsys.readouterr().err


def test_empty_root_and_bad_args(tmp_path, repo, capsys):
    assert sl.main(["--root", str(tmp_path / "empty")]) == 1
    assert "No scripts found" in capsys.readouterr().err
    assert sl.main(["--root", str(repo), "--run", "counter", "--args", "'unclosed"]) == 2


def test_menu_choice_and_quit():
    scripts = [{"name": "word-counter", "category": "text", "purpose": "Count."},
               {"name": "word-wrapper", "category": "text", "purpose": "Wrap."}]
    said = []
    answers = iter(["zzz", "word", "wrapper"])
    chosen = sl.choose_from_menu(scripts, read=lambda _prompt: next(answers), write=said.append)
    assert chosen["name"] == "word-wrapper"
    assert "Nothing matches 'zzz'." in said and any("Did you mean" in s for s in said)
    assert sl.choose_from_menu(scripts, read=lambda _p: "q", write=said.append) is None


import ast
import json

import index_validator as iv
import pytest

PLAN = """# Plan

## Day 01 - Text
- [x] 01. word-counter - Count words (text)
- [x] 02. line-deduper - Remove duplicate lines (text)

## Day 02 - Files
- [ ] 01. file-sorter - Sort files (files)
"""

README = """# Repo

<!-- INDEX:START -->

**Progress: 2/3 done**

| Day | # | Script | Category | Source | Live |
| --- | --- | --- | --- | --- | --- |
| 01 | 01 | word-counter | text | [word-counter](scripts/text/word-counter/) | [Try it](x) |
| 01 | 02 | line-deduper | text | [line-deduper](scripts/text/line-deduper/) | [Try it](x) |

<!-- INDEX:END -->
"""


def make_script(root, category, name, readme=True, tests=True, extra=""):
    folder = root / "scripts" / category / name
    folder.mkdir(parents=True, exist_ok=True)
    stem = name.replace("-", "_")
    (folder / f"{stem}.py").write_text(f"import argparse\n{extra}", encoding="utf-8")
    if readme:
        (folder / "README.md").write_text("# x\n", encoding="utf-8")
    if tests:
        (folder / f"test_{stem}.py").write_text("", encoding="utf-8")


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "PLAN.md").write_text(PLAN, encoding="utf-8")
    (tmp_path / "README.md").write_text(README, encoding="utf-8")
    make_script(tmp_path, "text", "word-counter")
    make_script(tmp_path, "text", "line-deduper")
    return tmp_path


def codes(root, **kw):
    return [(p["code"], p["where"]) for p in iv.check(root, set(kw.get("ignore", [])))]


def edit(root, name, old, new):
    path = root / name
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_a_consistent_repo_has_no_problems(repo, capsys):
    assert iv.check(repo, set()) == []
    assert iv.main(["--root", str(repo)]) == 0
    assert "all agree" in capsys.readouterr().out


def test_plan_parsing():
    items, bad = iv.parse_plan(PLAN + "- [x] 3 broken line\n")
    assert [(i["day"], i["num"], i["name"], i["category"], i["ticked"]) for i in items] == [
        ("01", "01", "word-counter", "text", True), ("01", "02", "line-deduper", "text", True),
        ("02", "01", "file-sorter", "files", False)]
    assert bad == [(9, "- [x] 3 broken line")]


def test_ticked_but_missing_and_present_but_unticked(repo):
    edit(repo, "PLAN.md", "- [ ] 01. file-sorter", "- [x] 01. file-sorter")
    assert ("checkbox", "files/file-sorter") in codes(repo)
    edit(repo, "PLAN.md", "- [x] 01. file-sorter", "- [ ] 01. file-sorter")
    make_script(repo, "files", "file-sorter")
    problems = [p for p in iv.check(repo, set()) if p["code"] == "checkbox"]
    assert len(problems) == 1 and "isn't ticked" in problems[0]["message"]


def test_missing_readme_tests_and_requirements(repo):
    (repo / "scripts/text/line-deduper/README.md").unlink()
    (repo / "scripts/text/line-deduper/test_line_deduper.py").unlink()
    make_script(repo, "text", "word-counter", extra="import requests\nimport pypdf.errors\n"
                                                    "from word_counter import x\nimport os\n")
    problems = {(p["code"], p["where"]): p["message"] for p in iv.check(repo, set())}
    assert ("no-readme", "text/line-deduper") in problems
    assert ("no-tests", "text/line-deduper") in problems
    assert problems[("no-requirements", "text/word-counter")] == (
        "imports pypdf, requests but has no requirements.txt")
    (repo / "scripts/text/word-counter/requirements.txt").write_text("requests\n", encoding="utf-8")
    assert ("no-requirements", "text/word-counter") not in codes(repo)


def test_guarded_imports_are_optional():
    guarded = ("try:\n    import yaml\nexcept ImportError:\n    yaml = None\n"
               "import contextlib\nwith contextlib.suppress(ImportError):\n    import toml\n"
               "try:\n    import tomli\nexcept (OSError, ModuleNotFoundError):\n    pass\n"
               "try:\n    import risky\nexcept ValueError:\n    pass\n")
    assert iv.third_party_imports(guarded, set()) == {"risky"}
    assert iv.third_party_imports("def broken(:\n", set()) == set()
    assert isinstance(ast.parse("x = 1"), ast.Module)


def test_orphans(repo):
    make_script(repo, "text", "mystery")
    make_script(repo, "files", "line-deduper")  # same name, wrong category
    found = codes(repo)
    assert ("orphan", "text/mystery") in found and ("orphan", "files/line-deduper") in found
    (repo / "scripts/text/just-a-folder").mkdir()  # no script file: not reported
    assert ("orphan", "text/just-a-folder") not in codes(repo)


def test_plan_problems(repo):
    edit(repo, "PLAN.md", "## Day 02 - Files\n- [ ] 01. file-sorter - Sort files (files)\n",
         "- [ ] 05. word-counter - again (text)\n- [ ] 03 bad line\n")
    found = codes(repo)
    assert ("plan-duplicate", "PLAN.md:7") in found
    assert ("plan-format", "PLAN.md:8") in found
    assert ("plan-numbering", "PLAN.md (day 01)") in found


def test_index_problems(repo):
    edit(repo, "README.md", "**Progress: 2/3 done**", "**Progress: 9/9 done**")
    edit(repo, "README.md", "[line-deduper](scripts/text/line-deduper/)",
         "[line-deduper](scripts/files/line-deduper/)")
    edit(repo, "README.md", "\n<!-- INDEX:END -->",
         "| 02 | 01 | file-sorter | files | [file-sorter](scripts/files/file-sorter/) | x |\n"
         "| 09 | 09 | ghost | text | [ghost](scripts/text/ghost/) | x |\n"
         "| 01 | 01 | word-counter | text | [word-counter](scripts/text/word-counter/) | x |\n"
         "\n<!-- INDEX:END -->")
    problems = {(p["code"], p["where"].split(":")[0]): p["message"] for p in iv.check(repo, set())}
    assert "says 9/9 but 2/3" in problems[("index-progress", "README.md")]
    assert problems[("index-link", "README.md")] == (
        "the source link should be scripts/text/line-deduper/")
    stale = [p["message"] for p in iv.check(repo, set()) if p["code"] == "index-stale"]
    assert sorted(stale) == ["'file-sorter' is listed but isn't finished",
                             "'ghost' is listed but isn't in PLAN.md"]
    assert [p["code"] for p in iv.check(repo, set())].count("index-duplicate") == 1


def test_missing_row_and_missing_markers(repo):
    edit(repo, "README.md", "| 01 | 02 | line-deduper | text | [line-deduper](scripts/text/"
         "line-deduper/) | [Try it](x) |\n", "")
    assert ("index-missing", "text/line-deduper") in codes(repo)
    (repo / "README.md").write_text("# no markers here\n", encoding="utf-8")
    assert [c for c, _ in codes(repo)] == ["index-markers"]


def test_ignoring_codes_and_listing_them(repo, capsys):
    make_script(repo, "text", "mystery")
    assert iv.main(["--root", str(repo)]) == 1
    assert "orphan" in capsys.readouterr().out
    assert iv.main(["--root", str(repo), "--ignore", "orphan"]) == 0
    assert iv.main(["--root", str(repo), "--ignore", "nonsense"]) == 2
    assert "Unknown code(s): nonsense" in capsys.readouterr().err
    assert iv.main(["--codes"]) == 0
    listing = capsys.readouterr().out
    assert all(code in listing for code in iv.CODES)


def test_json_output(repo, capsys):
    make_script(repo, "text", "mystery")
    assert iv.main(["--root", str(repo), "--format", "json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data == [{"code": "orphan", "where": "text/mystery",
                     "message": "not listed in PLAN.md (or listed under a different category)"}]


def test_missing_plan_file(tmp_path, capsys):
    assert iv.main(["--root", str(tmp_path)]) == 2
    assert "PLAN.md" in capsys.readouterr().err

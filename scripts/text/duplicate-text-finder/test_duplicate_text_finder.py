import json

import duplicate_text_finder as dtf
import pytest

SHARED = ("Open the settings page, choose the account tab and press the reset button so that "
          "every saved preference returns to its default value.")
NEAR = SHARED.replace("reset button", "restore button").replace("default value", "factory value")
UNIQUE_A = "The garden needs watering twice a week during the hottest months of the summer season."
UNIQUE_B = "Our quarterly meeting covers budget, hiring plans and the roadmap for the next year."


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "a.md").write_text(f"# A\n\n{SHARED}\n\n{UNIQUE_A}\n", encoding="utf-8")
    (tmp_path / "b.md").write_text(f"# B\n\n{UNIQUE_B}\n\n{SHARED}\n", encoding="utf-8")
    (tmp_path / "c.txt").write_text(f"{NEAR}\n\nShort one.\n", encoding="utf-8")
    return tmp_path


def test_paragraphs_skip_headings_and_report_line_numbers():
    text = "# Title\n\nFirst line\nsecond line\n\n\n## Sub\n\nLast one"
    assert dtf.paragraphs(text) == [(3, "First line second line"), (9, "Last one")]


def test_shingles_and_jaccard():
    a = dtf.shingles(dtf.words_of("one two three four"))
    assert a == {("one", "two", "three"), ("two", "three", "four")}
    assert dtf.jaccard(a, a) == 1.0 and dtf.jaccard(a, frozenset()) == 0.0
    assert dtf.shingles(["hi", "there"]) == {("hi", "there")} and dtf.shingles([]) == frozenset()
    b = dtf.shingles(dtf.words_of("two three four five"))
    assert dtf.jaccard(a, b) == pytest.approx(1 / 3)


def test_finds_identical_and_near_duplicates(folder, capsys):
    assert dtf.main([str(folder), "--format", "json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["files"] == 3 and data["paragraphs"] == 5  # short and heading-only ones skipped
    assert len(data["groups"]) == 1
    group = data["groups"][0]
    assert group["exact"] is False and len(group["locations"]) == 3
    names = [loc["file"].replace("\\", "/").rsplit("/", 1)[-1] for loc in group["locations"]]
    assert sorted(names) == ["a.md", "b.md", "c.txt"]
    sims = {loc["file"].replace("\\", "/").rsplit("/", 1)[-1]: loc["similarity"]
            for loc in group["locations"]}
    assert sims["a.md"] == 1.0 and sims["b.md"] == 1.0 and 0.5 <= sims["c.txt"] < 1


def test_exact_only_drops_the_near_copy(folder, capsys):
    assert dtf.main([str(folder), "--exact", "--format", "json"]) == 1
    group = json.loads(capsys.readouterr().out)["groups"][0]
    assert group["exact"] is True and len(group["locations"]) == 2
    assert all(not loc["file"].endswith("c.txt") for loc in group["locations"])


def test_higher_threshold_separates_the_near_copy(folder, capsys):
    assert dtf.main([str(folder), "--threshold", "0.95", "--format", "json"]) == 1
    group = json.loads(capsys.readouterr().out)["groups"][0]
    assert len(group["locations"]) == 2


def test_text_report(folder, capsys):
    assert dtf.main([str(folder)]) == 1
    out = capsys.readouterr().out
    assert "near-duplicate" in out and "1 group(s) of repeated text in 5 paragraphs" in out
    assert "a.md:3" in out.replace("\\", "/")
    assert "% similar)" in out


def test_clean_folder_exits_zero(tmp_path, capsys):
    (tmp_path / "one.txt").write_text(UNIQUE_A, encoding="utf-8")
    (tmp_path / "two.txt").write_text(UNIQUE_B, encoding="utf-8")
    assert dtf.main([str(tmp_path)]) == 0
    assert "No repeated paragraphs found (2 paragraphs in 2 file(s))" in capsys.readouterr().out


def test_repeats_inside_one_file_count(tmp_path, capsys):
    (tmp_path / "x.md").write_text(f"{SHARED}\n\nMiddle part of this one is different text "
                                   f"entirely, honestly.\n\n{SHARED}\n", encoding="utf-8")
    assert dtf.main([str(tmp_path)]) == 1
    assert "x.md:1" in capsys.readouterr().out.replace("\\", "/")


def test_min_words_ignores_short_paragraphs(tmp_path):
    (tmp_path / "x.txt").write_text("Same short line here.\n\nSame short line here.\n",
                                    encoding="utf-8")
    assert dtf.main([str(tmp_path)]) == 0
    assert dtf.main([str(tmp_path), "--min-words", "3"]) == 1


def test_errors(tmp_path, folder, capsys):
    assert dtf.main([str(tmp_path / "missing")]) == 2
    assert dtf.main([str(folder), "--threshold", "0"]) == 2
    assert dtf.main([str(folder), "--min-words", "0"]) == 2
    empty = tmp_path / "empty"
    empty.mkdir()
    assert dtf.main([str(empty)]) == 2
    assert "No text files found" in capsys.readouterr().err

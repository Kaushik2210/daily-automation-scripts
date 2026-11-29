import json

import note_search_index as nsi
import pytest

NOTES = {
    "bread.md": "# Sourdough bread\n\nMix flour, water and salt. Bake the bread until brown.\n",
    "garden.md": "# Garden\n\nPlant tomatoes in spring. Water the beds early.\n",
    "sleep.txt": "Sleep notes\n\nGo to bed at the same time. Drink water, not coffee.\n",
    "skip.csv": "water,1\n",
    ".hidden/secret.md": "# Secret\n\nwater water water\n",
}


@pytest.fixture
def notes(tmp_path):
    for rel, text in NOTES.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


def paths_of(index, query):
    return [index["docs"][int(d)]["path"].replace("\\", "/").rsplit("/", 1)[-1]
            for d, _score, _pos in nsi.search(index, query)]


@pytest.fixture
def index(notes):
    return nsi.build_index(nsi.find_files([str(notes)], nsi.DEFAULT_EXTENSIONS))


def test_only_note_files_are_indexed(index):
    names = sorted(d["path"].replace("\\", "/").rsplit("/", 1)[-1] for d in index["docs"])
    assert names == ["bread.md", "garden.md", "sleep.txt"]


def test_titles_come_from_headings_or_the_file_name(notes, index):
    titles = {d["path"].replace("\\", "/").rsplit("/", 1)[-1]: d["title"]
              for d in index["docs"]}
    assert titles == {"bread.md": "Sourdough bread", "garden.md": "Garden", "sleep.txt": "sleep"}
    assert nsi.title_of("", notes / "no-title_here.md") == "no title here"
    assert nsi.title_of("Just text\n# later heading\n", notes / "a-b.md") == "a b"


def test_words_and_and_or(index):
    assert set(paths_of(index, "water")) == {"bread.md", "garden.md", "sleep.txt"}
    assert paths_of(index, "water bread") == ["bread.md"]
    assert set(paths_of(index, "tomatoes OR coffee")) == {"garden.md", "sleep.txt"}
    assert paths_of(index, "water AND tomatoes") == ["garden.md"]


def test_exclusion_phrase_and_prefix(index):
    assert set(paths_of(index, "water -bread")) == {"garden.md", "sleep.txt"}
    assert paths_of(index, '"same time"') == ["sleep.txt"]
    assert paths_of(index, '"time same"') == []
    assert paths_of(index, "tomat*") == ["garden.md"]
    assert set(paths_of(index, "s*")) == {"bread.md", "garden.md", "sleep.txt"}
    assert set(paths_of(index, '-"same time" water')) == {"bread.md", "garden.md"}


def test_only_negative_or_empty_queries_find_nothing(index):
    assert nsi.search(index, "-water") == []
    assert nsi.search(index, "") == []
    assert nsi.search(index, "   ") == []
    assert paths_of(index, "nonexistent") == []


def test_ranking_prefers_more_and_title_matches(index):
    # "bread" is in the title and the text of bread.md only.
    assert paths_of(index, "bread") == ["bread.md"]
    ranked = nsi.search(index, "water OR bread")
    scores = [s for _d, s, _p in ranked]
    assert scores == sorted(scores, reverse=True)
    assert index["docs"][int(ranked[0][0])]["title"] == "Sourdough bread"


def test_snippet_marks_matches_and_drops_heading_marks(notes):
    text = (notes / "bread.md").read_text(encoding="utf-8")
    out = nsi.snippet(text, {"bread"}, 60)
    assert "*bread*" in out and "#" not in out
    assert nsi.snippet("no match here at all", {"zzz"}, 10) == "no match h..."


def test_saved_index_round_trip_and_staleness(notes, tmp_path, capsys):
    saved = tmp_path / "idx.json"
    assert nsi.main([str(notes), "--save-index", str(saved)]) == 0
    assert "Indexed 3 note(s)" in capsys.readouterr().out
    assert nsi.main([str(notes), "--save-index", str(saved)]) == 1  # no overwrite
    assert "--force" in capsys.readouterr().err
    assert nsi.main(["--index", str(saved), "-q", "tomatoes"]) == 0
    captured = capsys.readouterr()
    assert "Garden" in captured.out and captured.err == ""
    (notes / "garden.md").write_text("# Garden\n\nChanged and longer text now.\n", encoding="utf-8")
    assert nsi.main(["--index", str(saved), "-q", "tomatoes"]) == 0
    assert "1 indexed file(s) changed" in capsys.readouterr().err


def test_json_output_and_exit_codes(notes, capsys):
    assert nsi.main([str(notes), "-q", "bread", "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data[0]["title"] == "Sourdough bread" and "*bread*" in data[0]["snippet"]
    assert nsi.main([str(notes), "-q", "nothing-like-this"]) == 1
    assert "No notes match" in capsys.readouterr().out


def test_limit(notes, capsys):
    assert nsi.main([str(notes), "-q", "water", "--limit", "1", "--format", "json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 1


def test_errors(notes, tmp_path, capsys):
    assert nsi.main([str(tmp_path / "missing"), "-q", "x"]) == 1
    assert nsi.main([]) == 1
    assert nsi.main([str(notes)]) == 1  # nothing to do without a query
    empty = tmp_path / "empty"
    empty.mkdir()
    assert nsi.main([str(empty), "-q", "x"]) == 1
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert nsi.main(["--index", str(bad), "-q", "x"]) == 1
    wrong = tmp_path / "wrong.json"
    wrong.write_text('{"version": 99}', encoding="utf-8")
    assert nsi.main(["--index", str(wrong), "-q", "x"]) == 1
    assert nsi.main([str(notes), "-q", "x", "--limit", "0"]) == 1
    assert "not an index made by this tool" in capsys.readouterr().err

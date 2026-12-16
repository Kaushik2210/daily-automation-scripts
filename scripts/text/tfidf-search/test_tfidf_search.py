import json
import math
from collections import Counter

import pytest
import tfidf_search as ts

DOCS = {
    "bread.txt": "Sourdough bread needs flour, water and a lively starter. Bake the bread hot.",
    "garden.txt": "Tomatoes grow in the garden. Water the garden beds early in the morning.",
    "run.txt": "Running plan: run three times a week and rest after each long run.",
    "other.log": "bread bread bread",
}


@pytest.fixture
def folder(tmp_path):
    for name, text in DOCS.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    return tmp_path


def test_stemmer_handles_common_endings():
    words = ("running", "cities", "plans", "baked", "glass", "sing", "red")
    assert [ts.stem(w) for w in words] == ["run", "city", "plan", "bak", "glass", "sing", "red"]
    assert ts.stem("stopped") == "stop" and ts.stem("hopping") == "hop"


def test_terms_drop_stop_words_numbers_and_short_words():
    assert ts.terms("The 3 cats and a dog's bowl, x!") == ["cat", "dog", "bowl"]
    assert "the" in ts.terms("the cat", keep_stopwords=True)


def test_idf_gives_rare_words_more_weight():
    docs = [Counter(["bread", "water"]), Counter(["water"]), Counter(["water", "garden"])]
    idf = ts.idf_table(docs)
    assert idf["bread"] > idf["water"] and idf["garden"] == idf["bread"]
    assert math.isclose(idf["water"], 1.0)  # in every document: log(1) + 1


def test_vectors_are_unit_length_and_ignore_unknown_words():
    vec = ts.vector(Counter(["a", "a", "b", "zzz"]), {"a": 1.5, "b": 2.0})
    assert math.isclose(sum(v * v for v in vec.values()), 1.0)
    assert "zzz" not in vec and ts.vector(Counter(["zzz"]), {"a": 1.0}) == {}


def test_rank_orders_by_similarity_and_explains(folder):
    docs = [(n, Counter(ts.terms(t))) for n, t in DOCS.items() if n.endswith(".txt")]
    results = ts.rank(docs, Counter(ts.terms("how to bake bread with flour")))
    assert [r["path"] for r in results] == ["bread.txt"]
    assert {t for t, _w in results[0]["terms"]} == {"bake", "bread", "flour"}
    water = ts.rank(docs, Counter(ts.terms("water")))
    assert {r["path"] for r in water} == {"bread.txt", "garden.txt"}
    assert all(0 < r["score"] <= 1 for r in water)


def test_cli_query_and_extension_filter(folder, capsys):
    assert ts.main([str(folder), "-q", "bread flour"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 1 and "bread.txt" in out[0] and "[matched: " in out[0]
    assert "other.log" not in out[0]  # .log files aren't read by default
    assert ts.main([str(folder), "-q", "bread", "--ext", "log", "--format", "json"]) == 0
    assert [r["path"].endswith("other.log") for r in json.loads(capsys.readouterr().out)] == [True]


def test_like_finds_similar_documents_and_leaves_the_file_out(folder, capsys):
    (folder / "bread2.txt").write_text("Bake sourdough bread with a starter and flour.",
                                       encoding="utf-8")
    assert ts.main([str(folder), "--like", str(folder / "bread.txt"), "--format", "json"]) == 0
    names = [name_of(r["path"]) for r in json.loads(capsys.readouterr().out)]
    assert names[0] == "bread2.txt" and "bread.txt" not in names


def name_of(path):
    return path.replace("\\", "/").rsplit("/", 1)[-1]


def test_top_min_score_and_explain(folder, capsys):
    assert ts.main([str(folder), "-q", "water bread", "--top", "1", "--explain", "1",
                    "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data) == 1 and len(data[0]["terms"]) == 1
    assert ts.main([str(folder), "-q", "water", "--min-score", "0.99"]) == 1
    assert "No documents match" in capsys.readouterr().out


def test_errors(folder, tmp_path, capsys):
    assert ts.main([str(folder)]) == 1  # no query
    assert ts.main([str(folder), "-q", "x y", "--like", str(folder / "bread.txt")]) == 1
    assert ts.main([str(folder), "-q", "the and of"]) == 1
    assert "no searchable words" in capsys.readouterr().err
    assert ts.main([str(tmp_path / "missing"), "-q", "bread"]) == 1
    assert ts.main([str(folder), "-q", "bread", "--top", "0"]) == 1
    empty = tmp_path / "empty"
    empty.mkdir()
    assert ts.main([str(empty), "-q", "bread"]) == 1
    assert ts.main([str(folder), "--like", str(folder / "nope.txt")]) == 1

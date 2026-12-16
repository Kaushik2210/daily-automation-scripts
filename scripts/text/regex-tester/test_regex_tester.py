import json
import re
import time

import pytest
import regex_tester as rt

EMAILS = "mail ann@site.com or bob@shop.com now"
EMAIL_RE = r"(?P<user>\w+)@(\w+)\.com"


def run(capsys, *argv):
    code = rt.main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_matches_groups_positions(capsys):
    code, out, _ = run(capsys, EMAIL_RE, "--text", EMAILS, "--format", "json")
    assert code == 0
    data = json.loads(out)
    first, second = data["matches"]
    assert (first["text"], first["start"], first["end"]) == ("ann@site.com", 5, 17)
    assert first["groups"] == [
        {"group": 1, "name": "user", "text": "ann", "span": [5, 8]},
        {"group": 2, "name": None, "text": "site", "span": [9, 13]}]
    assert second["text"] == "bob@shop.com" and second["column"] == 22
    assert data["replaced"] is None and data["truncated"] is False


def test_text_report_marks_matches_and_shows_replacement(capsys):
    code, out, _ = run(capsys, EMAIL_RE, "--text", EMAILS, "--replace", r"\g<user> at \2")
    assert code == 0
    assert "2 match(es) for" in out and "group 1 (user): 'ann'" in out
    assert "mail [[ann@site.com]] or [[bob@shop.com]] now" in out
    assert out.rstrip().endswith("mail ann at site or bob at shop now")


def test_line_and_column_with_multiline_flag(capsys):
    code, out, _ = run(capsys, r"^\w+", "--text", "one two\nthree", "--flags", "m",
                       "--format", "json")
    assert code == 0
    lines = [(m["text"], m["line"], m["column"]) for m in json.loads(out)["matches"]]
    assert lines == [("one", 1, 1), ("three", 2, 1)]
    assert rt.line_col("ab\ncd", 4) == (2, 2)


def test_flags(capsys):
    assert run(capsys, "hello", "--text", "HELLO")[0] == 1
    assert run(capsys, "hello", "--text", "HELLO", "--flags", "i")[0] == 0
    assert run(capsys, "a.b", "--text", "a\nb")[0] == 1
    assert run(capsys, "a.b", "--text", "a\nb", "--flags", "s")[0] == 0
    code, _, err = run(capsys, "x", "--text", "x", "--flags", "q")
    assert code == 2 and "Unknown flag 'q'" in err


def test_no_matches_exit_one(capsys):
    code, out, _ = run(capsys, r"\d+", "--text", "no digits here")
    assert code == 1 and out.strip() == "No matches."


def test_max_matches_truncates(capsys):
    code, out, _ = run(capsys, "a", "--text", "a" * 10, "--max-matches", "3", "--format", "json")
    data = json.loads(out)
    assert code == 0 and len(data["matches"]) == 3 and data["truncated"] is True
    _, out, _ = run(capsys, "a", "--text", "aaaa", "--max-matches", "2")
    assert "2+ match(es)" in out and "more matches not shown" in out


def test_empty_matches_are_marked():
    regex = re.compile(r"x*")
    matches, _ = rt.collect(regex, "ab", 10)
    assert [m["start"] for m in matches] == [0, 1, 2]
    assert rt.mark("ab", matches) == "[[]]a[[]]b[[]]"


@pytest.mark.parametrize("pattern", [r"(a+)+$", r"(a*)*b", r"(\d+\s*)*x", r"(a|b+)*c",
                                     r"((ab)+c*)+$"])
def test_exponential_patterns_are_refused_quickly(pattern, capsys):
    start = time.time()
    code, _, err = run(capsys, pattern, "--text", "a" * 40 + "!")
    assert code == 2 and "Refusing to run" in err and "--allow-slow" in err
    assert time.time() - start < 2


@pytest.mark.parametrize("pattern", [r"(ab)+c", r"(a|b)*c", r"\w+@\w+", r"(\d{1,3}\.){3}\d+",
                                     r"(a+){2}b", r"(?:foo|bar)+"])
def test_ordinary_patterns_are_allowed(pattern):
    assert rt.check_pattern(pattern, 0) == []


def test_allow_slow_runs_it_on_safe_input(capsys):
    code, out, _ = run(capsys, r"(a+)+$", "--text", "aaa", "--allow-slow")
    assert code == 0 and "'aaa'" in out


def test_invalid_pattern_and_replacement(capsys):
    code, _, err = run(capsys, "[a", "--text", "x")
    assert code == 2 and "Invalid pattern: unterminated character set at position 0" in err
    code, _, err = run(capsys, "(a)", "--text", "a", "--replace", r"\5")
    assert code == 2 and "Invalid replacement" in err


def test_text_sources(tmp_path, capsys):
    path = tmp_path / "t.txt"
    path.write_text("alpha beta", encoding="utf-8")
    assert run(capsys, "beta", "--file", str(path))[0] == 0
    assert run(capsys, "beta")[0] == 2
    assert run(capsys, "beta", "--text", "x", "--file", str(path))[0] == 2
    assert run(capsys, "beta", "--file", str(tmp_path / "missing.txt"))[0] == 2
    big = tmp_path / "big.txt"
    big.write_text("x" * (rt.MAX_INPUT + 1), encoding="utf-8")
    code, _, err = run(capsys, "x", "--file", str(big))
    assert code == 2 and "limit is 1,000,000" in err
    assert run(capsys, "x", "--text", "x", "--max-matches", "0")[0] == 2

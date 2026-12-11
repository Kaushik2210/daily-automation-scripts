from line_deduper import dedupe_lines, main


def test_keeps_first_occurrence_in_order():
    assert dedupe_lines(["b", "a", "b", "c", "a"]) == ["b", "a", "c"]


def test_ignore_case():
    assert dedupe_lines(["Apple", "apple", "Pear"], ignore_case=True) == ["Apple", "Pear"]


def test_strip_whitespace():
    assert dedupe_lines(["x", " x ", "y"], strip=True) == ["x", "y"]
    assert dedupe_lines(["x", " x "]) == ["x", " x "]


def test_cli_output_file(tmp_path):
    src = tmp_path / "in.txt"
    out = tmp_path / "out.txt"
    src.write_text("one\ntwo\none\n")
    main([str(src), "-o", str(out)])
    assert out.read_text() == "one\ntwo\n"
    assert src.read_text() == "one\ntwo\none\n"


def test_missing_file_or_folder_gives_a_clear_error(tmp_path, capsys):
    import pytest
    from line_deduper import main as run

    for target in (tmp_path / "nope.txt", tmp_path):
        with pytest.raises(SystemExit) as stop:
            run([str(target)])
        assert stop.value.code == 2
        assert "not a file" in capsys.readouterr().err


def test_non_utf8_input_gives_a_clear_error(tmp_path, capsys):
    import pytest
    from line_deduper import main as run

    bad = tmp_path / "bad.txt"
    bad.write_bytes(b"name,city\nJos\xe9,M\xfcnchen\n")
    with pytest.raises(SystemExit) as stop:
        run([str(bad)])
    assert stop.value.code == 2
    assert "UTF-8" in capsys.readouterr().err

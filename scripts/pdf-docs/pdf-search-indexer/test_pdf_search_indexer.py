import json

import pdf_search_indexer as psi
import pytest
from pypdf import PdfWriter


def make_pdf(path, pages):
    """A tiny valid PDF with one text line per page (pages is a list of strings)."""
    count = len(pages)
    objs = {1: "<< /Type /Catalog /Pages 2 0 R >>",
            2: f"<< /Type /Pages /Kids [{' '.join(f'{4 + 2 * i} 0 R' for i in range(count))}] "
               f"/Count {count} >>",
            3: "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"}
    for i, text in enumerate(pages):
        pid = 4 + 2 * i
        safe = text.replace("(", "[").replace(")", "]")
        stream = f"BT /F1 12 Tf 20 250 Td ({safe}) Tj ET"
        objs[pid] = ("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 300] "
                     f"/Contents {pid + 1} 0 R /Resources << /Font << /F1 3 0 R >> >> >>")
        objs[pid + 1] = f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream"
    out, offsets = bytearray(b"%PDF-1.4\n"), {}
    for n in sorted(objs):
        offsets[n] = len(out)
        out += f"{n} 0 obj\n{objs[n]}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {max(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{offsets[n]:010d} 00000 n \n".encode() for n in range(1, max(objs) + 1))
    out += f"trailer\n<< /Size {max(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))


@pytest.fixture
def folder(tmp_path):
    make_pdf(tmp_path / "invoices.pdf", ["Invoice 1042 from Acme for hosting",
                                         "Invoice 1043 from Blue Sky, total due 89"])
    (tmp_path / "sub").mkdir()
    make_pdf(tmp_path / "sub" / "notes.pdf", ["Meeting notes about the hosting budget"])
    make_pdf(tmp_path / "cafe.pdf", ["The cafe menu lists tea and coffee"])
    return tmp_path


def names(hits):
    return [(h["file"].replace("\\", "/").rsplit("/", 1)[-1], h["page"]) for h in hits]


def test_fold_removes_case_accents_and_extra_space():
    assert psi.fold("  Café   MENU\n") == "cafe menu"


def test_parse_query_words_and_phrases():
    assert psi.parse_query('Hosting "total  due" x') == ["hosting", "total due", "x"]
    assert psi.parse_query("   ") == []


def test_search_all_words_must_be_on_the_same_page(folder):
    corpus, _ = psi.build(psi.find_pdfs([str(folder)]), None)
    hits = psi.search(corpus, ["invoice", "hosting"], False, 80)
    assert names(hits) == [("invoices.pdf", 1)]
    assert names(psi.search(corpus, ["invoice", "hosting"], True, 80))[:1] == [("invoices.pdf", 1)]
    assert len(psi.search(corpus, ["hosting"], True, 80)) == 2
    assert psi.search(corpus, ["acme", "budget"], False, 80) == []


def test_phrases_and_accent_folding(folder):
    corpus, _ = psi.build(psi.find_pdfs([str(folder)]), None)
    assert names(psi.search(corpus, ["total due"], False, 80)) == [("invoices.pdf", 2)]
    assert psi.search(corpus, ["due total"], False, 80) == []
    accented = {"x.pdf": {"pages": ["The café menu, with RÉSUMÉ notes"]}}
    hit = psi.search(accented, psi.parse_query("cafe resume"), False, 80)
    assert names(hit) == [("x.pdf", 1)] and "café menu" in hit[0]["snippet"]


def test_snippet_is_centred_on_the_match():
    text = "word " * 40 + "needle " + "word " * 40
    out = psi.snippet(text, ["needle"], 60)
    assert "needle" in out and out.startswith("...") and out.endswith("...")
    assert psi.snippet("short text", ["absent"], 60) == "short text"


def test_cli_text_and_json(folder, capsys):
    assert psi.main([str(folder), "-q", "hosting"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Searched 3 PDF(s).") and "page 1" in out and "(1 match(es))" in out
    assert psi.main([str(folder), "-q", "hosting", "--format", "json", "--limit", "1"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["searched"] == 3 and data["hits"] == 2 and len(data["results"]) == 1
    assert psi.main([str(folder), "-q", "zebra"]) == 1
    assert "No page matches: zebra" in capsys.readouterr().out


def test_cache_reuses_unchanged_files_and_rereads_changed_ones(folder, tmp_path, capsys):
    cache = tmp_path / "cache.json"
    args = [str(folder), "-q", "hosting", "--cache", str(cache)]
    assert psi.main(args) == 0
    assert "(3 read, 0 from the cache)" in capsys.readouterr().out
    assert psi.main(args) == 0
    assert "(0 read, 3 from the cache)" in capsys.readouterr().out
    make_pdf(folder / "cafe.pdf", ["Now the menu mentions hosting too, with a longer line"])
    assert psi.main(args) == 0
    out = capsys.readouterr().out
    assert "(1 read, 2 from the cache)" in out and out.count("page ") >= 3


def test_cache_must_be_ours(folder, tmp_path, capsys):
    other = tmp_path / "other.json"
    other.write_text('{"something": "else"}', encoding="utf-8")
    assert psi.main([str(folder), "-q", "x", "--cache", str(other)]) == 2
    assert "isn't a cache made by this tool" in capsys.readouterr().err
    assert other.read_text(encoding="utf-8") == '{"something": "else"}'


def test_unreadable_and_textless_pdfs_are_reported(tmp_path, capsys):
    (tmp_path / "broken.pdf").write_bytes(b"this is not a pdf")
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    with (tmp_path / "blank.pdf").open("wb") as handle:
        writer.write(handle)
    make_pdf(tmp_path / "ok.pdf", ["hello there"])
    assert psi.main([str(tmp_path), "-q", "hello"]) == 0
    captured = capsys.readouterr()
    assert "Skipped" in captured.err and "broken.pdf" in captured.err
    assert "blank.pdf has no text to search" in captured.err
    assert "Searched 2 PDF(s)." in captured.out


def test_errors(tmp_path, capsys):
    assert psi.main([str(tmp_path / "missing"), "-q", "x"]) == 2
    assert psi.main([str(tmp_path), "-q", "x"]) == 2  # no PDFs
    assert "No PDF files found" in capsys.readouterr().err
    assert psi.main([str(tmp_path), "-q", "   "]) == 2
    make_pdf(tmp_path / "a.pdf", ["x"])
    assert psi.main([str(tmp_path), "-q", "x", "--limit", "0"]) == 2

# pdf-search-indexer

## Purpose
Search the text inside many PDF files at once. For every page that matches you get the file name,
the page number and a short snippet, with the best matches first. Useful for a folder of
manuals, invoices or papers where you remember a phrase but not which file it was in.

## Install
```
pip install -r requirements.txt
```
Needs Python 3.11+ and `pypdf`.

## Usage
```
python pdf_search_indexer.py manuals/ -q "reset button"
python pdf_search_indexer.py invoices/ reports/q3.pdf -q "hosting 2026"
python pdf_search_indexer.py manuals/ -q 'warranty "service centre"' --any
python pdf_search_indexer.py manuals/ -q error --cache pdf-text.json --format json
```

- **Query:** every word must appear on the page (use `--any` if one is enough). Put a phrase in
  quotes to match the words in that order. Capital letters and accents are ignored, so `cafe`
  finds `Café`.
- **Folders** are searched including sub-folders; hidden folders are skipped.
- **Ranking:** pages with more matches come first. Show more with `--limit`, and change the
  snippet size with `--snippet`.
- **`--cache FILE`** saves the extracted text in a JSON file. The next search only reads PDFs that
  are new or changed, which makes repeat searches over a big folder nearly instant. The cache file
  is created or updated by the tool; it refuses to touch a file that isn't one of its own caches.
- **Exit codes:** 0 when something matched, 1 for no match, 2 for a usage problem.

## Example
`report.pdf handbook.pdf scan_0001.pdf scan_0002.pdf --query invoice`

```
Searched 4 PDF(s).
scan_0002.pdf  page 1  (2 match(es))
    Blue Sky Hosting Invoice Number: BS-7781 Invoice date: 12/02/2026 Amount due: 89.00
scan_0001.pdf  page 1  (1 match(es))
    ACME Supplies Ltd Invoice No: INV-1042 Date: 2026-01-15 Total: $230.50
```

## Notes
- It reads the text layer of a PDF. Scanned pages that are only pictures have nothing to search;
  the tool warns when a whole PDF has no text (run it through OCR first).
- Password-protected PDFs that need a password, and damaged ones, are skipped with a message and
  the rest are still searched.
- Text extraction is only as good as the PDF; columns and tables can come out in an odd order, so a
  phrase split across a column break may not match.

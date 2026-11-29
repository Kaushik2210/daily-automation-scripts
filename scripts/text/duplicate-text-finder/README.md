# duplicate-text-finder

## Purpose
Find paragraphs that appear more than once across a set of text or markdown files, including ones
that were copied and then lightly edited. Handy for docs that have drifted apart, repeated
boilerplate, or notes pasted into several places.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
python duplicate_text_finder.py docs/
python duplicate_text_finder.py docs/ notes/ --threshold 0.7
python duplicate_text_finder.py docs/ --exact                 # only identical paragraphs
python duplicate_text_finder.py docs/ --min-words 15 --format json
```

- **Paragraphs** are blocks separated by blank lines. Heading-only blocks and paragraphs shorter
  than `--min-words` (default 8) are ignored.
- **Similarity** is the share of three-word phrases two paragraphs have in common, from 0 to 1.
  The default `--threshold 0.5` catches a paragraph with a word or two changed; raise it for
  stricter matching. Capital letters and punctuation don't matter.
- Paragraphs are grouped, so three copies show up as one group listing `file:line` for each, with
  the similarity of each copy to the first one.
- **Files:** `.md`, `.txt`, `.markdown` and `.rst`, including sub-folders (use `--ext` to add
  types). Repeats inside a single file count too.
- **Exit code:** 1 when repeated text is found, 0 when there is none, 2 for a usage problem, so it
  can be used as a check in a build.

## Example
`dup-demo`

```
1. near-duplicate, 34 words: If something goes wrong during installation, check that you have Python 3.11 or newer,...
   dup-demo\a.md:5
   dup-demo\b.md:5  (68% similar)
   dup-demo\c.txt:3  (100% similar)
2. identical, 37 words: To install the tool, download the latest release from the project page, unpack the arch...
   dup-demo\a.md:3
   dup-demo\b.md:3  (100% similar)

2 group(s) of repeated text in 7 paragraphs from 3 file(s).
```

## Notes
- Word order matters: the same words in a different order are not counted as a duplicate.
- Only paragraphs that share at least one three-word phrase are ever compared, so large folders
  stay fast.
- Files are only read, never changed.

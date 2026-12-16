# note-search-index

## Purpose
Search a folder of notes the way you would a small search engine: type a few words and get the
best-matching notes first, each with a snippet showing where the words appear. Everything runs on
your computer, with no database or server.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
python note_search_index.py notes/ -q "sourdough starter"
python note_search_index.py notes/ other-notes/ -q 'water -bread'
python note_search_index.py notes/ --save-index notes.idx.json          # build once, search later
python note_search_index.py --index notes.idx.json -q '"same time"'
python note_search_index.py notes/ -q "plan*" --format json --limit 5
```

- **Query words:** `a b` finds notes with both words, `a OR b` finds either, `"a phrase"` needs
  the words side by side, `plan*` matches any word that starts with `plan`, and `-word` leaves out
  notes that contain it. Capital letters don't matter.
- **Ranking:** notes where the words appear more often come first, rare words count for more than
  common ones, and a word in the title counts extra.
- **Which files:** `.md`, `.txt` and `.markdown` files, found in sub-folders too (folders starting
  with `.` are skipped). Use `--ext .rst` (repeatable) to index other types. A note's title is its
  first `#` heading, or else its file name.
- **Saved index:** `--save-index FILE` writes a JSON index (add `--force` to replace one). Searching
  with `--index` is fast on big folders, and it warns if any note changed since the index was made,
  so rebuild it when you see that.
- Exit code is 1 when nothing matches, so a script can check.

## Example
`notes-corpus --query "water -bread"`

```
1. Running plan  (notes-corpus\running-plan.md)  score 0.73
   ... and rest after the long run. Drink *water*, stretch the legs and sleep well before race day.
2. Sleep notes  (notes-corpus\sleep.md)  score 0.688
   ...ed and keep the room cool and dark. *Water* and a short walk in the evening help too.
```

## Notes
- Words are lower-cased and split on anything that isn't a letter or digit, so accents and other
  alphabets work, but there is no stemming (`run` won't find `running`; use `run*`).
- Snippets put the matching words between `*stars*`.
- The index is a plain JSON file you can delete at any time; the notes are never changed.

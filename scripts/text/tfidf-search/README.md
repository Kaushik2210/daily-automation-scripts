# tfidf-search

## Purpose
Rank the documents in a folder by how well they match what you're looking for, and show which
words made each one match. It also works the other way: point it at one document and it finds the
others most like it. TF-IDF is the classic way to make rare, telling words count for more than
everyday ones.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
python tfidf_search.py notes/ -q "how to bake bread with flour"
python tfidf_search.py notes/ other/ -q "running races" --top 3
python tfidf_search.py articles/ --like articles/solar.txt          # more documents like this one
python tfidf_search.py notes/ -q water --format json --min-score 0.1
```

- **Score:** a number from 0 to 1 (cosine similarity). Higher means a closer match; 1 would mean
  the same words in the same proportions. Only documents sharing at least one word are listed.
- **Words:** lower-cased, with common words like "the" and "and" ignored and a light stemmer
  that treats `run`, `running` and `runs` as one word.
- **`[matched: ...]`** lists the words that added the most to the score (change how many with
  `--explain N`, or `0` to hide them).
- **Files:** `.md`, `.txt`, `.markdown` and `.rst` files, including sub-folders (add types with
  `--ext`). The `--like` file itself is left out of its own results.
- Exit code is 1 when nothing matches.

## Example
`articles --like articles/solar.txt`

```
1. 0.249  articles\batteries.txt  - Batteries store electricity for later. Battery prices keep falling, an  [matched: solar, battery, store]
2. 0.129  articles\wind.txt  - Wind turbines turn moving air into electricity. Offshore wind farms ar  [matched: farm, energy, turn]
```

## Notes
- It compares the words themselves, not their meaning, so synonyms (`car` and `automobile`) don't
  match. For exact phrases, `-word` filters and prefix search, see `note-search-index`.
- The weights are recalculated on every run from the documents you give it, so scores aren't
  comparable between different folders.
- The whole folder is read into memory; that's fine for thousands of notes, not millions.

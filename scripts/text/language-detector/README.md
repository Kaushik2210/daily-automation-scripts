# language-detector

## Purpose
Guess which language a piece of text is written in, with no internet and no downloads. It looks at
the writing system first (Cyrillic, Greek, Arabic, Hebrew, Thai, Korean, Japanese, Chinese,
Devanagari) and, for languages that share the Latin alphabet, at which very common words and
accented letters appear.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
python language_detector.py notes.txt
python language_detector.py --text "Bonjour tout le monde, comment allez-vous ?"
python language_detector.py mixed.txt --per-line          # one answer per line
python language_detector.py a.txt b.txt --format json
python language_detector.py notes.txt --min-confidence 0.6
```

- **Recognised:** English, Spanish, French, German, Portuguese, Italian, Dutch, Swedish, Polish,
  Turkish, Indonesian, Russian, Ukrainian, Belarusian, Greek, Arabic, Persian, Urdu, Hebrew,
  Japanese, Chinese, Korean, Thai and Hindi.
- The confidence for a Latin-script text is the share of the evidence that points to the best
  language, so a text that is close to two languages gets a lower number and lists the runner-up
  under "also".
- Text that is too short (a word or two), only digits, or in a language it doesn't know is reported
  as `unknown`, and the exit code is 1 so a script can notice.
- `--per-line` is handy for a file that mixes languages, one per line.

## Example
`--per-line lang-samples.txt`

```
lang-samples.txt:1 English      83%  'The quick brown fox jumps over the lazy dog, and t'  (also: Dutch 8%, Polish 8%)
lang-samples.txt:2 Spanish      64%  'El rápido zorro marrón salta sobre el perro perezo'  (also: Italian 18%, French 9%)
lang-samples.txt:3 French       61%  'Le renard brun rapide saute par-dessus le chien pa'  (also: Italian 22%, Spanish 17%)
lang-samples.txt:4 German       68%  'Der schnelle braune Fuchs springt über den faulen '  (also: Swedish 13%, English 6%)
lang-samples.txt:5 Portuguese   40%  'A rápida raposa marrom pula sobre o cão preguiçoso'  (also: Spanish 23%, Italian 11%)
lang-samples.txt:6 Italian      47%  'La veloce volpe marrone salta sopra il cane pigro '  (also: Spanish 20%, French 13%)
lang-samples.txt:7 Dutch        38%  'De snelle bruine vos springt over de luie hond en '  (also: Spanish 12%, French 12%)
lang-samples.txt:8 Swedish      68%  'Den snabba bruna räven hoppar över den lata hunden'  (also: German 32%)
lang-samples.txt:9 Polish       34%  'Szybki brązowy lis przeskakuje nad leniwym psem, a'  (also: Portuguese 19%, English 9%)
lang-samples.txt:10 Turkish      60%  'Hızlı kahverengi tilki tembel köpeğin üzerinden at'  (also: German 24%, Swedish 16%)
lang-samples.txt:11 Indonesian  100%  'Rubah coklat yang cepat melompati anjing yang mala'
lang-samples.txt:12 Russian     100%  'Быстрая коричневая лиса прыгает через ленивую соба'
lang-samples.txt:13 Greek       100%  'Η γρήγορη καφέ αλεπού πηδά πάνω από τον τεμπέλη σκ'
lang-samples.txt:14 Arabic      100%  'الثعلب البني السريع يقفز فوق الكلب الكسول ثم يعود '
lang-samples.txt:15 Hebrew      100%  'השועל החום המהיר קופץ מעל הכלב העצלן ואחר כך חוזר '
lang-samples.txt:16 Japanese    100%  '素早い茶色の狐は怠け者の犬を飛び越えて、友達と一緒に森へ帰ります。'
lang-samples.txt:17 Chinese     100%  '敏捷的棕色狐狸跳过了懒惰的狗，然后和朋友们一起回到森林里。'
lang-samples.txt:18 Korean      100%  '빠른 갈색 여우가 게으른 개를 뛰어넘고 친구들과 함께 숲으로 돌아갑니다.'
lang-samples.txt:19 Thai        100%  'สุนัขจิ้งจอกสีน้ำตาลที่ว่องไวกระโดดข้ามสุนัขขี้เกี'
lang-samples.txt:20 Hindi       100%  'तेज़ भूरी लोमड़ी आलसी कुत्ते के ऊपर कूदती है और फि'
lang-samples.txt:21 unknown       0%  'ok'
lang-samples.txt:22 unknown       0%  '12345 67890'
```

## Notes
- This is a simple heuristic, not a trained model. It is reliable on a sentence or more, less so on
  short fragments, names or text that mixes several languages.
- Closely related languages (Spanish and Portuguese, Spanish and Italian) are the hardest to separate.
- The word lists are plain text near the top of the script if you want to add a language.

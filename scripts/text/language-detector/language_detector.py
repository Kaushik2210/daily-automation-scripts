"""Guess the language of a text from its writing system and its most common words."""
# ruff: noqa: SIM905  (the word lists are easier to read and edit as plain text than as a list)
import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

NAMES = {"en": "English", "es": "Spanish", "fr": "French", "de": "German", "pt": "Portuguese",
         "it": "Italian", "nl": "Dutch", "sv": "Swedish", "pl": "Polish", "tr": "Turkish",
         "id": "Indonesian", "ru": "Russian", "uk": "Ukrainian", "be": "Belarusian", "el": "Greek",
         "ar": "Arabic", "fa": "Persian", "ur": "Urdu", "he": "Hebrew", "ja": "Japanese",
         "zh": "Chinese", "ko": "Korean", "th": "Thai", "hi": "Hindi"}

STOPWORDS = {
    "en": "the of and to in is that it for was on are as with his they at be this from have or by "
          "one had not but what all were when we there can an your which their said if do will "
          "each about how up out them then she many some so these would other into has more her "
          "two like him see time could no make than first been its who now people my made over "
          "did down only way find use may water long little very after".split(),
    "es": "de la que el en y a los se del las un por con no una su para es al lo como más pero "
          "sus le ya o este sí porque esta entre cuando muy sin sobre también me hasta hay donde "
          "quien desde todo nos durante todos uno les ni contra otros ese eso ante ellos e esto "
          "antes algunos qué unos yo otro otras otra él tanto esa estos mucho nada ella".split(),
    "fr": "de la le et les des en un du une que est pour qui dans a par plus pas au sur ne se ce "
          "il sont avec ou mais comme on son cette nous vous leur ses être fait elle aux ont "
          "aussi tout bien même sans deux entre sous peut y très après avant où ces dont puis "
          "retourne".split(),
    "de": "der die und in den von zu das mit sich des auf für ist im dem nicht ein eine als auch "
          "es an werden aus er hat dass sie nach wird bei einer um am sind noch wie einem über "
          "einen so zum war haben nur oder aber vor zur bis mehr durch man sein wurde sei dann "
          "seinen".split(),
    "pt": "de a o que e do da em um para é com não uma os no se na por mais as dos como mas foi "
          "ao ele das tem à seu sua ou ser quando muito há nos já está eu também só pelo pela até "
          "isso ela entre era depois sem mesmo aos ter seus quem nas me esse eles estão você "
          "tinha foram essa num nem suas meu às minha têm numa pelos elas havia seja qual será "
          "nós".split(),
    "it": "di e il la che è per un in a non una sono mi si da ho ma lo ha le cosa con come io ci "
          "più anche questo suo qui se del della dei gli nel alla al sul tutti loro molto sua poi "
          "dove nel suoi".split(),
    "nl": "de van een het en in is dat op te zijn met voor niet aan er ook als maar om dan bij "
          "nog uit door worden naar wordt over heeft deze hij zich kan werd tot meer was haar ze "
          "zou of wat hun dit al jaar daarna".split(),
    "sv": "och i att det som en på är av för med den till inte har de ett om vi men var jag sig "
          "så kan från ska eller när vid också hans efter mycket sin under blir då hon man mot "
          "där ut sedan".split(),
    "pl": "i w nie na się z do to że jest jak ale po co tak za od czy o przez dla przy lub tylko "
          "już być też bardzo jego był które ma są ich tego a".split(),
    "tr": "ve bir bu da için çok ile de ne gibi daha olarak olan var ama en o kadar sonra ben ki "
          "mi ise ya her şey değil".split(),
    "id": "yang dan di dengan untuk dari dalam tidak ini itu akan pada juga saya ke karena ada "
          "mereka lebih bisa atau oleh sudah seperti kita telah lalu".split()}

# Letters that point strongly to one language among the Latin-script ones.
HINTS = {"es": "ñ¿¡", "fr": "çœêèùâîôû", "de": "ßäöü", "pt": "ãõç", "it": "ìòù", "sv": "åäö",
         "pl": "ąćęłńśźż", "tr": "ığşİ", "nl": "ĳ"}

RANGES = [  # (first, last, language when this writing system dominates)
    (0x0400, 0x04FF, "ru"), (0x0370, 0x03FF, "el"), (0x1F00, 0x1FFF, "el"),
    (0x0600, 0x06FF, "ar"), (0x0750, 0x077F, "ar"), (0x0590, 0x05FF, "he"),
    (0x0900, 0x097F, "hi"), (0x0E00, 0x0E7F, "th"), (0xAC00, 0xD7AF, "ko"),
    (0x1100, 0x11FF, "ko"), (0x3040, 0x30FF, "ja"), (0x4E00, 0x9FFF, "zh")]
UKRAINIAN, BELARUSIAN = set("їєґ"), set("ў")
PERSIAN, URDU = set("پچژگ"), set("ٹڈڑںے")


def writing_system(text):
    """Count letters per writing system: {language code: count}."""
    counts = {}
    for char in text:
        code = ord(char)
        for low, high, lang in RANGES:
            if low <= code <= high:
                counts[lang] = counts.get(lang, 0) + 1
                break
    return counts


def refine(lang, text):
    """Tell apart languages that share a script, using a few telltale letters."""
    letters = set(text.lower())
    if lang == "ru":
        return "uk" if letters & UKRAINIAN else "be" if letters & BELARUSIAN else "ru"
    if lang == "ar":
        return "ur" if letters & URDU else "fa" if letters & PERSIAN else "ar"
    return lang


def words(text):
    return re.findall(r"[^\W\d_]+(?:['’][^\W\d_]+)?", text.lower())


def detect(text, top=3):
    """Return [(code, name, confidence 0-1)] best first, or [] when it can't tell."""
    letters = sum(1 for c in text if unicodedata.category(c).startswith("L"))
    if letters < 2:
        return []
    systems = writing_system(text)
    if systems:
        if systems.get("ja"):  # Japanese mixes kana with Han characters, so any kana settles it
            lang, count = "ja", systems["ja"] + systems.get("zh", 0)
        else:
            lang = max(systems, key=systems.get)
            count = systems[lang]
        if count >= max(2, 0.4 * letters):
            lang = refine(lang, text)
            return [(lang, NAMES[lang], round(min(1.0, count / letters), 2))]
    tokens = words(text)
    scores = {}
    for lang, stop in STOPWORDS.items():
        known = set(stop)
        hits = sum(1 for t in tokens if t in known)
        bonus = sum(text.lower().count(ch) for ch in HINTS.get(lang, "")) * 0.8
        if hits + bonus:
            scores[lang] = hits + bonus
    total = sum(scores.values())
    if not total or max(scores.values()) < 1.5:
        return []
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])[:top]
    return [(lang, NAMES[lang], round(score / total, 2)) for lang, score in ranked]


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        # a Windows console or pipe can't encode every character
        sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(description="Guess the language of some text.")
    parser.add_argument("files", nargs="*", type=Path, help="text files to check")
    parser.add_argument("--text", help="check this text instead")
    parser.add_argument("--per-line", action="store_true", help="detect each line separately")
    parser.add_argument("--top", type=int, default=3, help="candidates to show (3)")
    parser.add_argument("--min-confidence", type=float, default=0.0,
                        help="report 'unknown' below this confidence, 0-1")
    parser.add_argument("--format", choices=["text", "json"], default="text")
    args = parser.parse_args(argv)
    if bool(args.text) == bool(args.files) or args.top < 1:
        parser.error("give --text or one or more files (not both); --top must be at least 1")
    items = []
    try:
        if args.text:
            sources = [("text", args.text)]
        else:
            sources = [(str(f), f.read_text(encoding="utf-8", errors="replace"))
                       for f in args.files]
        for label, body in sources:
            parts = ([(f"{label}:{n}", line) for n, line in enumerate(body.splitlines(), 1)
                      if line.strip()] if args.per_line else [(label, body)])
            items += [(name, chunk, detect(chunk, args.top)) for name, chunk in parts]
    except OSError as err:
        print(f"Can't read the text: {err}", file=sys.stderr)
        return 1
    rows = []
    for name, chunk, guesses in items:
        best = guesses[0] if guesses and guesses[0][2] >= args.min_confidence else None
        rows.append({"source": name, "language": best[0] if best else None,
                     "name": best[1] if best else "unknown",
                     "confidence": best[2] if best else 0.0,
                     "candidates": [{"code": c, "name": n, "confidence": s} for c, n, s in guesses],
                     "preview": " ".join(chunk.split())[:50]})
    if args.format == "json":
        print(json.dumps(rows, indent=1, ensure_ascii=False))
    else:
        for r in rows:
            others = ", ".join(f"{c['name']} {c['confidence']:.0%}" for c in r["candidates"][1:])
            print(f"{r['source']:<14} {r['name']:<11} {r['confidence']:>4.0%}  "
                  f"{r['preview']!r}" + (f"  (also: {others})" if others else ""))
    return 0 if all(r["language"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())

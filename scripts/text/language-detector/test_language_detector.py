import json

import language_detector as ld
import pytest

SAMPLES = {
    "en": "The quick brown fox jumps over the lazy dog, and then it goes back to the forest with "
          "its friends.",
    "es": "El rápido zorro marrón salta sobre el perro perezoso y después vuelve al bosque con "
          "sus amigos.",
    "fr": "Le renard brun rapide saute par-dessus le chien paresseux, puis il retourne dans la "
          "forêt avec ses amis.",
    "de": "Der schnelle braune Fuchs springt über den faulen Hund und geht dann mit seinen "
          "Freunden zurück in den Wald.",
    "pt": "A rápida raposa marrom pula sobre o cão preguiçoso e depois volta para a floresta com "
          "os seus amigos.",
    "it": "La veloce volpe marrone salta sopra il cane pigro e poi torna nel bosco con i suoi "
          "amici.",
    "nl": "De snelle bruine vos springt over de luie hond en gaat daarna met zijn vrienden terug "
          "naar het bos.",
    "sv": "Den snabba bruna räven hoppar över den lata hunden och går sedan tillbaka till skogen "
          "med sina vänner.",
    "pl": "Szybki brązowy lis przeskakuje nad leniwym psem, a potem wraca do lasu ze swoimi "
          "przyjaciółmi.",
    "tr": "Hızlı kahverengi tilki tembel köpeğin üzerinden atlar ve sonra arkadaşlarıyla birlikte "
          "ormana geri döner.",
    "id": "Rubah coklat yang cepat melompati anjing yang malas, lalu kembali ke hutan bersama "
          "teman-temannya.",
    "ru": "Быстрая коричневая лиса прыгает через ленивую собаку, а потом возвращается в лес со "
          "своими друзьями.",
    "el": "Η γρήγορη καφέ αλεπού πηδά πάνω από τον τεμπέλη σκύλο και μετά γυρίζει στο δάσος με "
          "τους φίλους της.",
    "ar": "الثعلب البني السريع يقفز فوق الكلب الكسول ثم يعود إلى الغابة مع أصدقائه.",
    "he": "השועל החום המהיר קופץ מעל הכלב העצלן ואחר כך חוזר ליער עם חבריו.",
    "ja": "素早い茶色の狐は怠け者の犬を飛び越えて、友達と一緒に森へ帰ります。",
    "zh": "敏捷的棕色狐狸跳过了懒惰的狗，然后和朋友们一起回到森林里。",
    "ko": "빠른 갈색 여우가 게으른 개를 뛰어넘고 친구들과 함께 숲으로 돌아갑니다.",
    "th": "สุนัขจิ้งจอกสีน้ำตาลที่ว่องไวกระโดดข้ามสุนัขขี้เกียจแล้วกลับเข้าป่ากับเพื่อนๆ",
    "hi": "तेज़ भूरी लोमड़ी आलसी कुत्ते के ऊपर कूदती है और फिर अपने दोस्तों के साथ जंगल लौट जाती है।"}


@pytest.mark.parametrize("code", sorted(SAMPLES))
def test_every_sample_sentence_is_recognised(code):
    guesses = ld.detect(SAMPLES[code])
    assert guesses and guesses[0][0] == code, guesses
    assert guesses[0][1] == ld.NAMES[code] and 0 < guesses[0][2] <= 1


def test_latin_confidence_is_shared_between_candidates():
    guesses = ld.detect(SAMPLES["es"], top=3)
    assert guesses[0][0] == "es" and guesses[0][2] > 0.4
    assert len(guesses) == 3 and sum(g[2] for g in guesses) <= 1.0
    assert [g[2] for g in guesses] == sorted((g[2] for g in guesses), reverse=True)


@pytest.mark.parametrize("text", ["", "ok", "12345 67890", "!!! ???", "x"])
def test_too_little_to_tell(text):
    assert ld.detect(text) == []


@pytest.mark.parametrize("text,code", [
    ("Це швидка коричнева лисиця, яка стрибає через ледачого пса і їде до лісу.", "uk"),
    ("سریع روباه قهوه‌ای از روی سگ تنبل می‌پرد و با دوستان به جنگل برمی‌گردد پ", "fa"),
    ("Das ist ein Satz mit Fuchs und Hund in Deutschland.", "de"),
    ("Hello, мир! This is mostly English text with a little Russian word.", "en")])
def test_harder_cases(text, code):
    assert ld.detect(text)[0][0] == code


def test_kana_makes_it_japanese_not_chinese():
    assert ld.detect("日本語の文章です")[0][0] == "ja"
    assert ld.detect("这是中文句子")[0][0] == "zh"


def test_writing_system_and_refine():
    assert ld.writing_system("abc привет") == {"ru": 6}
    assert ld.refine("ru", "ї") == "uk" and ld.refine("ru", "ў") == "be"
    assert [ld.refine("ar", ch) for ch in ("ٹ", "گ", "ب")] == ["ur", "fa", "ar"]


def test_words_keep_apostrophes_and_drop_digits():
    assert ld.words("Don't stop 42 times, Ça va") == ["don't", "stop", "times", "ça", "va"]


def test_cli_lines_and_json(tmp_path, capsys):
    path = tmp_path / "mixed.txt"
    path.write_text(SAMPLES["fr"] + "\n\n" + SAMPLES["de"] + "\nok\n", encoding="utf-8")
    assert ld.main([str(path), "--per-line"]) == 1  # the last line can't be told
    out = capsys.readouterr().out.splitlines()
    assert out[0].split()[:2] == [f"{path}:1", "French"] and out[1].split()[1] == "German"
    assert "unknown" in out[2]
    assert ld.main([str(path), "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data) == 1 and data[0]["language"] in ("fr", "de")


def test_cli_text_and_confidence_threshold(capsys):
    assert ld.main(["--text", SAMPLES["it"], "--top", "1"]) == 0
    assert "Italian" in capsys.readouterr().out
    assert ld.main(["--text", SAMPLES["it"], "--min-confidence", "0.99"]) == 1
    assert "unknown" in capsys.readouterr().out


def test_cli_errors(tmp_path, capsys):
    assert ld.main([str(tmp_path / "missing.txt")]) == 1
    assert "Can't read the text" in capsys.readouterr().err
    for argv in ([], ["--text", "x", "a.txt"], ["--text", "hello", "--top", "0"]):
        with pytest.raises(SystemExit):
            ld.main(argv)


def test_output_survives_a_narrow_console_encoding(tmp_path, monkeypatch):
    import io
    import sys

    from language_detector import main as run

    source = tmp_path / "a.txt"
    source.write_text(
        "The snow ☃ is falling on the hills and the weather is cold today.\n",
        encoding="utf-8",
    )
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    run([str(source)])
    sys.stdout.flush()
    assert b"?" in raw.getvalue()

import json

import config_drift_detector as cdd
import pytest

DEV = "APP_ENV=development\nLOG_LEVEL=debug\nCACHE_TTL=60\nONLY_DEV=1\nDB_PASSWORD=devpass\n"
PROD = "APP_ENV=production\nLOG_LEVEL=warning\nCACHE_TTL=60\nDEBUG=true\nDB_PASSWORD=prodpass\n"


def write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_parse_env_handles_the_usual_quirks():
    text = """# comment
export A=1
B="two words"
C='single'
D=value # inline comment
E="keeps # hash"
F=
G=a=b=c
not a pair
  H  =  spaced
"""
    assert cdd.parse_env(text) == {"A": "1", "B": "two words", "C": "single", "D": "value",
                                   "E": "keeps # hash", "F": "", "G": "a=b=c", "H": "spaced"}


def test_flatten_nested_structures():
    nested = {"db": {"host": "x", "port": 5432, "opts": [1, "a"]}, "debug": True, "none": None}
    assert cdd.flatten(nested) == {"db.host": "x", "db.port": "5432", "db.opts.0": "1",
                                   "db.opts.1": "a", "debug": "true", "none": ""}


def test_loaders_by_file_type(tmp_path):
    assert cdd.load_config(write(tmp_path, "a.json", '{"x": {"y": 1}}')) == {"x.y": "1"}
    assert cdd.load_config(write(tmp_path, "a.yaml", "x:\n  y: hello\nz: [1, 2]\n")) == {
        "x.y": "hello", "z.0": "1", "z.1": "2"}
    assert cdd.load_config(write(tmp_path, "a.ini", "[db]\nhost = h\nPort = 5\n")) == {
        "db.host": "h", "db.Port": "5"}
    assert cdd.load_config(write(tmp_path, ".env.prod", "A=1\n")) == {"A": "1"}
    assert cdd.load_config(write(tmp_path, "empty.yml", "")) == {}


@pytest.mark.parametrize("key,value,shown", [
    ("DB_PASSWORD", "hunter2", "***"), ("api.token", "abc", "***"),
    ("SENTRY_DSN", "https://x", "***"),
    ("DATABASE_URL", "postgres://app:s3cret@db:5432/shop", "postgres://app:***@db:5432/shop"),
    ("LOG_LEVEL", "debug", "debug"), ("DB_PASSWORD", "", "")])
def test_mask(key, value, shown):
    assert cdd.mask(key, value, False) == shown
    assert cdd.mask(key, value, True) == value


def test_compare_classifies_every_key():
    configs = {"dev": cdd.parse_env(DEV), "prod": cdd.parse_env(PROD)}
    report = cdd.compare(configs, [])
    assert [e["key"] for e in report["missing"]] == ["DEBUG", "ONLY_DEV"]
    assert [e["absent_in"] for e in report["missing"]] == [["dev"], ["prod"]]
    assert [e["key"] for e in report["different"]] == ["APP_ENV", "DB_PASSWORD", "LOG_LEVEL"]
    assert report["same"] == 1  # CACHE_TTL
    assert report["different"][0]["values"] == {"dev": "development", "prod": "production"}


def test_ignore_patterns_move_expected_differences_aside():
    configs = {"dev": cdd.parse_env(DEV), "prod": cdd.parse_env(PROD)}
    report = cdd.compare(configs, ["APP_ENV", "DB_*", "ONLY_*"])
    assert [e["key"] for e in report["ignored"]] == ["APP_ENV", "DB_PASSWORD", "ONLY_DEV"]
    assert [e["key"] for e in report["different"]] == ["LOG_LEVEL"]
    assert [e["key"] for e in report["missing"]] == ["DEBUG"]


def test_three_environments_and_identical_files():
    same = {"a": {"X": "1"}, "b": {"X": "1"}, "c": {"X": "1"}}
    report = cdd.compare(same, [])
    assert report["same"] == 1 and not report["missing"] and not report["different"]
    three = {"a": {"X": "1"}, "b": {"X": "1"}, "c": {"X": "2"}}
    assert cdd.compare(three, [])["different"][0]["values"] == {"a": "1", "b": "1", "c": "2"}
    partial = {"a": {"X": "1"}, "b": {"X": "1"}, "c": {}}
    assert cdd.compare(partial, [])["missing"][0]["absent_in"] == ["c"]


def test_render_text_masks_secrets_by_default():
    report = cdd.compare({"dev": cdd.parse_env(DEV), "prod": cdd.parse_env(PROD)}, ["APP_ENV"])
    text = cdd.render(report, False, "text")
    assert text.startswith("Compared 2 environments (dev, prod): 4 drifting key(s), 1 ignored, "
                           "1 identical.")
    assert "devpass" not in text and "prodpass" not in text and "***" in text
    assert "DEBUG" in text and "ONLY_DEV" in text and "DIFFERENCES YOU CHOSE TO IGNORE (1)" in text
    assert "devpass" in cdd.render(report, True, "text")


def test_render_json_is_also_masked():
    report = cdd.compare({"dev": cdd.parse_env(DEV), "prod": cdd.parse_env(PROD)}, [])
    data = json.loads(cdd.render(report, False, "json"))
    password = next(e for e in data["different"] if e["key"] == "DB_PASSWORD")
    assert password["values"] == {"dev": "***", "prod": "***"} and data["same"] == 1


def test_cli(tmp_path, capsys):
    dev = write(tmp_path, "dev.env", DEV)
    prod = write(tmp_path, "prod.env", PROD)
    assert cdd.main([str(dev), str(prod)]) == 1
    out = capsys.readouterr().out
    assert "Compared 2 environments (dev.env, prod.env)" in out
    assert cdd.main([str(dev), str(prod), "--labels", "dev", "prod", "--exit-zero"]) == 0
    assert "(dev, prod)" in capsys.readouterr().out
    ignore = ["--ignore", "APP_ENV", "--ignore", "LOG_LEVEL", "--ignore", "DB_PASSWORD",
              "--ignore", "DEBUG", "--ignore", "ONLY_DEV"]
    assert cdd.main([str(dev), str(prod), *ignore]) == 0  # everything left is identical
    capsys.readouterr()
    assert cdd.main([str(dev), str(prod), "--format", "json"]) == 1
    assert json.loads(capsys.readouterr().out)["labels"] == ["dev.env", "prod.env"]


def test_cli_compares_different_formats_together(tmp_path, capsys):
    env = write(tmp_path, "a.env", "DB_HOST=db1\nPORT=80\n")
    cfg = write(tmp_path, "b.json", json.dumps({"DB_HOST": "db1", "PORT": 80, "EXTRA": "x"}))
    assert cdd.main([str(env), str(cfg)]) == 1
    assert "EXTRA" in capsys.readouterr().out  # PORT 80 and "80" are the same text


def test_cli_errors(tmp_path, capsys):
    one = write(tmp_path, "one.env", "A=1\n")
    two = write(tmp_path, "two.env", "A=1\n")
    assert cdd.main([str(one), str(two)]) == 0
    assert cdd.main([str(one), str(tmp_path / "missing.env")]) == 1
    bad = write(tmp_path, "bad.json", "{nope")
    assert cdd.main([str(one), str(bad)]) == 1
    assert "Can't read the configs" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cdd.main([str(one)])
    with pytest.raises(SystemExit):
        cdd.main([str(one), str(two), "--labels", "same", "same"])
    with pytest.raises(SystemExit):
        cdd.main([str(one), str(two), "--labels", "only-one"])

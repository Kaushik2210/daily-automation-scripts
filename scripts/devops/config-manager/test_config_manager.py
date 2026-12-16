import json

import config_manager as cm
import pytest

START = {"smtp": {"host": "mail.example.com", "port": 587, "password": "hunter2"},
         "debug": False, "api_token": "tok_123", "tags": ["a", "b"]}


@pytest.fixture
def cfg(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(START), encoding="utf-8")
    return path


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_flatten_get_set_unset():
    data = json.loads(json.dumps(START))
    assert cm.flatten(data)["smtp.port"] == 587 and cm.flatten(data)["tags"] == ["a", "b"]
    assert cm.get_path(data, "smtp.host") == "mail.example.com"
    cm.set_path(data, "a.b.c", 1)
    assert data["a"] == {"b": {"c": 1}}
    cm.unset_path(data, "a.b.c")
    assert "a" not in data  # empty groups are removed
    with pytest.raises(KeyError):
        cm.unset_path(data, "nope.key")
    with pytest.raises(ValueError, match="already holds a value"):
        cm.set_path(data, "debug.level", 1)
    with pytest.raises(ValueError, match="isn't a valid key"):
        cm.set_path(data, "a..b", 1)


def test_values_are_read_as_json_when_possible():
    assert [cm.parse_value(x) for x in ("587", "true", "null", "1.5", '["a"]', "hello", '"q"')] == [
        587, True, None, 1.5, ["a"], "hello", "q"]


def test_secrets_are_masked():
    assert cm.is_secret("smtp.password") and cm.is_secret("api_token") and cm.is_secret("API_KEY")
    assert not cm.is_secret("smtp.host") and not cm.is_secret("password.hint_text")
    assert cm.display("smtp.password", "x", False) == '"********"'
    assert cm.display("smtp.password", "x", True) == '"x"'
    assert cm.display("smtp.password", "", False) == '""'


def test_list_masks_secrets_unless_asked(cfg, capsys):
    assert cm.main([str(cfg)]) == 0
    out = capsys.readouterr().out
    assert "smtp.host = \"mail.example.com\"" in out and "smtp.port = 587" in out
    assert "hunter2" not in out and "tok_123" not in out and "********" in out
    assert cm.main([str(cfg), "--show-secrets"]) == 0
    assert "hunter2" in capsys.readouterr().out


def test_get(cfg, capsys):
    assert cm.main([str(cfg), "--get", "smtp.host"]) == 0
    assert capsys.readouterr().out == "mail.example.com\n"
    assert cm.main([str(cfg), "--get", "smtp.port"]) == 0
    assert capsys.readouterr().out == "587\n"
    assert cm.main([str(cfg), "--get", "smtp.password"]) == 0
    assert capsys.readouterr().out == '"********"\n'
    assert cm.main([str(cfg), "--get", "smtp"]) == 0
    assert json.loads(capsys.readouterr().out)["port"] == 587
    assert cm.main([str(cfg), "--get", "missing.key"]) == 1


def test_changes_are_previewed_not_written(cfg, capsys):
    assert cm.main([str(cfg), "--set", "smtp.port=2525", "--set", "new.flag=true",
                    "--unset", "debug", "--set", "smtp.password=n3w"]) == 0
    out = capsys.readouterr().out
    assert "  change  smtp.port: 587 -> 2525" in out and "  add     new.flag = true" in out
    assert "  remove  debug" in out and "Dry run: nothing was written" in out
    assert "n3w" not in out and "hunter2" not in out  # secrets stay hidden in the preview
    assert read(cfg) == START


def test_apply_writes_and_keeps_a_backup(cfg, capsys):
    assert cm.main([str(cfg), "--set", "smtp.port=2525", "--apply"]) == 0
    assert "(old copy: settings.json.bak)" in capsys.readouterr().out
    assert read(cfg)["smtp"]["port"] == 2525 and read(cfg)["smtp"]["host"] == "mail.example.com"
    assert read(cfg.with_name("settings.json.bak")) == START


def test_creating_a_new_file(tmp_path, capsys):
    path = tmp_path / "new.json"
    assert cm.main([str(path), "--set", "a.b=1"]) == 0
    assert not path.exists() and "add     a.b = 1" in capsys.readouterr().out
    assert cm.main([str(path), "--set", "a.b=1", "--apply"]) == 0
    assert read(path) == {"a": {"b": 1}} and "(new file)" in capsys.readouterr().out
    assert not path.with_name("new.json.bak").exists()


def test_no_op_changes_say_so(cfg, capsys):
    assert cm.main([str(cfg), "--set", "smtp.port=587", "--apply"]) == 0
    assert "Nothing to change." in capsys.readouterr().out
    assert not cfg.with_name("settings.json.bak").exists()


def test_unset_missing_key_fails(cfg, capsys):
    assert cm.main([str(cfg), "--unset", "nope", "--apply"]) == 1
    assert "no setting called nope" in capsys.readouterr().err
    assert read(cfg) == START


def test_env_overrides(cfg, monkeypatch, capsys):
    monkeypatch.setenv("APP_SMTP_PORT", "25")
    monkeypatch.setenv("APP_DEBUG", "true")
    assert cm.main([str(cfg), "--env-prefix", "APP"]) == 0
    out = capsys.readouterr().out
    assert "smtp.port = 25   (from APP_SMTP_PORT)" in out
    assert "debug = true   (from APP_DEBUG)" in out
    assert read(cfg) == START  # never written back
    assert cm.env_name("APP_", "smtp.host-name") == "APP_SMTP_HOST_NAME"


SCHEMA = {"smtp.host": {"type": "str", "required": True},
          "smtp.port": {"type": "int", "min": 1, "max": 65535},
          "mode": {"type": "str", "choices": ["a", "b"]},
          "name": {"type": "str", "pattern": "[a-z]+"},
          "debug": {"type": "bool"}, "ratio": {"type": "float"}}


@pytest.mark.parametrize("data,expected", [
    ({"smtp": {"host": "h", "port": 25}}, []),
    ({"smtp": {"port": 25}}, ["smtp.host: required but missing"]),
    ({"smtp": {"host": "h", "port": "25"}}, ['smtp.port: should be int, found "25"']),
    ({"smtp": {"host": "h", "port": True}}, ["smtp.port: should be int, found true"]),
    ({"smtp": {"host": "h", "port": 1.5}}, ["smtp.port: should be int, found 1.5"]),
    ({"smtp": {"host": "h", "port": 70000}}, ["smtp.port: 70000 is above the maximum 65535"]),
    ({"smtp": {"host": "h", "port": 0}}, ["smtp.port: 0 is below the minimum 1"]),
    ({"smtp": {"host": "h"}, "mode": "z"}, ["mode: \"z\" isn't one of ['a', 'b']"]),
    ({"smtp": {"host": "h"}, "name": "Abc"}, ['name: "Abc" doesn\'t match [a-z]+']),
    ({"smtp": {"host": "h"}, "debug": 1}, ["debug: should be bool, found 1"]),
    ({"smtp": {"host": "h"}, "ratio": 2}, [])])
def test_validate(data, expected):
    assert cm.validate(data, SCHEMA) == expected


def test_schema_blocks_a_bad_write(cfg, tmp_path, capsys):
    schema = tmp_path / "schema.json"
    schema.write_text(json.dumps({"smtp.port": {"type": "int", "max": 1000}}), encoding="utf-8")
    assert cm.main([str(cfg), "--schema", str(schema), "--set", "smtp.port=5000",
                    "--apply"]) == 1
    assert "smtp.port: 5000 is above the maximum 1000" in capsys.readouterr().err
    assert read(cfg) == START
    assert cm.main([str(cfg), "--schema", str(schema)]) == 0  # the current file is fine
    schema.write_text(json.dumps({"smtp.port": {"type": "int", "max": 100}}), encoding="utf-8")
    assert cm.main([str(cfg), "--schema", str(schema)]) == 1  # now it isn't
    schema.write_text(json.dumps({"smtp.port": {"type": "int", "max": 1000}}), encoding="utf-8")
    assert cm.main([str(cfg), "--schema", str(schema), "--set", "smtp.port=500",
                    "--apply"]) == 0
    assert read(cfg)["smtp"]["port"] == 500


def test_usage_errors(cfg, tmp_path, capsys):
    assert cm.main([str(cfg), "--set", "novalue"]) == 2
    assert cm.main([str(cfg), "--get", "a", "--set", "b=1"]) == 2
    (tmp_path / "bad.json").write_text("[1]", encoding="utf-8")
    assert cm.main([str(tmp_path / "bad.json")]) == 2
    assert "top level" in capsys.readouterr().err
    assert cm.main([str(cfg), "--schema", str(tmp_path / "missing.json")]) == 2
    assert cm.main([str(cfg), "--set", "debug.deep=1"]) == 2

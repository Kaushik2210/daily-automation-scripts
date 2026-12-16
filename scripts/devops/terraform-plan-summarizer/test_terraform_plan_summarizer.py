import json

import pytest
import terraform_plan_summarizer as tps


def rc(address, actions, before=None, after=None, **extra):
    change = {"actions": actions, "before": before, "after": after, **extra.pop("change", {})}
    return {"address": address, "mode": extra.pop("mode", "managed"),
            "type": address.split(".")[-2] if "." in address else "", "change": change, **extra}


PLAN = {
    "terraform_version": "1.9.5",
    "resource_changes": [
        rc("aws_instance.web", ["update"],
           {"instance_type": "t3.micro", "tags": {"Env": "prod"}},
           {"instance_type": "t3.small", "tags": {"Env": "prod", "Team": "web"}}),
        rc("aws_s3_bucket.logs", ["create"], None, {"bucket": "logs"},
           change={"after_unknown": {"arn": True}}),
        rc("aws_db_instance.main", ["delete", "create"], {"engine_version": "14.9"},
           {"engine_version": "16.2"}, change={"replace_paths": [["engine_version"]]}),
        rc("aws_security_group.legacy", ["delete"], {"name": "legacy"}, None),
        rc("aws_iam_role.app", ["no-op"], {"name": "a"}, {"name": "a"}),
        rc("random_password.db", ["create"], None, {"length": 24},
           change={"after_unknown": {"result": True}, "after_sensitive": {"result": True}}),
        rc("data.aws_ami.ubuntu", ["read"], None, {}, mode="data"),
        rc("aws_s3_bucket.old", ["delete"], {"bucket": "old"}, None)],
    "output_changes": {
        "db_endpoint": {"actions": ["create"], "before": None, "after_unknown": True},
        "web_ip": {"actions": ["update"], "before": "10.0.0.5", "after": "10.0.0.9"},
        "same": {"actions": ["no-op"], "before": 1, "after": 1}}}


@pytest.mark.parametrize("actions,kind", [
    (["create"], "create"), (["update"], "update"), (["delete"], "delete"),
    (["delete", "create"], "replace"), (["create", "delete"], "replace"),
    (["no-op"], "noop"), (["read"], "read"), ([], "noop"), (None, "noop")])
def test_classify(actions, kind):
    assert tps.classify(actions) == kind


def test_flatten():
    assert tps.flatten({"a": {"b": 1}, "c": [1, {"d": 2}], "e": {}, "f": []}) == {
        "a.b": 1, "c.0": 1, "c.1.d": 2, "e": {}, "f": []}
    assert tps.flatten(None) == {"": None}


def test_attribute_changes_hide_sensitive_values_and_mark_unknowns():
    change = {"before": {"a": 1, "same": 5, "pw": "old-secret"},
              "after": {"a": 2, "same": 5, "pw": "new-secret", "b": "x"},
              "after_unknown": {"id": True}, "before_sensitive": {"pw": True},
              "after_sensitive": {"pw": True}}
    rows, more = tps.attribute_changes(change, 10)
    assert rows == [("a", "1", "2"), ("b", "(none)", "x"), ("id", "(none)", "(known after apply)"),
                    ("pw", "(sensitive)", "(sensitive)")]
    assert more == 0
    assert "secret" not in json.dumps(rows)
    assert tps.attribute_changes(change, 2) == (rows[:2], 2)


def test_totals_follow_terraform_counting_rules():
    summary = tps.summarise(PLAN)
    assert summary["counts"] == {"create": 2, "update": 1, "delete": 2, "replace": 1, "read": 1,
                                 "noop": 1}
    assert summary["totals"] == {"add": 3, "change": 1, "destroy": 3}  # a replace adds and destroys
    risky = {c["address"] for c in summary["changes"] if c["risky"]}
    assert risky == {"aws_db_instance.main", "aws_s3_bucket.old"}  # a security group isn't stateful
    replaced = next(c for c in summary["changes"] if c["kind"] == "replace")
    assert replaced["forced_by"] == ["engine_version"]
    assert [o["name"] for o in summary["outputs"]] == ["db_endpoint", "web_ip"]  # no-op hidden
    assert summary["outputs"][0]["after"] == "(known after apply)"


def test_text_report():
    text = tps.render_text(tps.summarise(PLAN), set())
    lines = text.splitlines()
    assert lines[0] == "Plan: 3 to add, 1 to change, 3 to destroy (1 of them replacements)"
    assert "Data-loss risk" in text and "aws_s3_bucket.old (delete)" in text
    assert text.index("REPLACE (1)") < text.index("DELETE (2)") < text.index("UPDATE (1)") < \
        text.index("CREATE (2)")
    assert "  ! aws_db_instance.main  [forced by: engine_version]" in text
    assert "      engine_version: 14.9 -> 16.2" in text
    assert "      instance_type: t3.micro -> t3.small" in text
    assert "      tags.Team: (none) -> web" in text
    assert "1 data source(s) will be read." in text
    assert "  + db_endpoint: (known after apply)" in text
    assert "  ~ web_ip: 10.0.0.5 -> 10.0.0.9" in text
    assert "data.aws_ami" not in text  # data sources are counted, not listed


def test_only_filter_and_no_changes():
    text = tps.render_text(tps.summarise(PLAN), {"delete", "replace"})
    assert "CREATE" not in text and "UPDATE" not in text and "OUTPUTS" not in text
    assert "REPLACE (1)" in text and "DELETE (2)" in text
    quiet = tps.render_text(tps.summarise({"resource_changes": []}), set())
    assert "Plan: 0 to add, 0 to change, 0 to destroy" in quiet and "No changes" in quiet


def test_markdown_title_is_bold():
    assert tps.render_text(tps.summarise(PLAN), set(), markdown=True).startswith("**Plan: 3")


def test_cli(tmp_path, capsys):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(PLAN))
    assert tps.main([str(path)]) == 0
    assert "Plan: 3 to add" in capsys.readouterr().out
    assert tps.main([str(path), "--fail-on-destroy"]) == 1
    capsys.readouterr()
    assert tps.main([str(path), "--only", "update", "--max-attrs", "1"]) == 0
    out = capsys.readouterr().out
    assert "UPDATE (1)" in out and "... and 1 more attribute(s)" in out
    assert tps.main([str(path), "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out)["totals"]["destroy"] == 3
    safe = tmp_path / "safe.json"
    safe.write_text(json.dumps({"resource_changes": [PLAN["resource_changes"][1]]}))
    assert tps.main([str(safe), "--fail-on-destroy"]) == 0


def test_cli_errors(tmp_path, capsys, monkeypatch):
    assert tps.main([str(tmp_path / "none.json")]) == 1
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert tps.main([str(bad)]) == 1
    assert "Can't read the plan" in capsys.readouterr().err
    other = tmp_path / "other.json"
    other.write_text('{"hello": 1}')
    assert tps.main([str(other)]) == 1
    assert "doesn't look like" in capsys.readouterr().err
    listing = tmp_path / "list.json"
    listing.write_text("[1]")
    assert tps.main([str(listing)]) == 1
    for argv in (["--only", "explode"], ["--max-attrs", "-1"]):
        with pytest.raises(SystemExit):
            tps.main([str(other), *argv])

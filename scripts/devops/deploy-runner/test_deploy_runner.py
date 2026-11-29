import json
import sys

import deploy_runner as dr
import pytest

PY = f'"{sys.executable}"' if " " in sys.executable else sys.executable


def py(code):
    """A command line that runs a little Python, quoted for split_command on any OS."""
    return f'{PY} -c "{code}"'


def steps_from(items, variables=None):
    return dr.prepare({"name": "t", "steps": items, "vars": variables or {}}, {})[1]


def answers(*given):
    queue = list(given)
    asked = []

    def ask(prompt):
        asked.append(prompt)
        return queue.pop(0)

    ask.asked = asked
    return ask


def test_prepare_fills_variables_and_validates():
    title, steps = dr.prepare({"name": "Rel ${v}", "vars": {"v": "1.0", "env": "prod"},
                               "steps": [{"name": "Ship ${v}", "run": "deploy ${env}",
                                          "env": {"TARGET": "${env}"}}]}, {"env": "staging"})
    assert title == "Rel ${v}"  # the title isn't a step, only steps are filled in
    assert steps[0]["name"] == "Ship 1.0" and steps[0]["run"] == "deploy staging"
    assert steps[0]["env"] == {"TARGET": "staging"} and steps[0]["timeout"] == 300


@pytest.mark.parametrize("data,message", [
    ({"steps": []}, "'steps:' list"), ({"steps": "no"}, "'steps:' list"), ([1], "needs a name"),
    ({"steps": [{"name": "x"}]}, "needs confirm:, run: or check:"),
    ({"steps": [{"name": "x", "run": "a", "check": "b"}]}, "both run: and check:"),
    ({"steps": [{"name": "x", "run": "go ${missing}"}]}, r"\$\{missing\}, which isn't defined"),
    ({"steps": [{"name": "x"}, {"name": "y", "run": "a"}]}, "step 1")])
def test_bad_checklists(data, message):
    if isinstance(data, list):
        data = {"steps": data}
    with pytest.raises(ValueError, match=message):
        dr.prepare(data, {})


def test_load_yaml_json_and_plain_lists(tmp_path):
    (tmp_path / "a.yml").write_text("name: A\nsteps:\n  - {name: one, run: echo}\n")
    (tmp_path / "b.json").write_text(json.dumps([{"name": "one", "confirm": "ok?"}]))
    assert dr.load(tmp_path / "a.yml")["name"] == "A"
    assert dr.load(tmp_path / "b.json")["steps"][0]["name"] == "one"
    (tmp_path / "c.yml").write_text("just: text\n")
    with pytest.raises(ValueError):
        dr.load(tmp_path / "c.yml")


@pytest.mark.parametrize("command,expected", [
    ("echo hello world", ["echo", "hello", "world"]),
    ('python -c "print(1)"', ["python", "-c", "print(1)"]),
    ("run 'two words' x", ["run", "two words", "x"])])
def test_split_command(command, expected):
    assert dr.split_command(command) == expected


def test_a_preview_runs_nothing():
    steps = steps_from([{"name": "Deploy", "confirm": "Sure?", "run": "rm -rf /"},
                        {"name": "Tell", "confirm": "Post?", "optional": True}])

    def boom(*args, **kwargs):
        raise AssertionError("the preview must not run anything")

    lines = []
    results = dr.run_checklist(steps, False, ask=boom, runner=boom, out=lines.append)
    assert [r["status"] for r in results] == ["planned", "planned"]
    text = "\n".join(lines)
    assert "would ask: Sure?; run: rm -rf /" in text and "(optional)" in text


def test_apply_runs_commands_in_order_and_stops_at_the_first_failure():
    steps = steps_from([{"name": "one", "run": py("print('hello')")},
                        {"name": "two", "check": py("import sys; sys.exit(3)")},
                        {"name": "three", "run": py("print('never')")}])
    lines = []
    results = dr.run_checklist(steps, True, out=lines.append)
    assert [(r["name"], r["status"]) for r in results] == [("one", "ok"), ("two", "failed")]
    assert "      | hello" in lines and any("FAILED" in line for line in lines)
    assert not any("never" in line for line in lines)


def test_continue_on_error_and_optional_failures_do_not_stop():
    fail = py("import sys; sys.exit(1)")
    steps = steps_from([{"name": "a", "run": fail, "continue_on_error": True},
                        {"name": "b", "run": fail, "optional": True},
                        {"name": "c", "run": py("print('reached')")}])
    results = dr.run_checklist(steps, True, out=lambda line: None)
    assert [r["status"] for r in results] == ["failed", "failed", "ok"]
    assert not any(dr.stopped_the_run(steps, r) for r in results)


def test_confirmations():
    steps = steps_from([{"name": "go", "confirm": "Ready?", "run": py("print(1)")}])
    def outcome(reply):
        return dr.run_checklist(steps, True, answers(reply), out=lambda line: None)[0]["status"]

    assert [outcome(r) for r in ("y", "YES", " yes ")] == ["ok", "ok", "ok"]
    assert [outcome(r) for r in ("no", "", "maybe")] == ["aborted", "aborted", "aborted"]


def test_optional_step_can_be_skipped_and_the_run_goes_on():
    steps = steps_from([{"name": "tell", "confirm": "Post?", "optional": True},
                        {"name": "after", "run": py("print(1)")}])
    results = dr.run_checklist(steps, True, answers("s"), out=lambda line: None)
    assert [r["status"] for r in results] == ["skipped", "ok"]


def test_yes_flag_answers_plain_confirmations_but_never_typed_phrases():
    steps = steps_from([{"name": "plain", "confirm": "Ready?"},
                        {"name": "prod", "confirm": "Deploy?", "type_to_confirm": "production"}])
    ask = answers("production")
    results = dr.run_checklist(steps, True, ask, auto_yes=True, out=lambda line: None)
    assert [r["status"] for r in results] == ["ok", "ok"]
    assert len(ask.asked) == 1 and "production" in ask.asked[0]  # only the phrase was asked
    wrong = dr.run_checklist(steps[1:], True, answers("prod"), auto_yes=True,
                             out=lambda line: None)
    assert wrong[0]["status"] == "aborted"


def test_start_at_skips_earlier_steps():
    steps = steps_from([{"name": "a", "run": py("print('A')")},
                        {"name": "b", "run": py("print('B')")}])
    lines = []
    results = dr.run_checklist(steps, True, start_at=2, out=lines.append)
    assert [r["status"] for r in results] == ["skipped", "ok"]
    assert "      | B" in lines and "      | A" not in lines


def test_timeouts_and_missing_programs_are_failures_not_crashes():
    slow = steps_from([{"name": "slow", "run": py("import time; time.sleep(5)"), "timeout": 0.5}])
    results = dr.run_checklist(slow, True, out=lambda line: None)
    assert results[0]["status"] == "failed" and "timed out" in results[0]["detail"]
    missing = steps_from([{"name": "nope", "run": "definitely-not-a-program-xyz"}])
    assert dr.run_checklist(missing, True, out=lambda line: None)[0]["status"] == "failed"


def test_env_and_cwd_reach_the_command(tmp_path):
    code = "import os; print(os.environ['DEPLOY_TARGET'], os.path.basename(os.getcwd()))"
    steps = steps_from([{"name": "env", "run": py(code), "env": {"DEPLOY_TARGET": "blue"},
                         "cwd": str(tmp_path)}])
    lines = []
    dr.run_checklist(steps, True, out=lines.append)
    assert f"      | blue {tmp_path.name}" in lines


def test_the_log_records_each_step(tmp_path):
    steps = steps_from([{"name": "a", "run": py("print(1)")}])
    log = tmp_path / "log.jsonl"
    with log.open("a", encoding="utf-8") as handle:
        dr.run_checklist(steps, True, out=lambda line: None, log=handle)
    entry = json.loads(log.read_text().splitlines()[0])
    assert entry["name"] == "a" and entry["status"] == "ok" and "time" in entry


def test_cli_preview_then_apply(tmp_path, capsys):
    checklist = tmp_path / "c.yml"
    checklist.write_text(f"""name: Demo
vars: {{who: world}}
steps:
  - name: Greet ${{who}}
    run: {json.dumps(py("print('hi ${who}')"))}
  - name: Sure
    confirm: Continue?
""", encoding="utf-8")
    assert dr.main([str(checklist)]) == 0
    out = capsys.readouterr().out
    assert "Demo: 2 step(s)" in out and "preview only" in out and "would run:" in out
    log = tmp_path / "run.jsonl"
    assert dr.main([str(checklist), "--apply", "--yes", "--var", "who=Ada", "--log", str(log)]) == 0
    out = capsys.readouterr().out
    assert "| hi Ada" in out and "2 step(s) done" in out
    assert len(log.read_text().splitlines()) == 2


def test_cli_failure_suggests_how_to_resume(tmp_path, capsys):
    checklist = tmp_path / "c.yml"
    checklist.write_text("steps:\n  - {name: ok, run: " + json.dumps(py("print(1)")) + "}\n"
                         "  - {name: bad, run: " + json.dumps(py("import sys; sys.exit(2)"))
                         + "}\n")
    assert dr.main([str(checklist), "--apply"]) == 1
    assert "--from-step 2" in capsys.readouterr().out


def test_cli_stops_cleanly_when_input_ends(tmp_path, capsys):
    checklist = tmp_path / "c.yml"
    checklist.write_text('steps:\n  - {name: ask, confirm: "Sure?"}\n')

    def no_input(prompt):
        raise EOFError

    assert dr.main([str(checklist), "--apply"], ask=no_input) == 1
    assert "Stopped by the user" in capsys.readouterr().err


def test_cli_errors(tmp_path, capsys):
    assert dr.main([str(tmp_path / "missing.yml")]) == 1
    bad = tmp_path / "bad.yml"
    bad.write_text("steps:\n  - {name: x}\n")
    assert dr.main([str(bad)]) == 1
    assert "Can't use that checklist" in capsys.readouterr().err
    good = tmp_path / "good.yml"
    good.write_text("steps:\n  - {name: x, run: echo}\n")
    with pytest.raises(SystemExit):
        dr.main([str(good), "--var", "novalue"])
    with pytest.raises(SystemExit):
        dr.main([str(good), "--from-step", "9"])

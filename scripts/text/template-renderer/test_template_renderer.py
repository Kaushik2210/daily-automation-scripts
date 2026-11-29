import json

import pytest
import template_renderer as tr


def r(source, data=None, **kw):
    return tr.render(source, data or {}, **kw)


def error_of(source, data=None, **kw):
    with pytest.raises(tr.TemplateError) as info:
        r(source, data, **kw)
    return info.value


def test_values_paths_and_indexes():
    data = {"user": {"name": "Ada", "tags": ["a", "b"]}, "n": 3}
    assert r("{{ user.name }} {{ user.tags.1 }} {{ user.tags[0] }} {{ n }}", data) == "Ada b a 3"
    assert r('{{ user["name"] }}', data) == "Ada"


def test_literals_and_escapes_in_strings():
    assert r('{{ "a\\tb" }}|{{ \'x\' }}|{{ 2.5 }}|{{ true }}|{{ none }}|') == "a\tb|x|2.5|true||"
    assert r('{{ "café" | upper }}') == "CAFÉ"


def test_filters_chain_and_take_arguments():
    data = {"items": ["b", "a", "c"], "price": 4210.456, "name": "  hello world  "}
    assert r('{{ items | sort | join("-") }}', data) == "a-b-c"
    assert r("{{ price | round(1) }} {{ price | round }}", data) == "4210.5 4210"
    assert r("{{ name | trim | title }}", data) == "Hello World"
    assert r("{{ items | length }} {{ items | first }} {{ items | last }}", data) == "3 b c"
    assert r('{{ "abcdefghij" | truncate(6) }}') == "abc..."
    assert r('{{ "a-b" | replace("-", "+") }}') == "a+b"
    assert r("{{ items | reverse | join }}", data) == "cab"
    assert r("{{ x | sum }}", {"x": [1, 2, 3]}) == "6"


def test_default_filter_only_covers_missing_or_null():
    assert r('{{ a | default("none!") }}') == "none!"
    assert r('{{ a.b.c | default("deep") }}', {"a": {}}) == "deep"
    assert r('{{ a | default("x") }}', {"a": None}) == "x"
    assert r('{{ a | default("x") }}', {"a": 0}) == "0"
    assert r('{{ a | default("x") }}', {"a": ""}) == ""


def test_floats_that_are_whole_print_without_decimals_and_json_values_print_as_json():
    assert r("{{ x }} {{ y }}", {"x": 2.0, "y": 0.5}) == "2 0.5"
    assert r("{{ x }}", {"x": {"a": [1, 2]}}) == '{"a": [1, 2]}'
    assert r("{{ t }} {{ f }}", {"t": True, "f": False}) == "true false"


def test_if_elif_else():
    tpl = "{% if n > 5 %}big{% elif n > 2 %}medium{% else %}small{% endif %}"
    assert [r(tpl, {"n": n}) for n in (9, 3, 1)] == ["big", "medium", "small"]


def test_boolean_logic_and_membership():
    data = {"a": True, "b": False, "word": "x", "words": ["x", "y"]}
    assert r("{% if a and not b %}yes{% endif %}", data) == "yes"
    assert r("{% if b or a %}yes{% endif %}", data) == "yes"
    assert r("{% if word in words %}in{% endif %}{% if word not in words %}out{% endif %}",
             data) == "in"
    assert r("{% if (a or b) and word == 'x' %}ok{% endif %}", data) == "ok"
    assert r("{% if words | length >= 2 %}two{% endif %}", data) == "two"
    assert r("{% if 3 != 4 %}ne{% endif %}", data) == "ne"


def test_missing_names_are_false_in_conditions_but_errors_when_printed():
    assert r("{% if missing %}a{% else %}b{% endif %}") == "b"
    assert r("{% if t.blocked %}x{% else %}y{% endif %}", {"t": {}}) == "y"
    err = error_of("line one\n{{ owner.name }}", {"owner": {}})
    assert err.line == 2 and "'owner.name' is not defined" in str(err)
    assert r("[{{ owner.name }}]", {"owner": {}}, lenient=True) == "[]"


def test_for_loops_with_loop_info():
    data = {"xs": ["a", "b", "c"]}
    out = r("{% for x in xs %}{{ loop.index }}:{{ x }}{% if not loop.last %},{% endif %}"
            "{% endfor %}", data)
    assert out == "1:a,2:b,3:c"
    assert r("{% for x in xs %}{{ loop.index0 }}{{ loop.first }}{{ loop.length }} {% endfor %}",
             data) == "0true3 1false3 2false3 "
    assert r("{% for x in xs %}{% endfor %}x", {"xs": []}) == "x"


def test_loop_over_pairs_and_dicts_and_nested_loops():
    pairs = r("{% for k, v in d %}{{ k }}={{ v }};{% endfor %}", {"d": {"a": 1, "b": 2}})
    assert pairs == "a=1;b=2;"
    assert r("{% for k in d %}{{ k }}{% endfor %}", {"d": {"a": 1, "b": 2}}) == "ab"
    assert r("{% for a in xs %}{% for b in ys %}{{ a }}{{ b }} {% endfor %}{% endfor %}",
             {"xs": [1, 2], "ys": ["x", "y"]}) == "1x 1y 2x 2y "
    assert r("{{ x }}{% for x in xs %}{{ x }}{% endfor %}{{ x }}",
             {"x": "o", "xs": [1]}) == "o1o"  # the loop variable doesn't leak


def test_comments_and_plain_text_pass_through():
    assert r("a{# hidden #}b {# multi\nline #}c") == "ab c"
    assert r("no tags { here } 100%") == "no tags { here } 100%"


def test_autoescape_and_safe():
    data = {"x": "<b>&</b>"}
    assert r("{{ x }}", data) == "<b>&</b>"
    assert r("{{ x }}", data, autoescape=True) == "&lt;b&gt;&amp;&lt;/b&gt;"
    assert r("{{ x | safe }}", data, autoescape=True) == "<b>&</b>"
    twice = r("{{ x | e }}", data, autoescape=True)  # already-escaped text isn't escaped again
    assert twice == "&lt;b&gt;&amp;&lt;/b&gt;"


def test_templates_cannot_reach_python_internals():
    for src in ("{{ x.__class__ }}", "{{ x.__class__.__mro__ }}", "{{ x.upper }}",
                "{{ d.__class__ }}", "{{ d.keys }}"):
        assert r(src, {"x": "text", "d": {}}, lenient=True) == ""
    assert "unexpected '.'" in str(error_of("{{ ''.join }}"))
    assert "unknown filter" in str(error_of("{{ x | attr('a') }}", {"x": 1}))
    assert "unknown filter" in str(error_of("{{ x | __class__ }}", {"x": 1}))
    assert "can't read" in str(error_of("{{ x; y }}", {"x": 1}))


@pytest.mark.parametrize("source,fragment", [
    ("{% if x %}no end", "never closed"),
    ("{% endif %}", "without a matching"),
    ("{% else %}", "without a matching"),
    ("{% for x xs %}{% endfor %}", "a for tag looks like"),
    ("{% for x in xs %}", "never closed"),
    ("{% while x %}", "unknown tag"),
    ("{{ }}", "empty"),
    ("{{ x | }}", "filter name"),
    ("{{ (x }}", "expected ')'"),
    ("{{ 1 + 2 }}", "can't read"),
    ("{{ x | nope }}", "unknown filter"),
    ("{{ x | round }}", "can't handle"),
    ("{% if x > 3 %}{% endif %}", "can't compare"),
])
def test_template_errors(source, fragment):
    assert fragment in str(error_of(source, {"x": "str"}))


def test_runaway_templates_are_stopped():
    assert "too many loop steps" in str(error_of(
        "{% for a in xs %}{% for b in xs %}{% endfor %}{% endfor %}", {"xs": list(range(500))}))
    assert "stopping" in str(error_of(
        "{% for a in xs %}{{ big }}{% endfor %}", {"xs": [1] * 100, "big": "x" * 100_000}))


def test_cli_data_set_and_output(tmp_path, capsys):
    tpl = tmp_path / "t.txt"
    tpl.write_text("Hi {{ who.name }}, you are {{ age }}.\n", encoding="utf-8")
    data = tmp_path / "d.json"
    data.write_text(json.dumps({"who": {"name": "Ada"}, "age": 1}), encoding="utf-8")
    assert tr.main([str(tpl), "--data", str(data), "--set", "age=36", "--set", "who.name=Bo"]) == 0
    assert capsys.readouterr().out == "Hi Bo, you are 36.\n"
    out = tmp_path / "o.txt"
    assert tr.main([str(tpl), "--data", str(data), "-o", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == "Hi Ada, you are 1.\n"
    assert tr.main([str(tpl), "--data", str(data), "-o", str(out)]) == 1  # no overwrite
    assert "--force" in capsys.readouterr().err
    assert tr.main([str(tpl), "--data", str(data), "-o", str(out), "--set", "age=2",
                    "--force"]) == 0
    assert out.read_text(encoding="utf-8") == "Hi Ada, you are 2.\n"


def test_cli_errors(tmp_path, capsys):
    tpl = tmp_path / "t.txt"
    tpl.write_text("a\n{{ nope }}\n", encoding="utf-8")
    assert tr.main([str(tpl)]) == 1
    assert f"{tpl}, line 2: 'nope' is not defined" in capsys.readouterr().err
    assert tr.main([str(tpl), "--lenient"]) == 0
    assert tr.main([str(tmp_path / "missing.txt")]) == 1
    bad = tmp_path / "bad.json"
    bad.write_text("[1, 2]", encoding="utf-8")
    assert tr.main([str(tpl), "--data", str(bad)]) == 1
    assert "JSON object" in capsys.readouterr().err
    assert tr.main([str(tpl), "--set", "oops"]) == 1
    assert tr.main([str(tpl), "--set", "a.b=1", "--set", "a=2", "--set", "a.c=3"]) == 1

#!/usr/bin/env python3
"""Fill in a text template with data from a JSON file.

A small, safe template language (similar to Jinja):

    {{ name | upper }}                     print a value, optionally through filters
    {% if x > 3 %} ... {% elif y %} ... {% else %} ... {% endif %}
    {% for item in items %} {{ loop.index }}. {{ item.title }} {% endfor %}
    {# a comment #}

Templates can only read the data you give them: there is no way to call Python code, import
anything or touch files. A name that isn't in the data is an error, so typos don't silently
produce empty output.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path

MAX_OUTPUT = 5_000_000
MAX_LOOP_STEPS = 200_000
MAX_DEPTH = 30
ESCAPES = {"n": "\n", "t": "\t"}

TAG = re.compile(r"\{#.*?#\}|\{\{(.*?)\}\}|\{%(.*?)%\}", re.DOTALL)
TOKEN = re.compile(
    r"""\s*(?:(?P<num>\d+\.\d+|\d+)
        |(?P<str>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')
        |(?P<op>==|!=|<=|>=|<|>|\||\(|\)|,|\[|\]|\.)
        |(?P<name>[A-Za-z_]\w*))""", re.VERBOSE)


class TemplateError(Exception):
    def __init__(self, message: str, line: int | None = None):
        super().__init__(message)
        self.line = line


class Undefined:
    """What a missing name evaluates to. It may be tested or defaulted, but never printed."""

    def __init__(self, path: str):
        self.path = path

    def __bool__(self) -> bool:
        return False


class Safe(str):
    """Text that is already escaped and must not be escaped again."""


# ----- expressions ---------------------------------------------------------------------------

def tokenize(src: str, line: int) -> list[tuple[str, str]]:
    tokens, pos, src = [], 0, src.strip()
    while pos < len(src):
        m = TOKEN.match(src, pos)
        if not m:
            raise TemplateError(f"can't read '{src[pos:pos + 12]}' in an expression", line)
        pos = m.end()
        kind = m.lastgroup
        tokens.append((kind, m.group(kind)))
    return tokens


class Parser:
    def __init__(self, src: str, line: int):
        self.tokens = tokenize(src, line)
        self.pos = 0
        self.line = line

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else (None, None)

    def take(self):
        tok = self.peek()
        self.pos += 1
        return tok

    def eat(self, value: str) -> bool:
        if self.peek()[1] == value and self.peek()[0] in ("op", "name"):
            self.pos += 1
            return True
        return False

    def expect(self, value: str):
        if not self.eat(value):
            raise TemplateError(f"expected '{value}' in an expression", self.line)

    def parse(self):
        node = self.or_expr()
        if self.pos != len(self.tokens):
            raise TemplateError(f"unexpected '{self.peek()[1]}' in an expression", self.line)
        return node

    def or_expr(self):
        node = self.and_expr()
        while self.eat("or"):
            node = ("or", node, self.and_expr())
        return node

    def and_expr(self):
        node = self.not_expr()
        while self.eat("and"):
            node = ("and", node, self.not_expr())
        return node

    def not_expr(self):
        if self.eat("not"):
            return ("not", self.not_expr())
        return self.comparison()

    def comparison(self):
        left = self.filtered()
        kind, value = self.peek()
        if kind == "op" and value in ("==", "!=", "<", ">", "<=", ">="):
            self.take()
            return ("cmp", value, left, self.filtered())
        if kind == "name" and value == "in":
            self.take()
            return ("cmp", "in", left, self.filtered())
        if kind == "name" and value == "not" and self.tokens[self.pos + 1:self.pos + 2] == [
                ("name", "in")]:
            self.pos += 2
            return ("cmp", "not in", left, self.filtered())
        return left

    def filtered(self):
        node = self.primary()
        while self.eat("|"):
            kind, name = self.take()
            if kind != "name":
                raise TemplateError("a filter name must follow '|'", self.line)
            args = []
            if self.eat("("):
                while not self.eat(")"):
                    args.append(self.or_expr())
                    if not self.eat(",") and self.peek()[1] != ")":
                        raise TemplateError("expected ',' or ')' in filter arguments", self.line)
            node = ("filter", name, node, args)
        return node

    def primary(self):
        kind, value = self.take()
        if kind == "num":
            return ("lit", float(value) if "." in value else int(value))
        if kind == "str":
            return ("lit", re.sub(r"\\(.)", lambda m: ESCAPES.get(m.group(1), m.group(1)),
                                  value[1:-1]))
        if kind == "op" and value == "(":
            node = self.or_expr()
            self.expect(")")
            return node
        if kind == "name":
            lowered = value.lower()
            if lowered in ("true", "false"):
                return ("lit", lowered == "true")
            if lowered in ("none", "null"):
                return ("lit", None)
            node = ("var", value)
            while True:
                if self.eat("."):
                    k, attr = self.take()
                    if k not in ("name", "num"):
                        raise TemplateError("a name or number must follow '.'", self.line)
                    node = ("get", node, ("lit", int(attr) if k == "num" else attr))
                elif self.eat("["):
                    node = ("get", node, self.or_expr())
                    self.expect("]")
                else:
                    return node
        raise TemplateError(f"unexpected '{value}' in an expression" if value is not None
                            else "the expression ends too soon", self.line)


# ----- filters -------------------------------------------------------------------------------

def need_defined(value, name: str, line: int):
    if isinstance(value, Undefined):
        raise TemplateError(f"'{value.path}' is not defined (needed by the '{name}' filter)",
                            line)
    return value


def f_round(value, digits=0):
    result = round(float(value), int(digits))
    return int(result) if int(digits) == 0 else result


def f_truncate(value, length=40):
    text = str(value)
    return text if len(text) <= int(length) else text[:max(int(length) - 3, 0)].rstrip() + "..."


FILTERS = {
    "upper": lambda v: str(v).upper(),
    "lower": lambda v: str(v).lower(),
    "title": lambda v: str(v).title(),
    "capitalize": lambda v: str(v).capitalize(),
    "trim": lambda v: str(v).strip(),
    "length": len,
    "join": lambda v, sep="": str(sep).join(str(x) for x in v),
    "round": f_round,
    "int": lambda v: int(float(v)),
    "float": float,
    "string": str,
    "abs": abs,
    "sum": sum,
    "sort": lambda v: sorted(v),
    "reverse": lambda v: list(reversed(v)),
    "first": lambda v: v[0] if v else None,
    "last": lambda v: v[-1] if v else None,
    "replace": lambda v, a, b: str(v).replace(str(a), str(b)),
    "truncate": f_truncate,
    "escape": lambda v: Safe(html.escape(str(v))),
    "e": lambda v: Safe(html.escape(str(v))),
    "safe": lambda v: Safe(str(v)),
}


# ----- evaluation ----------------------------------------------------------------------------

def lookup(base, key, path: str):
    if isinstance(base, Undefined):
        return Undefined(path)
    try:
        if isinstance(base, dict):
            return base[key] if key in base else Undefined(path)
        if isinstance(base, (list, tuple)) and isinstance(key, int) and not isinstance(
                key, bool):
            return base[key]
    except IndexError:
        return Undefined(path)
    return Undefined(path)


def path_of(node) -> str:
    if node[0] == "var":
        return node[1]
    if node[0] == "get":
        key = node[2]
        return f"{path_of(node[1])}.{key[1]}" if key[0] == "lit" else f"{path_of(node[1])}[...]"
    return "value"


def evaluate(node, ctx: dict, line: int):
    kind = node[0]
    if kind == "lit":
        return node[1]
    if kind == "var":
        return ctx[node[1]] if node[1] in ctx else Undefined(node[1])
    if kind == "get":
        key = evaluate(node[2], ctx, line)
        return lookup(evaluate(node[1], ctx, line), key, path_of(node))
    if kind == "not":
        return not evaluate(node[1], ctx, line)
    if kind == "and":
        left = evaluate(node[1], ctx, line)
        return evaluate(node[2], ctx, line) if left else left
    if kind == "or":
        left = evaluate(node[1], ctx, line)
        return left or evaluate(node[2], ctx, line)
    if kind == "cmp":
        return compare(node[1], evaluate(node[2], ctx, line), evaluate(node[3], ctx, line), line)
    if kind == "filter":
        _, name, inner, arg_nodes = node
        value = evaluate(inner, ctx, line)
        args = [evaluate(a, ctx, line) for a in arg_nodes]
        if name == "default":
            fallback = args[0] if args else ""
            return fallback if isinstance(value, Undefined) or value is None else value
        if name not in FILTERS:
            raise TemplateError(f"unknown filter '{name}'", line)
        need_defined(value, name, line)
        try:
            return FILTERS[name](value, *args)
        except (TypeError, ValueError) as exc:
            raise TemplateError(f"the '{name}' filter can't handle {value!r}: {exc}", line) \
                from exc
    raise TemplateError("unknown expression", line)  # pragma: no cover


def compare(op: str, left, right, line: int):
    for side in (left, right):
        if isinstance(side, Undefined):
            raise TemplateError(f"'{side.path}' is not defined", line)
    try:
        if op == "==":
            return left == right
        if op == "!=":
            return left != right
        if op == "in":
            return left in right
        if op == "not in":
            return left not in right
        return {"<": left < right, ">": left > right, "<=": left <= right,
                ">=": left >= right}[op]
    except TypeError as exc:
        raise TemplateError(f"can't compare {left!r} {op} {right!r}", line) from exc


# ----- template structure --------------------------------------------------------------------

def parse_template(source: str) -> list:
    """Turn the template into nested nodes: ("text", s), ("out", expr, line), ("if", ...)."""
    root: list = []
    stack: list[tuple[str, list, dict]] = [("root", root, {})]
    pos = 0

    def line_at(offset: int) -> int:
        return source.count("\n", 0, offset) + 1

    for m in TAG.finditer(source):
        body = stack[-1][1]
        if m.start() > pos:
            body.append(("text", source[pos:m.start()]))
        pos = m.end()
        line = line_at(m.start())
        if m.group(1) is not None:
            if not m.group(1).strip():
                raise TemplateError("an empty {{ }}", line)
            body.append(("out", Parser(m.group(1), line).parse(), line))
            continue
        if m.group(2) is None:  # a comment
            continue
        words = m.group(2).strip().split(None, 1)
        if not words:
            raise TemplateError("an empty {% %} tag", line)
        tag, rest = words[0], words[1] if len(words) > 1 else ""
        if tag == "if":
            node = {"branches": [[Parser(rest, line).parse(), []]], "else": None, "line": line}
            body.append(("if", node))
            stack.append(("if", node["branches"][0][1], node))
        elif tag == "elif":
            if stack[-1][0] != "if" or stack[-1][2]["else"] is not None:
                raise TemplateError("{% elif %} without a matching {% if %}", line)
            node = stack.pop()[2]
            node["branches"].append([Parser(rest, line).parse(), []])
            stack.append(("if", node["branches"][-1][1], node))
        elif tag == "else":
            if stack[-1][0] != "if":
                raise TemplateError("{% else %} without a matching {% if %}", line)
            node = stack.pop()[2]
            node["else"] = []
            stack.append(("if", node["else"], node))
        elif tag == "endif":
            if stack[-1][0] != "if":
                raise TemplateError("{% endif %} without a matching {% if %}", line)
            stack.pop()
        elif tag == "for":
            fm = re.fullmatch(r"([A-Za-z_]\w*)(?:\s*,\s*([A-Za-z_]\w*))?\s+in\s+(.+)", rest,
                              re.DOTALL)
            if not fm:
                raise TemplateError("a for tag looks like {% for item in items %}", line)
            node = {"vars": [v for v in fm.group(1, 2) if v], "iter": Parser(fm.group(3),
                    line).parse(), "body": [], "line": line}
            body.append(("for", node))
            stack.append(("for", node["body"], node))
        elif tag == "endfor":
            if stack[-1][0] != "for":
                raise TemplateError("{% endfor %} without a matching {% for %}", line)
            stack.pop()
        else:
            raise TemplateError(f"unknown tag '{tag}'", line)
        if len(stack) > MAX_DEPTH:
            raise TemplateError("tags are nested too deeply", line)
    if stack[-1][0] != "root":
        kind = stack[-1][0]
        raise TemplateError(f"the {{% {kind} %}} on line {stack[-1][2]['line']} is never closed")
    if pos < len(source):
        root.append(("text", source[pos:]))
    return root


class Renderer:
    def __init__(self, autoescape: bool, lenient: bool):
        self.autoescape, self.lenient = autoescape, lenient
        self.parts: list[str] = []
        self.size = 0
        self.steps = 0

    def emit(self, text: str):
        self.size += len(text)
        if self.size > MAX_OUTPUT:
            raise TemplateError(f"the output is over {MAX_OUTPUT:,} characters; stopping")
        self.parts.append(text)

    def render(self, nodes: list, ctx: dict):
        for node in nodes:
            kind = node[0]
            if kind == "text":
                self.emit(node[1])
            elif kind == "out":
                self.emit(self.show(evaluate(node[1], ctx, node[2]), node[2]))
            elif kind == "if":
                data = node[1]
                for cond, body in data["branches"]:
                    if evaluate(cond, ctx, data["line"]):
                        self.render(body, ctx)
                        break
                else:
                    if data["else"] is not None:
                        self.render(data["else"], ctx)
            else:
                self.loop(node[1], ctx)

    def show(self, value, line: int) -> str:
        if isinstance(value, Undefined):
            if self.lenient:
                return ""
            raise TemplateError(f"'{value.path}' is not defined (use | default(...) "
                                "if it can be missing)", line)
        if value is None:
            return ""
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, (dict, list)):
            text = json.dumps(value, ensure_ascii=False)
        elif isinstance(value, float):
            text = str(int(value)) if value.is_integer() else str(value)
        else:
            text = str(value)
        return html.escape(text) if self.autoescape and not isinstance(value, Safe) else text

    def loop(self, data: dict, ctx: dict):
        line = data["line"]
        seq = evaluate(data["iter"], ctx, line)
        if isinstance(seq, Undefined):
            raise TemplateError(f"'{seq.path}' is not defined", line)
        if isinstance(seq, dict):
            seq = list(seq.items()) if len(data["vars"]) == 2 else list(seq)
        elif not isinstance(seq, (list, tuple)):
            raise TemplateError(f"can't loop over {seq!r}", line)
        total = len(seq)
        for i, item in enumerate(seq):
            self.steps += 1
            if self.steps > MAX_LOOP_STEPS:
                raise TemplateError("too many loop steps; stopping", line)
            inner = dict(ctx)
            names = data["vars"]
            if len(names) == 2:
                try:
                    inner[names[0]], inner[names[1]] = item
                except (TypeError, ValueError) as exc:
                    raise TemplateError("to loop with two names, each item must be a pair",
                                        line) from exc
            else:
                inner[names[0]] = item
            inner["loop"] = {"index": i + 1, "index0": i, "first": i == 0,
                             "last": i == total - 1, "length": total}
            self.render(data["body"], inner)


def render(source: str, data: dict, autoescape: bool = False, lenient: bool = False) -> str:
    nodes = parse_template(source)
    renderer = Renderer(autoescape, lenient)
    renderer.render(nodes, data)
    return "".join(renderer.parts)


# ----- command line --------------------------------------------------------------------------

def parse_value(text: str):
    try:
        return json.loads(text)
    except ValueError:
        return text


def set_path(data: dict, dotted: str, value) -> None:
    parts = dotted.split(".")
    for part in parts[:-1]:
        data = data.setdefault(part, {})
        if not isinstance(data, dict):
            raise ValueError(f"can't set {dotted}: '{part}' isn't an object")
    data[parts[-1]] = value


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Fill in a text template with data.")
    p.add_argument("template", help="the template file")
    p.add_argument("--data", help="a JSON file with the values (an object)")
    p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                   help="add or override a value; dotted keys like owner.name work; "
                        "VALUE is read as JSON when it can be (repeatable)")
    p.add_argument("--output", "-o", help="write the result here instead of printing it")
    p.add_argument("--force", action="store_true", help="overwrite the output file if it exists")
    p.add_argument("--autoescape", action="store_true",
                   help="escape &, < and > in printed values (for HTML); use | safe to skip")
    p.add_argument("--lenient", action="store_true",
                   help="print names that aren't in the data as empty instead of failing")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        source = Path(args.template).read_text(encoding="utf-8")
        data: dict = {}
        if args.data:
            loaded = json.loads(Path(args.data).read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                print(f"{args.data} must contain a JSON object at the top level.",
                      file=sys.stderr)
                return 1
            data = loaded
        for item in args.set:
            if "=" not in item:
                print(f"--set needs KEY=VALUE, not '{item}'.", file=sys.stderr)
                return 1
            key, _, raw = item.partition("=")
            set_path(data, key.strip(), parse_value(raw))
    except (OSError, ValueError) as exc:
        print(f"Can't read the inputs: {exc}", file=sys.stderr)
        return 1
    try:
        result = render(source, data, args.autoescape, args.lenient)
    except TemplateError as exc:
        where = f"{args.template}, line {exc.line}: " if exc.line else f"{args.template}: "
        print(where + str(exc), file=sys.stderr)
        return 1
    if args.output:
        target = Path(args.output)
        if target.exists() and not args.force:
            print(f"{target} already exists; add --force to overwrite it.", file=sys.stderr)
            return 1
        target.write_text(result, encoding="utf-8", newline="")
        print(f"Wrote {len(result)} characters to {target}")
    else:
        sys.stdout.write(result if result.endswith("\n") else result + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Start a new project from a template: the folders, starter files and boilerplate in one go.

Comes with a few built-in templates (a Python command line tool, a Python package, a static
website) and can use your own: a folder of template folders. Names inside files and file names
are filled in from placeholders such as {{name}} and {{author}}. By default it only shows what it
would create; add --apply to write the files.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date
from pathlib import Path

PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")

BUILTIN: dict[str, dict] = {
    "python-cli": {
        "description": "A command line tool with tests and a README",
        "files": {
            "{{package}}.py": '''#!/usr/bin/env python3
"""{{description}}"""

import argparse
import sys


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="{{description}}")
    parser.add_argument("name", nargs="?", default="world", help="who to greet")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    print(f"Hello, {args.name}!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
''',
            "test_{{package}}.py": '''import {{package}}


def test_greets_the_world(capsys):
    assert {{package}}.main([]) == 0
    assert capsys.readouterr().out == "Hello, world!\\n"


def test_greets_a_name(capsys):
    assert {{package}}.main(["Ada"]) == 0
    assert capsys.readouterr().out == "Hello, Ada!\\n"
''',
            "README.md": """# {{name}}

{{description}}

## Usage
```
python {{package}}.py [NAME]
```

## Development
```
python -m pytest
```

Written by {{author}}, {{year}}.
""",
            ".gitignore": "__pycache__/\n.pytest_cache/\n.venv/\n*.pyc\n",
        }},
    "python-package": {
        "description": "An installable Python package with a src layout and tests",
        "files": {
            "pyproject.toml": """[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[project]
name = "{{slug}}"
version = "0.1.0"
description = "{{description}}"
readme = "README.md"
requires-python = ">=3.10"
authors = [{ name = "{{author}}" }]

[tool.setuptools.packages.find]
where = ["src"]

[tool.pytest.ini_options]
pythonpath = ["src"]
""",
            "src/{{package}}/__init__.py": '"""{{description}}"""\n\n__version__ = "0.1.0"\n',
            "src/{{package}}/core.py": '''def greet(name: str = "world") -> str:
    """Return a greeting."""
    return f"Hello, {name}!"
''',
            "tests/test_core.py": '''from {{package}}.core import greet


def test_greet():
    assert greet("Ada") == "Hello, Ada!"
''',
            "README.md": "# {{name}}\n\n{{description}}\n\n```\npip install -e .\n```\n",
            "LICENSE": "Copyright (c) {{year}} {{author}}\n\nAll rights reserved.\n",
            ".gitignore": "__pycache__/\n.pytest_cache/\n*.egg-info/\ndist/\nbuild/\n.venv/\n",
        }},
    "static-site": {
        "description": "A small website with a page, a stylesheet and a script",
        "files": {
            "index.html": """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{{name}}</title>
  <link rel="stylesheet" href="css/style.css">
</head>
<body>
  <main>
    <h1>{{name}}</h1>
    <p>{{description}}</p>
  </main>
  <footer>&copy; {{year}} {{author}}</footer>
  <script src="js/main.js"></script>
</body>
</html>
""",
            "css/style.css": ":root { color-scheme: light dark; }\nbody { font-family: system-ui, "
                             "sans-serif; margin: 0 auto; max-width: 40rem; padding: 1rem; }\n",
            "js/main.js": "console.log('{{name}} is ready');\n",
            "README.md": "# {{name}}\n\n{{description}}\n\nOpen `index.html` in a browser.\n",
        }},
}


def to_package(name: str) -> str:
    package = re.sub(r"[^0-9a-zA-Z]+", "_", name).strip("_").lower()
    return f"_{package}" if package[:1].isdigit() else package or "project"


def to_slug(name: str) -> str:
    return re.sub(r"[^0-9a-zA-Z]+", "-", name).strip("-").lower() or "project"


def valid_name(name: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,60}", name)) and name not in (".", "..")


def fill(text: str, values: dict[str, str], where: str) -> str:
    def replace(match: re.Match) -> str:
        key = match.group(1)
        if key not in values:
            raise ValueError(f"{where} uses {{{{{key}}}}}, which isn't defined "
                             f"(add --var {key}=...)")
        return values[key]
    return PLACEHOLDER.sub(replace, text)


def load_custom(directory: Path) -> dict[str, dict]:
    templates = {}
    for folder in sorted(p for p in directory.iterdir() if p.is_dir()):
        files = {}
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                files[path.relative_to(folder).as_posix()] = path.read_bytes()
        readme = folder / "TEMPLATE.txt"
        templates[folder.name] = {
            "description": readme.read_text(encoding="utf-8").strip().splitlines()[0]
            if readme.is_file() and readme.read_text(encoding="utf-8").strip()
            else "custom template", "files": files, "custom": True}
        templates[folder.name]["files"].pop("TEMPLATE.txt", None)
    return templates


def render_files(template: dict, values: dict[str, str]) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for rel, content in template["files"].items():
        target = fill(rel, values, f"the file name '{rel}'")
        parts = Path(target).parts
        if Path(target).is_absolute() or ".." in parts or not target.strip():
            raise ValueError(f"'{target}' would be outside the project")
        if isinstance(content, bytes):
            try:
                text = content.decode("utf-8")
            except UnicodeDecodeError:
                out[target] = content  # binary files are copied untouched
                continue
        else:
            text = content
        out[target] = fill(text, values, f"'{rel}'").encode("utf-8")
    return out


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Scaffold a new project from a template.")
    p.add_argument("--list", action="store_true", help="show the available templates")
    p.add_argument("--template", "-t", help="which template to use")
    p.add_argument("--name", "-n", help="the project's name")
    p.add_argument("--output", "-o", help="where to create it (default: a folder named after "
                                          "the project, here)")
    p.add_argument("--author", default="Your Name", help="used in READMEs and licences")
    p.add_argument("--description", help="a one-line description of the project")
    p.add_argument("--var", action="append", default=[], metavar="KEY=VALUE",
                   help="define an extra {{placeholder}} for custom templates (repeatable)")
    p.add_argument("--templates-dir", metavar="DIR",
                   help="also offer templates from this folder (one sub-folder per template)")
    p.add_argument("--force", action="store_true", help="overwrite files that already exist")
    p.add_argument("--apply", action="store_true", help="really create the files")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    templates = dict(BUILTIN)
    try:
        if args.templates_dir:
            directory = Path(args.templates_dir)
            if not directory.is_dir():
                print(f"{directory} isn't a folder.", file=sys.stderr)
                return 2
            templates.update(load_custom(directory))
    except OSError as exc:
        print(f"Can't read the templates: {exc}", file=sys.stderr)
        return 2
    if args.list or not args.template:
        for name in sorted(templates):
            kind = " (yours)" if templates[name].get("custom") else ""
            print(f"{name:<16} {templates[name]['description']}{kind}")
        return 0 if args.list else 2
    if args.template not in templates:
        print(f"No template called '{args.template}'. Try --list.", file=sys.stderr)
        return 2
    if not args.name or not valid_name(args.name):
        print("Give the project a --name of letters, digits, spaces, dots, dashes or "
              "underscores.", file=sys.stderr)
        return 2
    values = {"name": args.name, "package": to_package(args.name), "slug": to_slug(args.name),
              "author": args.author, "year": str(date.today().year),
              "description": args.description or f"{args.name} - a new project"}
    for item in args.var:
        key, sep, value = item.partition("=")
        if not sep or not re.fullmatch(r"[A-Za-z_]\w*", key.strip()):
            print(f"--var needs KEY=VALUE, not '{item}'.", file=sys.stderr)
            return 2
        values[key.strip()] = value
    try:
        files = render_files(templates[args.template], values)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    root = Path(args.output) if args.output else Path(to_slug(args.name))
    existing = [rel for rel in files if (root / rel).exists()]
    if existing and not args.force:
        print(f"Won't overwrite existing files in {root}: {', '.join(existing[:5])}"
              + (" ..." if len(existing) > 5 else "") + "\nUse --force to replace them.",
              file=sys.stderr)
        return 1
    print(f"{'Creating' if args.apply else 'Would create'} {len(files)} file(s) in {root}/ "
          f"from '{args.template}':")
    for rel in sorted(files):
        print(f"  {rel}  ({len(files[rel])} bytes)" + ("  [replaces]" if rel in existing else ""))
    if not args.apply:
        print("Dry run: nothing was written. Add --apply to create the project.")
        return 0
    for rel, data in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    print(f"Done. Next: cd {root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

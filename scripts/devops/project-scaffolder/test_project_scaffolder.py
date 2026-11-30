import importlib.util
import subprocess
import sys

import project_scaffolder as ps
import pytest


@pytest.mark.parametrize("name,package,slug", [
    ("My Cool App", "my_cool_app", "my-cool-app"), ("data-tool", "data_tool", "data-tool"),
    ("2fast", "_2fast", "2fast"), ("Hello.World_1", "hello_world_1", "hello-world-1")])
def test_name_forms(name, package, slug):
    assert (ps.to_package(name), ps.to_slug(name)) == (package, slug)


@pytest.mark.parametrize("name,ok", [("app", True), ("My App 2", True), ("", False),
                                     ("../evil", False), ("a/b", False), (".", False),
                                     ("-start", False), ("x" * 70, False)])
def test_valid_names(name, ok):
    assert ps.valid_name(name) is ok


def test_fill_and_missing_placeholders():
    assert ps.fill("{{ name }} by {{author}}", {"name": "A", "author": "B"}, "x") == "A by B"
    with pytest.raises(ValueError, match=r"uses \{\{nope\}\}.*--var nope"):
        ps.fill("hi {{nope}}", {}, "'README.md'")
    assert ps.fill("{ single } and ${x}", {}, "x") == "{ single } and ${x}"


def test_list(capsys):
    assert ps.main(["--list"]) == 0
    out = capsys.readouterr().out
    assert "python-cli" in out and "python-package" in out and "static-site" in out
    assert ps.main([]) == 2  # no template chosen: shows the list but signals a usage problem
    assert "python-cli" in capsys.readouterr().out


def test_preview_writes_nothing(tmp_path, capsys):
    target = tmp_path / "proj"
    assert ps.main(["-t", "python-cli", "-n", "My Tool", "-o", str(target)]) == 0
    out = capsys.readouterr().out
    assert "Would create 4 file(s)" in out and "my_tool.py" in out and "test_my_tool.py" in out
    assert "Dry run" in out and not target.exists()


def test_apply_creates_a_working_cli(tmp_path, capsys):
    target = tmp_path / "proj"
    assert ps.main(["-t", "python-cli", "-n", "My Tool", "-o", str(target), "--author", "Ada",
                    "--description", "Says hello", "--apply"]) == 0
    assert sorted(p.name for p in target.iterdir()) == [
        ".gitignore", "README.md", "my_tool.py", "test_my_tool.py"]
    readme = (target / "README.md").read_text(encoding="utf-8")
    assert readme.startswith("# My Tool\n\nSays hello") and "Written by Ada" in readme
    assert "{{" not in "".join(p.read_text(encoding="utf-8") for p in target.iterdir())
    spec = importlib.util.spec_from_file_location("my_tool", target / "my_tool.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.main(["Bo"]) == 0
    assert capsys.readouterr().out.endswith("Hello, Bo!\n")


def test_generated_tests_really_pass(tmp_path):
    target = tmp_path / "proj"
    assert ps.main(["-t", "python-cli", "-n", "greeter", "-o", str(target), "--apply"]) == 0
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                            cwd=target, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "2 passed" in result.stdout


def test_package_template_layout(tmp_path):
    target = tmp_path / "pkg"
    assert ps.main(["-t", "python-package", "-n", "Data Tool", "-o", str(target),
                    "--apply"]) == 0
    assert (target / "src" / "data_tool" / "__init__.py").is_file()
    assert (target / "tests" / "test_core.py").is_file()
    toml = (target / "pyproject.toml").read_text(encoding="utf-8")
    assert 'name = "data-tool"' in toml and "{{" not in toml


def test_static_site_template(tmp_path):
    target = tmp_path / "site"
    assert ps.main(["-t", "static-site", "-n", "Home", "-o", str(target), "--apply"]) == 0
    html = (target / "index.html").read_text(encoding="utf-8")
    assert "<title>Home</title>" in html and 'href="css/style.css"' in html


def test_default_output_folder_is_named_after_the_project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert ps.main(["-t", "static-site", "-n", "My Site", "--apply"]) == 0
    assert (tmp_path / "my-site" / "index.html").is_file()


def test_existing_files_are_protected(tmp_path, capsys):
    target = tmp_path / "proj"
    target.mkdir()
    (target / "README.md").write_text("mine", encoding="utf-8")
    args = ["-t", "python-cli", "-n", "tool", "-o", str(target), "--apply"]
    assert ps.main(args) == 1
    assert "Won't overwrite existing files" in capsys.readouterr().err
    assert (target / "README.md").read_text(encoding="utf-8") == "mine"
    assert not (target / "tool.py").exists()  # nothing was half-written
    assert ps.main([*args, "--force"]) == 0
    assert "Written by" in (target / "README.md").read_text(encoding="utf-8")


def test_custom_templates_with_variables(tmp_path, capsys):
    templates = tmp_path / "templates"
    (templates / "note" / "docs").mkdir(parents=True)
    (templates / "note" / "TEMPLATE.txt").write_text("A note folder\nmore", encoding="utf-8")
    (templates / "note" / "docs" / "{{slug}}.md").write_text(
        "# {{name}}\nTopic: {{topic}}\n", encoding="utf-8")
    (templates / "note" / "logo.bin").write_bytes(b"\xff\xfe\x00{{name}}")
    out_dir = tmp_path / "out"
    base = ["--templates-dir", str(templates), "-t", "note", "-n", "Ideas", "-o", str(out_dir)]
    assert ps.main(base + ["--apply"]) == 2  # {{topic}} has no value yet
    assert "uses {{topic}}" in capsys.readouterr().err and not out_dir.exists()
    assert ps.main([*base, "--var", "topic=garden", "--apply"]) == 0
    assert (out_dir / "docs" / "ideas.md").read_text(encoding="utf-8") == (
        "# Ideas\nTopic: garden\n")
    assert (out_dir / "logo.bin").read_bytes() == b"\xff\xfe\x00{{name}}"  # binary: untouched
    assert not (out_dir / "TEMPLATE.txt").exists()
    ps.main(["--templates-dir", str(templates), "--list"])
    assert "note             A note folder (yours)" in capsys.readouterr().out


def test_templates_cannot_escape_the_project(tmp_path, capsys):
    templates = tmp_path / "templates"
    (templates / "evil").mkdir(parents=True)
    (templates / "evil" / "{{where}}.txt").write_text("x", encoding="utf-8")
    base = ["--templates-dir", str(templates), "-t", "evil", "-n", "x", "-o", str(tmp_path / "o")]
    assert ps.main([*base, "--var", "where=../../outside", "--apply"]) == 2
    assert "outside the project" in capsys.readouterr().err
    assert not (tmp_path.parent / "outside.txt").exists()


def test_usage_errors(tmp_path, capsys):
    assert ps.main(["-t", "nope", "-n", "x"]) == 2
    assert ps.main(["-t", "python-cli"]) == 2
    assert ps.main(["-t", "python-cli", "-n", "../bad"]) == 2
    assert ps.main(["-t", "python-cli", "-n", "ok", "--var", "novalue"]) == 2
    assert ps.main(["--templates-dir", str(tmp_path / "missing"), "--list"]) == 2
    assert "isn't a folder" in capsys.readouterr().err

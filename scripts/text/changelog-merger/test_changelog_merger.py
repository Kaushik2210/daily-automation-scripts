import json
from pathlib import Path

import changelog_merger as cm
import pytest

API = """# Changelog

## [Unreleased]

### Added
- Rate limit headers

## [1.4.0] - 2026-11-20

### Added
- Cursor pagination
- Health endpoint

### Fixed
- Crash when the cart is empty

## [1.3.0] - 2026-10-30

### Security
- Reject unsigned tokens
"""

WEB = """## 1.4.0 (2026-11-21)

### Added
* Dark mode
* cursor pagination.

### Fixed
* Crash when the cart is empty!
* Layout shift
  on the pricing page

## v1.10.0 - 2026-12-01

### Changed
- Faster build
    - uses the cache
"""


@pytest.fixture
def files(tmp_path):
    (tmp_path / "changelog-api.md").write_text(API, encoding="utf-8")
    (tmp_path / "changelog-web.md").write_text(WEB, encoding="utf-8")
    return [str(tmp_path / "changelog-api.md"), str(tmp_path / "changelog-web.md")]


def test_parse_both_heading_and_bullet_styles():
    api = cm.parse_changelog(API)
    assert list(api) == ["Unreleased", "1.4.0", "1.3.0"]
    assert api["1.4.0"] == {"date": "2026-11-20", "sections": {
        "Added": ["Cursor pagination", "Health endpoint"],
        "Fixed": ["Crash when the cart is empty"]}}
    web = cm.parse_changelog(WEB)
    assert list(web) == ["1.4.0", "1.10.0"] and web["1.4.0"]["date"] == "2026-11-21"
    assert web["1.4.0"]["sections"]["Added"] == ["Dark mode", "cursor pagination."]


def test_wrapped_and_nested_entries_stay_with_their_bullet():
    web = cm.parse_changelog(WEB)
    assert web["1.4.0"]["sections"]["Fixed"][1] == "Layout shift on the pricing page"
    assert web["1.10.0"]["sections"]["Changed"] == ["Faster build\n  - uses the cache"]


def test_text_before_the_first_release_is_ignored():
    assert cm.parse_changelog("# Changelog\n\nAll notable changes.\n\n- stray bullet\n") == {}


@pytest.mark.parametrize("older,newer", [("1.9.0", "1.10.0"), ("1.0.0-rc1", "1.0.0"),
                                         ("1.0", "1.0.1"), ("2.0.0", "Unreleased")])
def test_version_order(older, newer):
    assert cm.version_key(older) < cm.version_key(newer)


def test_labels_from_file_names(tmp_path):
    assert cm.label_for(Path("changelog-api.md")) == "api"
    assert cm.label_for(Path("docs/CHANGELOG-Web.md")) == "Web"
    assert cm.label_for(Path("cli.md")) == "cli"
    assert cm.label_for(tmp_path / "CHANGELOG.md") == tmp_path.name


def test_merge_combines_versions_and_dedupes_entries():
    merged = cm.merge([("api", cm.parse_changelog(API)), ("web", cm.parse_changelog(WEB))])
    fixed = merged["1.4.0"]["sections"]["Fixed"]
    crash = fixed[cm.normalise("Crash when the cart is empty")]
    assert crash["sources"] == ["api", "web"] and crash["text"] == "Crash when the cart is empty"
    added = [i["text"] for i in merged["1.4.0"]["sections"]["Added"].values()]
    assert added == ["Cursor pagination", "Health endpoint", "Dark mode"]  # web's is a duplicate
    assert merged["1.4.0"]["date"] == "2026-11-21"  # the later of 20 Nov and 21 Nov


def test_markdown_output_order_and_labels(files, capsys):
    assert cm.main(files + ["--title", "All changes"]) == 0
    captured = capsys.readouterr()
    out = captured.out
    assert out.startswith("# All changes\n\n## [Unreleased]\n")
    heads = [line for line in out.splitlines() if line.startswith("## ")]
    assert heads == ["## [Unreleased]", "## [1.10.0] - 2026-12-01", "## [1.4.0] - 2026-11-21",
                     "## [1.3.0] - 2026-10-30"]
    assert "- Crash when the cart is empty (api, web)" in out
    assert "- Health endpoint (api)" in out and "- Layout shift on the pricing page (web)" in out
    assert out.index("### Added") < out.index("### Fixed") < out.index("### Security")
    assert "1.4.0 has different dates (api: 2026-11-20, web: 2026-11-21)" in captured.err


def test_custom_labels_and_no_labels(files, capsys):
    assert cm.main(files + ["--labels", "backend,frontend"]) == 0
    assert "(backend, frontend)" in capsys.readouterr().out
    assert cm.main(files + ["--no-labels"]) == 0
    out = capsys.readouterr().out
    assert "- Crash when the cart is empty\n" in out and "(api" not in out


def test_single_file_gets_no_labels(files, capsys):
    assert cm.main(files[:1]) == 0
    assert "- Health endpoint\n" in capsys.readouterr().out


def test_since_and_unreleased_filters(files, capsys):
    assert cm.main(files + ["--since", "1.4.0", "--no-unreleased"]) == 0
    out = capsys.readouterr().out
    assert "## [1.4.0]" in out and "## [1.10.0]" in out
    assert "1.3.0" not in out and "Unreleased" not in out
    assert cm.main(files + ["--since", "v1.10.0"]) == 0
    assert "## [1.4.0]" not in capsys.readouterr().out


def test_json_output(files, capsys):
    assert cm.main(files + ["--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [r["version"] for r in data] == ["Unreleased", "1.10.0", "1.4.0", "1.3.0"]
    fixed = data[2]["sections"]["Fixed"]
    assert fixed[0] == {"text": "Crash when the cart is empty", "sources": ["api", "web"]}


def test_output_file_is_not_overwritten_without_force(files, tmp_path, capsys):
    out = tmp_path / "ALL.md"
    assert cm.main(files + ["-o", str(out)]) == 0
    assert "Merged 2 changelog(s), 4 release(s)" in capsys.readouterr().out
    first = out.read_text(encoding="utf-8")
    assert cm.main(files + ["-o", str(out), "--no-labels"]) == 1
    assert out.read_text(encoding="utf-8") == first
    assert "--force" in capsys.readouterr().err
    assert cm.main(files + ["-o", str(out), "--no-labels", "--force"]) == 0
    assert out.read_text(encoding="utf-8") != first


def test_errors(files, tmp_path, capsys):
    assert cm.main([str(tmp_path / "missing.md")]) == 1
    assert cm.main(files + ["--labels", "only-one"]) == 1
    assert cm.main(files + ["--labels", "same,same"]) == 1
    empty = tmp_path / "empty.md"
    empty.write_text("# Changelog\n\nNothing yet.\n", encoding="utf-8")
    assert cm.main([str(empty)]) == 1
    err = capsys.readouterr().err
    assert "no releases found in" in err and "Nothing to merge" in err

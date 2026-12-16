import markdown_site_builder as msb
import pytest


def write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def src(tmp_path):
    root = tmp_path / "src"
    write(root, "index.md", "---\ntitle: Home\n---\n# Welcome\n\n"
                            "See the [about page](about.md#team) "
                            "and the [blog](blog/index.html).\n")
    write(root, "about.md", "# About us\n\nBack [home](index.md). A [missing](nowhere.md) link.\n")
    write(root, "blog/first.md", "---\ntitle: First post\ndate: 2026-11-10\nsummary: Early days.\n"
                                 "---\n# First\n\n"
                                 "Next: [second](second.md), or [home](../index.md).\n")
    write(root, "blog/second.md", "---\ntitle: Second post\ndate: 2026-11-24\n---\n# Second\n\n"
                                  "```\ncode <b>here</b>\n```\n")
    write(root, "secret.md", "---\ndraft: true\n---\n# Not ready\n")
    write(root, "images/logo.txt", "an asset")
    write(root, ".hidden/notes.md", "# hidden")
    return root


def test_front_matter():
    meta, body = msb.front_matter("---\ntitle: \"Hi\"\nDate: 2026-01-01\n---\nText\n")
    assert meta == {"title": "Hi", "date": "2026-01-01"} and body.strip() == "Text"
    assert msb.front_matter("No meta\n")[0] == {}
    assert msb.front_matter("---\nunclosed\n")[0] == {}


def test_links_are_rewritten_checked_and_made_safe():
    broken = []
    rewrite = msb.make_rewriter("blog/first.md", {"blog/second.md", "index.md"}, broken)
    assert rewrite("second.md") == "second.html"
    assert rewrite("../index.md#top") == "../index.html#top"
    assert rewrite("https://example.com/a.md") == "https://example.com/a.md"  # outside links stay
    assert rewrite("#section") == "#section" and rewrite("images/a.png") == "images/a.png"
    assert rewrite("javascript:alert(1)") is None and rewrite("data:text/html,x") is None
    assert broken == []
    rewrite("gone.md")
    assert broken == [("blog/first.md", "gone.md")]


def test_unsafe_links_lose_their_href_but_keep_their_words():
    body, _ = msb.convert("Click [here](javascript:alert(1)) or [there](https://a.example).",
                          msb.make_rewriter("x.md", set(), []))
    assert "javascript" not in body and "here" in body
    assert '<a href="https://a.example">there</a>' in body


def test_markdown_basics_and_escaping():
    body, title = msb.convert("# T <script>\n\n- a\n- **b**\n\n1. one\n\n> quote\n\n"
                              "| h1 | h2 |\n|---|---|\n| x | y |\n\n`<i>`\n",
                              msb.make_rewriter("x.md", set(), []))
    assert title == "T <script>" and "&lt;script&gt;" in body and "<script>" not in body
    assert "<ul><li>a</li><li><strong>b</strong></li></ul>" in body
    assert "<ol><li>one</li></ol>" in body
    assert "<blockquote><p>quote</p></blockquote>" in body
    assert "<th>h1</th>" in body and "<td>y</td>" in body and "<code>&lt;i&gt;</code>" in body


def test_dry_run_changes_nothing(src, tmp_path, capsys):
    out = tmp_path / "public"
    assert msb.main([str(src), "--output", str(out), "--dry-run"]) == 1  # one broken link
    text = capsys.readouterr()
    assert "Would build 5 page(s) and copy 1 other file(s)" in text.out
    assert "blog/index.html  (index made automatically)" in text.out
    assert "skipped draft: secret.md" in text.out and not out.exists()
    assert "BROKEN LINK in about.md: nowhere.md" in text.err


def test_full_build(src, tmp_path):
    out = tmp_path / "public"
    report = msb.build(src, out, "Demo")
    assert report["pages"] == ["about.html", "blog/first.html", "blog/index.html",
                               "blog/second.html", "index.html"]
    assert report["drafts"] == ["secret.md"] and report["broken"] == [("about.md", "nowhere.md")]
    home = (out / "index.html").read_text(encoding="utf-8")
    assert '<a href="about.html#team">about page</a>' in home
    assert "<title>Home - Demo</title>" in home
    assert '<link rel="stylesheet" href="style.css">' in home
    nested = (out / "blog" / "first.html").read_text(encoding="utf-8")
    assert 'href="../style.css"' in nested and 'href="../index.html">home' in nested
    assert '<a href="second.html">second</a>' in nested
    assert (out / "style.css").exists() and (out / "images" / "logo.txt").read_text() == "an asset"
    assert not (out / "secret.html").exists() and not (out / ".hidden").exists()


def test_the_blog_index_lists_posts_newest_first(src, tmp_path):
    out = tmp_path / "public"
    msb.build(src, out, "Demo")
    index = (out / "blog" / "index.html").read_text(encoding="utf-8")
    assert index.index("Second post") < index.index("First post")
    assert "2026-11-24" in index and "Early days." in index
    assert '<a href="second.html">Second post</a>' in index


def test_a_hand_written_index_wins_over_the_automatic_one(src, tmp_path):
    write(src, "blog/index.md", "# My blog\n\nHand written.\n")
    out = tmp_path / "public"
    report = msb.build(src, out, "Demo")
    assert report["auto_indexes"] == [] and "Hand written." in (
        out / "blog" / "index.html").read_text(encoding="utf-8")


def test_menu_order_and_hiding(src, tmp_path):
    write(src, "contact.md", "---\ntitle: Contact\norder: 1\n---\n# Contact\n")
    write(src, "legal.md", "---\ntitle: Legal\nnav: false\n---\n# Legal\n")
    out = tmp_path / "public"
    msb.build(src, out, "Demo")
    menu = (out / "index.html").read_text(encoding="utf-8").split("</nav>")[0]
    assert menu.index("Contact") < menu.index("About us") and "Legal" not in menu
    assert 'aria-current="page"' not in menu
    about = (out / "about.html").read_text(encoding="utf-8").split("</nav>")[0]
    assert '<a href="about.html" aria-current="page">About us</a>' in about


def test_titles_are_escaped(src, tmp_path):
    write(src, "evil.md", "---\ntitle: <script>alert(1)</script>\n---\nHi\n")
    out = tmp_path / "public"
    msb.build(src, out, "Site <b>")
    page = (out / "evil.html").read_text(encoding="utf-8")
    assert "<script>" not in page and "&lt;script&gt;" in page and "Site &lt;b&gt;" in page


def test_cli_folder_rules(src, tmp_path, capsys):
    out = tmp_path / "public"
    assert msb.main([str(src), "--output", str(out), "--title", "Demo"]) == 1  # broken link
    capsys.readouterr()
    assert (out / "index.html").exists()
    assert msb.main([str(src), "--output", str(out)]) == 1
    assert "already has files in it" in capsys.readouterr().err
    assert msb.main([str(src), "--output", str(out), "--force", "--no-assets"]) == 1
    assert msb.main([str(src), "--output", str(src / "public")]) == 1
    assert "can't be the source folder" in capsys.readouterr().err
    assert msb.main([str(src), "--output", str(src)]) == 1


def test_missing_pieces(tmp_path, capsys):
    assert msb.main([str(tmp_path / "nope"), "--output", str(tmp_path / "o")]) == 1
    empty = tmp_path / "empty"
    empty.mkdir()
    assert msb.main([str(empty), "--output", str(tmp_path / "o")]) == 1
    assert "no markdown files" in capsys.readouterr().err
    no_home = tmp_path / "nohome"
    write(no_home, "page.md", "# Page\n")
    assert msb.main([str(no_home), "--output", str(tmp_path / "o2")]) == 1
    assert "needs an index.md" in capsys.readouterr().err

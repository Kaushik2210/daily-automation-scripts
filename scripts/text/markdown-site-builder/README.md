# markdown-site-builder

## Purpose
Turn a folder of markdown files into a small static website: every `.md` becomes a page with a
shared menu and style, links between pages keep working, and a folder of dated posts gets a
listing page, newest first. There is nothing to install on the server: the result is plain HTML.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
python markdown_site_builder.py site-src --output public --title "My notes"
python markdown_site_builder.py site-src --output public --dry-run        # list what would be built
python markdown_site_builder.py site-src --output public --force          # rebuild into the same folder
```

Layout of the source folder:
```
site-src/
  index.md              the home page (required)
  about.md              a top-level page, shown in the menu
  blog/
    first-post.md       posts with a date: in their front matter...
    second-post.md      ...get an automatic blog/index.html listing, newest first
  images/logo.png       other files are copied as they are
```

- **Front matter** (optional, between `---` lines at the top of a page): `title`, `date`,
  `summary`, `order` (menu position, lower first), `nav: false` (leave out of the menu), and
  `draft: true` (don't publish it). Without a `title`, the first `# heading` is used.
- **Links:** `[text](other.md#part)` becomes a link to `other.html#part`. A link to a markdown page
  that doesn't exist is reported as broken and makes the exit code 1. Links that aren't web,
  mail or relative addresses (such as `javascript:`) are dropped, keeping just their text.
- Supported markdown: headings, paragraphs, lists, tables, quotes, code blocks, bold, italics,
  inline code, links and images. Folders and files starting with `.` are ignored.
- The output folder must be empty or new unless you add `--force`, and it can't be inside the source
  folder. Titles and text are HTML-escaped.

## Example
`site-src --output public --title "Demo site" --dry-run`

```
Would build 5 page(s) and copy 0 other file(s) to public
  about.html
  blog/first-post.html
  blog/index.html  (index made automatically)
  blog/second-post.html
  index.html
```

## Notes
- Pages use one shared stylesheet that follows the visitor's light or dark setting.
- Open `public/index.html` in a browser, or upload the folder to any web host.
- It builds from scratch each time and never changes your markdown files.

# project-scaffolder

## Purpose
Start a new project without copying an old one and deleting half of it. Pick a template, give the
project a name, and the folders, starter files, tests and README are created with your name and the
project's name filled in. It shows what it will create first and never overwrites your files unless
you say so.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
python project_scaffolder.py --list
python project_scaffolder.py -t python-cli -n "My Tool" --author "Ada Lovelace"          # preview
python project_scaffolder.py -t python-cli -n "My Tool" --author "Ada Lovelace" --apply  # create it
python project_scaffolder.py -t static-site -n "Garden Notes" -o ~/sites/garden --apply
python project_scaffolder.py --templates-dir ~/my-templates -t blog -n "Travel" --var topic=trains --apply
```

Built-in templates:

| Template | You get |
| --- | --- |
| `python-cli` | one script with `argparse`, a pytest file, README and `.gitignore` |
| `python-package` | a `src/` layout package, `pyproject.toml`, tests, licence file |
| `static-site` | `index.html`, a stylesheet and a script |

- **Placeholders** filled in everywhere, including file names: `{{name}}` (as you typed it),
  `{{package}}` (`my_tool`), `{{slug}}` (`my-tool`), `{{author}}`, `{{year}}` and `{{description}}`
  (set with `--description`). The generated `python-cli` tests pass right away.
- **Your own templates:** `--templates-dir DIR` where each sub-folder is a template. Its files are
  copied with placeholders filled in; add your own with `--var KEY=VALUE`. A placeholder with no value is an
  error, so typos don't slip through. A `TEMPLATE.txt` file's first line is the description shown
  by `--list` and isn't copied. Binary files are copied untouched.
- **Safe by default:** nothing is written without `--apply`. If any file already exists, nothing at all
  is written unless you add `--force`, so a project is never half-created.
- The project goes in `--output`, or a folder named after the project in the current folder.
- Exit codes: 0 fine, 1 would overwrite existing files, 2 bad options or template.

## Example
`--template python-cli --name "Photo Sorter" --author "Ada Lovelace" --output photo-sorter`

```
Would create 4 file(s) in photo-sorter/ from 'python-cli':
  .gitignore  (41 bytes)
  README.md  (166 bytes)
  photo_sorter.py  (460 bytes)
  test_photo_sorter.py  (282 bytes)
Dry run: nothing was written. Add --apply to create the project.
```

## Notes
- Names may contain letters, digits, spaces, dots, dashes and underscores, and can't try to leave
  the project folder; template file names can't either.
- `{{year}}` is the current year on your computer.
- Run `git init` yourself afterwards; the scaffolder doesn't touch git.

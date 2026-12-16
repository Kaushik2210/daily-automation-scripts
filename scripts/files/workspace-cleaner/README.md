# workspace-cleaner

## Purpose
Reclaim disk space from the pile of things your projects can rebuild: Python caches, test caches,
compiled build output, `node_modules` and virtual environments. Point it at the folder that holds your
projects, see what is taking space, and delete it only when you say so.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
python workspace_cleaner.py ~/code                       # report caches and build output
python workspace_cleaner.py ~/code --include deps,venv   # also node_modules and virtual envs
python workspace_cleaner.py ~/code --older-than 30       # only what hasn't changed for 30 days
python workspace_cleaner.py ~/code --only cache --apply  # delete just the caches
python workspace_cleaner.py ~/code --ignore keep-me --apply
```

What it recognises:

| Kind | Folders | When |
| --- | --- | --- |
| `cache` | `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, `.tox`, `.nox`, `.hypothesis`, `.ipynb_checkpoints`, `.parcel-cache`, `htmlcov` | always |
| `build` | `dist`, `build`, `target`, `.next`, `.nuxt`, `.gradle`, `coverage` | only next to a project file (`pyproject.toml`, `setup.py`, `package.json`, `Cargo.toml`, `pom.xml` ...) |
| `deps` | `node_modules` | only with `--include deps` |
| `venv` | `.venv`, `venv`, `env` | only with `--include venv`, and only if it holds a `pyvenv.cfg` |

- The default is `cache` and `build`. `--include all` adds the rest, and `--only` limits the run to
  the kinds you list.
- A folder named `build` or `dist` with no project file beside it is left alone, and so is a
  `build` folder that holds Python packages (it is source code). `.git` folders are never entered.
- **Age:** the age shown is how long ago anything inside last changed; `--older-than DAYS` keeps
  fresher things.
- **Safe by default:** nothing is deleted without `--apply`. Symbolic links are never followed, and the
  tool refuses to scan the top of a drive or your whole home folder.
- Exit codes: 0 fine, 1 something couldn't be deleted, 2 bad options or folder.

## Example
`workspace --include deps,venv`

```
117.2 KB  build      0d  rust-thing\target
  70.3 KB  venv       0d  py-tool\.venv
  70.3 KB  deps       0d  web-app\node_modules
   9.4 KB  build      0d  web-app\dist
   3.1 KB  cache      0d  py-tool\__pycache__
   2.3 KB  build      0d  py-tool\build
    800 B  cache      0d  py-tool\.pytest_cache

7 folder(s), 273.5 KB could be freed. Dry run: nothing was deleted. Add --apply to delete them.
```

## Notes
- Everything it removes can be recreated (`pip install`, `npm install`, a rebuild), but that takes time
  and sometimes network access, so skim the list before using `--apply`.
- A deleted folder is gone for good: it doesn't go to the recycle bin.
- Run it on a folder of projects, not on a folder where your own files are called `build` or `dist`
  next to a `package.json` you wrote by hand.

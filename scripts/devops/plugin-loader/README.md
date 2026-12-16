# plugin-loader

## Purpose
Keep small add-on scripts ("plugins") in a folder and run whichever you need by name. Listing the
folder is safe: it reads each file without running it, so you can see what is there, what each one
does and whether any is broken before you run anything.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
python plugin_loader.py plugins/                       # list the plugins
python plugin_loader.py plugins/ --check               # exit 1 if any plugin has a problem
python plugin_loader.py plugins/ --run hello --args "Ada Grace"
python plugin_loader.py plugins/ --format json
```

A plugin is a `.py` file in the folder. Files starting with `_` are ignored, so you can keep shared
helper code there.

```python
"""Say hello to someone."""      # the first docstring line is the description if there is no DESCRIPTION
NAME = "hello"                   # optional: defaults to the file name
DESCRIPTION = "Greet people by name"
VERSION = "1.0"                  # optional

def run(args):                   # required: args is a list of strings
    print("Hello,", " ".join(args) or "world")
    return 0                     # an exit code; or return text to have it printed
```

- **What `run` may return:** nothing or `True` (success), `False` (failure), a whole number (the exit
  code), or text, which is printed.
- **`--run NAME`** loads that one plugin (by `NAME` or file name) and calls `run(args)`; `--args`
  gives it its arguments as one string. A plugin that raises an error is reported with its message,
  not a traceback, and the exit code is 1.
- **Problems** shown in the list: the file has a syntax error, has no `run` function, or uses a
  name another plugin already has. Such a plugin is not run.
- Exit codes: 0 fine, 1 a plugin failed (or `--check` found problems), 2 unknown plugin or options.

## Example
`plugins`

```
broken   (no description)   [PROBLEM: can't be read (line 3: expected ':')]
hello    Greet people by name v1.0
noentry  A file without a run function.   [PROBLEM: has no run(args) function]
shout    Print the arguments in capital letters.

4 plugin(s). Run one with --run NAME.
```

## Notes
- **A plugin is ordinary Python and can do anything you can.** Only run plugins you wrote or have
  read. Listing and `--check` never run plugin code; only `--run` does, and only the one you name.
- `NAME`, `DESCRIPTION` and `VERSION` are read as plain text values; if you compute them in code,
  they are ignored when listing.

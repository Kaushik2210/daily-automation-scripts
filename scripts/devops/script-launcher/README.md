# script-launcher

## Purpose
Browse the scripts in this repository and run one without remembering which folder it lives in. It
lists everything with a one-line description taken from each README, searches by name or topic,
shows usage, and runs a script with the arguments you give it.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
python script_launcher.py                          # list every script, grouped by category
python script_launcher.py --category text
python script_launcher.py --search backup
python script_launcher.py --show word-counter      # purpose and usage from its README
python script_launcher.py --run word-counter --args "notes.txt --top 5"
python script_launcher.py --run counter --dry-run  # print the command without running it
python script_launcher.py --menu                   # pick from a prompt
```

- Run it from the repository folder, or point at it with `--root`. A script is any
  `scripts/<category>/<name>/<name_with_underscores>.py`.
- **Names:** a unique part of a name is enough (`--run sorter`). If several match, they are listed
  and nothing runs.
- **`--run`** starts the script with the same Python that runs the launcher, in your current
  folder, and returns the script's own exit code. Pass its options as one string with `--args`.
  The launcher adds nothing: a script that previews by default still previews, and still needs its
  own `--apply`.
- `--format json` gives the list or details as JSON for other programs.
- Exit codes: 0 fine, 1 nothing found, 2 unknown or ambiguous name or unreadable `--args`.

## Example
`--root mini-repo`

```
devops
  health-poller  Poll a list of URLs and report which ones are down.

files
  file-sorter    
  old-tool       Left over from an earlier idea.

text
  line-deduper   Remove duplicate lines from a file, keeping the original order.
  word-counter   Count lines, words and characters in text files.

5 script(s). Use --show NAME for usage, --run NAME to run one.
```

## Notes
- Descriptions come from the first sentence of each README's Purpose section, so a README that has
  no Purpose heading shows a blank description.
- The browser version of this tool can list and show scripts but not run them.
- Nothing is changed by listing, searching or showing.

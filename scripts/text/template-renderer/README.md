# template-renderer

## Purpose
Fill in a text template with data from a JSON file: reports, emails, config files, release notes.
The template language is small and safe: it can print values, loop and branch, and nothing else,
so you can use templates someone else wrote without trusting them with your computer.

## Install
No dependencies beyond Python 3.11+.

## Usage
```
python template_renderer.py report.txt --data data.json
python template_renderer.py report.txt --data data.json -o report-final.txt
python template_renderer.py greeting.txt --set name=Ada --set owner.team=platform
python template_renderer.py page.html --data data.json --autoescape
```

What a template can contain:

| Write this | To do this |
| --- | --- |
| `{{ team }}`, `{{ owner.name }}`, `{{ tasks.0 }}`, `{{ tasks[1] }}` | print a value |
| `{{ team \| upper }}`, `{{ items \| sort \| join(", ") }}` | change it with filters |
| `{% if n > 3 and ok %}...{% elif x %}...{% else %}...{% endif %}` | choose what to show |
| `{% for t in tasks %}{{ loop.index }}. {{ t.title }}{% endfor %}` | repeat for each item |
| `{% for k, v in settings %}` | loop over a JSON object's keys and values |
| `{# a note to yourself #}` | leave a comment out of the output |

- **Filters:** `upper lower title capitalize trim length join(sep) round(n) int float string abs
  sum sort reverse first last replace(a, b) truncate(n) default(value) escape safe`.
- **Loop info:** inside a loop, `loop.index` (from 1), `loop.index0`, `loop.first`, `loop.last` and
  `loop.length`.
- **Conditions:** `== != < > <= >= and or not in`, and parentheses.
- **Missing values:** a name that isn't in the data is an error that names the template line, so
  typos don't quietly produce blanks. Use `{{ owner.name | default("nobody") }}` when a value can
  be missing; in `{% if %}` a missing name simply counts as false. `--lenient` prints missing names
  as empty text instead of failing.
- **`--set KEY=VALUE`** adds or overrides values (dotted keys like `owner.name` work; a value is
  read as JSON when possible, so `--set count=3` is a number).
- `--autoescape` turns `&`, `<` and `>` in printed values into HTML entities; add `| safe` to
  print a value as it is.
- `-o FILE` writes the result to a file; it refuses to overwrite one unless you add `--force`.

## Example
`report-template.txt --data report-data.json`

```
Report for PLATFORM (2026-11-16 to 2026-11-22)
Releases: 1.4.0, 1.4.1

Tasks (4):
1. Fix The Login Bug [done]
2. Upgrade The Database [BLOCKED: waiting for approval]
3. Write The Release Notes [open]
4. Review The Roadmap [BLOCKED: unknown]

Budget used: 4210.5 of 5000 (84%)
Owner: Ada
```

## Notes
- JSON `true`, `false` and `null` print as `true`, `false` and nothing; numbers that are whole
  print without decimals.
- Templates can only read the data you pass in, not call functions or use Python attributes, and
  loops and output size are capped, so a bad template can't run away with your computer.
- The data must be a JSON object at the top level.

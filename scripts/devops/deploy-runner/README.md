# deploy-runner

## Purpose
Turn your deploy steps into a checklist that a script walks through for you: ask the questions a
careful person would ask, run the commands in order, stop at the first failure, and tell you which
step to resume from. It shows the whole plan first and only does anything when you add `--apply`.

## Install
```
pip install -r requirements.txt
```
It needs PyYAML and Python 3.11+.

## Usage
```
python deploy_runner.py checklist.yml                      # preview: shows each step, runs nothing
python deploy_runner.py checklist.yml --apply              # really run it, asking at each confirmation
python deploy_runner.py checklist.yml --apply --yes        # answer yes to plain confirmations
python deploy_runner.py checklist.yml --apply --var version=1.4.1 --log deploys.jsonl
python deploy_runner.py checklist.yml --apply --from-step 4    # resume after fixing a failure
```

A checklist is YAML or JSON:
```yaml
name: Release ${version}
vars: {version: 1.4.0, env: production}
steps:
  - name: CI is green
    confirm: Did CI pass on main?
  - name: Run the tests
    run: python -m pytest -q
    timeout: 600                 # seconds, default 300
  - name: Verify the version
    check: python -c "print('${version}')"     # must exit with 0
  - name: Deploy
    confirm: Deploy ${version} to ${env}?
    type_to_confirm: production   # the user must type this exact word
    run: ./deploy.sh ${env}
  - name: Tell the team
    confirm: "Post in #releases?"       # quote text that contains a #
    optional: true                # may be skipped; a failure here doesn't stop the run
```

- Every step has a `name` and at least one of `confirm`, `run` or `check`. Other options:
  `continue_on_error`, `cwd`, `env` (extra environment variables) and `timeout`.
- `${name}` is filled in from `vars:` or `--var NAME=VALUE`. An undefined name is an error
  *before* anything runs.
- Commands run **without a shell**, so a stray character in a variable can't be turned into another
  command. Add `shell: true` to a step if you really need pipes or redirects.
- `--yes` answers plain confirmations, but a step with `type_to_confirm` always makes you type the
  phrase, which is the safeguard for production.
- `--log FILE` appends one JSON line per step (name, status, time) so there is a record of who ran
  what and when.
- The exit code is 1 if a step failed or a confirmation was declined.

## Example
`deploy-checklist.yml`

```
Release 1.4.0: 7 step(s)  [preview only, nothing will be run; add --apply]

[1/7] CI is green
      would ask: Did the CI run on main pass for 1.4.0?
[2/7] Run the unit tests
      would run: python -m pytest -q
[3/7] Build the package
      would run: python -m build
[4/7] Check the version file
      would check (must exit 0): python -c "print('1.4.0')"
[5/7] Tag the release
      would run: git tag v1.4.0
[6/7] Push to production
      would ask: Ready to deploy 1.4.0 to production?; run: ./deploy.sh production
[7/7] Tell the team
      would ask: Post the release note in #releases?  (optional)
```

## Notes
- The preview reads the file and fills in the variables; it never runs a command or asks a question.
- Output from commands is shown indented; on a long output only the last lines are printed.
- This runs your commands exactly as written, so treat a checklist like code and review changes to
  it.

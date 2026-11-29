"""Run a deploy checklist step by step, with confirmations. Previews first; --apply runs it."""
import argparse
import json
import os
import re
import shlex
import subprocess  # web-ok: commands only run with --apply; the preview works offline
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml

VAR = re.compile(r"\$\{(\w+)\}")
KINDS = ("confirm", "run", "check")


def load(path):
    text = path.read_text(encoding="utf-8")
    return check_shape(json.loads(text) if path.suffix.lower() == ".json"
                       else yaml.safe_load(text))


def check_shape(data):
    """A checklist is a mapping with a non-empty steps list (a bare list is also accepted)."""
    if isinstance(data, list):
        data = {"steps": data}
    if not isinstance(data, dict) or not isinstance(data.get("steps"), list) or not data["steps"]:
        raise ValueError("the checklist needs a 'steps:' list")
    return data


def substitute(text, variables, where):
    def fill(match):
        if match.group(1) not in variables:
            raise ValueError(f"{where} uses ${{{match.group(1)}}}, which isn't defined "
                             "(add it under vars: or pass --var NAME=VALUE)")
        return str(variables[match.group(1)])
    return VAR.sub(fill, str(text))


def prepare(data, overrides):
    """Validate the checklist and fill in ${variables}. Returns (title, steps)."""
    data = check_shape(data)
    variables = {str(k): v for k, v in (data.get("vars") or {}).items()}
    variables.update(overrides)
    steps = []
    for number, raw in enumerate(data["steps"], 1):
        if not isinstance(raw, dict) or not raw.get("name"):
            raise ValueError(f"step {number} needs a name")
        if not any(raw.get(kind) for kind in KINDS):
            raise ValueError(f"step {number} ('{raw['name']}') needs confirm:, run: or check:")
        if raw.get("run") and raw.get("check"):
            raise ValueError(f"step {number} ('{raw['name']}') can't have both run: and check:")
        where = f"step {number}"
        step = {"number": number, "name": substitute(raw["name"], variables, where),
                "optional": bool(raw.get("optional")),
                "continue_on_error": bool(raw.get("continue_on_error")),
                "timeout": float(raw.get("timeout", 300)), "cwd": raw.get("cwd"),
                "env": {str(k): substitute(v, variables, where)
                        for k, v in (raw.get("env") or {}).items()}}
        for key in ("confirm", "run", "check", "type_to_confirm"):
            step[key] = substitute(raw[key], variables, where) if raw.get(key) else None
        if raw.get("shell"):
            step["shell"] = True
        steps.append(step)
    return str(data.get("name", "Checklist")), steps


def split_command(command):
    """Split like a shell would, but keep Windows backslashes and drop surrounding quotes."""
    parts = shlex.split(command, posix=os.name != "nt")
    return [p[1:-1] if len(p) > 1 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]


def describe(step):
    parts = []
    if step["confirm"]:
        parts.append(f"ask: {step['confirm']}")
    if step["type_to_confirm"]:
        parts.append(f"type '{step['type_to_confirm']}' to continue")
    if step["run"]:
        parts.append(f"run: {step['run']}")
    if step["check"]:
        parts.append(f"check (must exit 0): {step['check']}")
    return "; ".join(parts)


def execute(command, step, runner=subprocess.run):
    """Run one command. Returns (ok, output text)."""
    environment = {**os.environ, **step["env"]}
    shell = bool(step.get("shell"))
    try:
        done = runner(command if shell else split_command(command), shell=shell,
                      capture_output=True, text=True, timeout=step["timeout"], cwd=step["cwd"],
                      env=environment, check=False)
    except subprocess.TimeoutExpired:
        return False, f"timed out after {step['timeout']:g} seconds"
    except (OSError, ValueError) as err:
        return False, str(err)
    output = (done.stdout or "") + (done.stderr or "")
    return done.returncode == 0, output.strip() or f"(exit code {done.returncode})"


def run_checklist(steps, apply, ask=input, auto_yes=False, runner=subprocess.run, out=print,
                  start_at=1, log=None):
    """Go through the steps. Returns a list of {number, name, status, detail}."""
    results = []

    def record(step, status, detail=""):
        entry = {"number": step["number"], "name": step["name"], "status": status,
                 "detail": detail, "time": datetime.now().isoformat(timespec="seconds")}
        results.append(entry)
        if log:
            log.write(json.dumps(entry) + "\n")
            log.flush()

    for step in steps:
        label = f"[{step['number']}/{len(steps)}] {step['name']}"
        if step["number"] < start_at:
            out(f"{label}  skipped (starting at step {start_at})")
            record(step, "skipped", "before --from-step")
            continue
        if not apply:
            tail = "  (optional)" if step["optional"] else ""
            out(f"{label}\n      would {describe(step)}{tail}")
            record(step, "planned")
            continue
        out(label)
        if step["confirm"] and step["type_to_confirm"]:
            out(f"      {step['confirm']}")  # the typed phrase below is the confirmation
        elif step["confirm"]:
            answer = "y" if auto_yes else ask(
                f"      {step['confirm']} [y/N] " + ("(s to skip) " if step["optional"] else ""))
            answer = answer.strip().lower()
            if step["optional"] and answer in ("s", "skip", "n", "no"):
                out("      skipped")
                record(step, "skipped", "declined optional step")
                continue
            if answer not in ("y", "yes"):
                out("      stopped: not confirmed")
                record(step, "aborted", "not confirmed")
                break
        if step["type_to_confirm"]:
            typed = ask(f"      Type '{step['type_to_confirm']}' to continue: ").strip()
            if typed != step["type_to_confirm"]:
                out("      stopped: the phrase didn't match")
                record(step, "aborted", "typed confirmation did not match")
                break
        command = step["run"] or step["check"]
        if command:
            started = time.monotonic()
            ok, output = execute(command, step, runner)
            seconds = time.monotonic() - started
            for line in output.splitlines()[-15:]:
                out(f"      | {line}")
            if ok:
                out(f"      ok ({seconds:.1f}s)")
                record(step, "ok", f"{seconds:.1f}s")
            else:
                out(f"      FAILED ({seconds:.1f}s)")
                record(step, "failed", output[-300:])
                if not (step["continue_on_error"] or step["optional"]):
                    break
        else:
            record(step, "ok", "confirmed")
    return results


def main(argv=None, ask=input):
    parser = argparse.ArgumentParser(description="Run a deploy checklist with confirmations.")
    parser.add_argument("checklist", type=Path, help="YAML or JSON checklist")
    parser.add_argument("--apply", action="store_true",
                        help="really run it (default only shows the plan)")
    parser.add_argument("--yes", action="store_true",
                        help="answer yes to plain confirmations (typed phrases still ask)")
    parser.add_argument("--var", action="append", default=[], metavar="NAME=VALUE",
                        help="set or override a ${variable} (repeatable)")
    parser.add_argument("--from-step", type=int, default=1, help="resume at this step number (1)")
    parser.add_argument("--log", type=Path, help="append a JSON line per step to this file")
    args = parser.parse_args(argv)
    overrides = {}
    for item in args.var:
        name, sep, value = item.partition("=")
        if not sep or not name:
            parser.error(f"--var needs NAME=VALUE, got '{item}'")
        overrides[name] = value
    try:
        title, steps = prepare(load(args.checklist), overrides)
    except (OSError, ValueError, yaml.YAMLError, UnicodeDecodeError) as err:
        print(f"Can't use that checklist: {err}", file=sys.stderr)
        return 1
    if not 1 <= args.from_step <= len(steps):
        parser.error(f"--from-step must be between 1 and {len(steps)}")
    print(f"{title}: {len(steps)} step(s)" + ("" if args.apply else
          "  [preview only, nothing will be run; add --apply]") + "\n")
    log = args.log.open("a", encoding="utf-8") if args.log and args.apply else None
    try:
        results = run_checklist(steps, args.apply, ask, args.yes, start_at=args.from_step, log=log)
    except (EOFError, KeyboardInterrupt):
        print("\nStopped by the user.", file=sys.stderr)
        return 1
    finally:
        if log:
            log.close()
    stopped = [r for r in results if stopped_the_run(steps, r)]
    if args.apply:
        done = sum(r["status"] == "ok" for r in results)
        print(f"\n{done} step(s) done, {len(stopped)} stopped the run, "
              f"{len(steps) - len(results)} not reached.")
        if stopped:
            print(f"Fix the problem, then resume with --from-step {stopped[0]['number']}.")
    return 1 if stopped else 0


def stopped_the_run(steps, result):
    """True for a declined confirmation, or a failure that wasn't marked as tolerable."""
    if result["status"] == "aborted":
        return True
    step = steps[result["number"] - 1]
    return result["status"] == "failed" and not (step["continue_on_error"] or step["optional"])


if __name__ == "__main__":
    sys.exit(main())

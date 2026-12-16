"""Summarise `terraform show -json` plan output: what is added, changed, destroyed or replaced."""
import argparse
import json
import sys
from pathlib import Path

STATEFUL = ("aws_db_instance", "aws_rds_", "aws_s3_bucket", "aws_dynamodb_table", "aws_ebs_volume",
            "aws_efs_file_system", "aws_elasticache_", "aws_kms_key", "google_sql_",
            "google_storage_bucket", "azurerm_mssql", "azurerm_postgresql",
            "azurerm_storage_account", "azurerm_key_vault", "kubernetes_persistent_volume",
            "random_password", "tls_private_key")
SYMBOLS = {"create": "+", "update": "~", "delete": "-", "replace": "!"}
ORDER = ["replace", "delete", "update", "create"]


def classify(actions):
    """Terraform's action list -> create, update, delete, replace, read or noop."""
    actions = list(actions or [])
    if set(actions) == {"delete", "create"}:
        return "replace"
    return {"create": "create", "update": "update", "delete": "delete", "read": "read",
            "no-op": "noop"}.get(actions[0] if len(actions) == 1 else "", "noop")


def flatten(value, prefix=""):
    """{'a': {'b': 1}, 'c': [1, 2]} -> {'a.b': 1, 'c.0': 1, 'c.1': 2}"""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            out.update(flatten(item, f"{prefix}.{key}" if prefix else str(key)))
        return out or ({prefix: {}} if prefix else {})
    if isinstance(value, list):
        out = {}
        for index, item in enumerate(value):
            out.update(flatten(item, f"{prefix}.{index}" if prefix else str(index)))
        return out or ({prefix: []} if prefix else {})
    return {prefix: value}


def show(value):
    return "(none)" if value is None else json.dumps(value) if not isinstance(value, str) else value


def attribute_changes(change, limit):
    """[(attribute, before text, after text)] for what differs, hiding sensitive values."""
    before, after = flatten(change.get("before") or {}), flatten(change.get("after") or {})
    hidden = {k for k, v in {**flatten(change.get("before_sensitive") or {}),
                             **flatten(change.get("after_sensitive") or {})}.items() if v is True}
    unknown = {k for k, v in flatten(change.get("after_unknown") or {}).items() if v is True}
    rows = []
    for key in sorted(set(before) | set(after) | unknown):
        old, new = before.get(key), after.get(key)
        if key in unknown:
            new_text = "(known after apply)"
        elif old == new:
            continue
        else:
            new_text = show(new)
        old_text = show(old)
        if key in hidden:
            old_text = "(sensitive)" if key in before else "(none)"
            new_text = "(sensitive)" if key in after or key in unknown else new_text
        rows.append((key, old_text, new_text))
    return rows[:limit], max(0, len(rows) - limit)


def summarise(plan, limit=6):
    changes = []
    for rc in plan.get("resource_changes") or []:
        change = rc.get("change") or {}
        kind = classify(change.get("actions"))
        item = {"address": rc.get("address", "?"), "type": rc.get("type", ""),
                "module": rc.get("module_address", ""), "kind": kind, "mode": rc.get("mode"),
                "forced_by": [".".join(map(str, p)) for p in change.get("replace_paths") or []]}
        if kind in ("update", "replace"):
            item["attributes"], item["more"] = attribute_changes(change, limit)
        item["risky"] = (kind in ("delete", "replace")
                         and any(rc.get("type", "").startswith(p) for p in STATEFUL))
        changes.append(item)
    counts = {kind: sum(c["kind"] == kind for c in changes)
              for kind in ("create", "update", "delete", "replace", "read", "noop")}
    outputs = []
    for name, out in (plan.get("output_changes") or {}).items():
        kind = classify(out.get("actions"))
        if kind != "noop":
            outputs.append({"name": name, "kind": kind,
                            "after": "(known after apply)" if out.get("after_unknown")
                            else show(out.get("after")), "before": show(out.get("before"))})
    totals = {"add": counts["create"] + counts["replace"], "change": counts["update"],
              "destroy": counts["delete"] + counts["replace"]}
    return {"terraform_version": plan.get("terraform_version"), "counts": counts, "totals": totals,
            "changes": changes, "outputs": outputs}


def render_text(summary, only, markdown=False):
    totals, counts = summary["totals"], summary["counts"]
    title = (f"Plan: {totals['add']} to add, {totals['change']} to change, "
             f"{totals['destroy']} to destroy")
    if counts["replace"]:
        title += f" ({counts['replace']} of them replacements)"
    lines = [f"**{title}**" if markdown else title]
    if not any(totals.values()):
        return "\n".join(lines + ["", "No changes. Your infrastructure matches the configuration."])
    risky = [c for c in summary["changes"] if c["risky"]]
    if risky:
        lines += ["", "Data-loss risk (stateful resources that will be destroyed):"]
        lines += [f"  {'-' if not markdown else '*'} {c['address']} ({c['kind']})" for c in risky]
    for kind in ORDER:
        group = [c for c in summary["changes"] if c["kind"] == kind and c["mode"] == "managed"
                 and (not only or kind in only)]
        if not group:
            continue
        lines += ["", f"{kind.upper()} ({len(group)})"]
        for c in group:
            note = f"  [forced by: {', '.join(c['forced_by'])}]" if c["forced_by"] else ""
            lines.append(f"  {SYMBOLS[kind]} {c['address']}{note}")
            for attr, old, new in c.get("attributes", []):
                lines.append(f"      {attr}: {old} -> {new}")
            if c.get("more"):
                lines.append(f"      ... and {c['more']} more attribute(s)")
    reads = [c for c in summary["changes"] if c["kind"] == "read"]
    if reads and not only:
        lines += ["", f"{len(reads)} data source(s) will be read."]
    if summary["outputs"] and not only:
        lines += ["", "OUTPUTS"]
        lines += [f"  {SYMBOLS.get(o['kind'], '~')} {o['name']}: {o['before']} -> {o['after']}"
                  if o["kind"] != "create" else f"  + {o['name']}: {o['after']}"
                  for o in summary["outputs"]]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Summarise a Terraform plan (JSON).")
    parser.add_argument("plan", type=Path, nargs="?",
                        help="output of `terraform show -json plan.tfplan` (or pipe it in)")
    parser.add_argument("--only", help="show only these kinds, e.g. delete,replace")
    parser.add_argument("--max-attrs", type=int, default=6,
                        help="attributes shown per resource (6)")
    parser.add_argument("--fail-on-destroy", action="store_true",
                        help="exit 1 if anything is destroyed or replaced")
    parser.add_argument("--format", choices=["text", "markdown", "json"], default="text")
    args = parser.parse_args(argv)
    only = {k.strip() for k in args.only.split(",")} if args.only else set()
    unknown = only - set(SYMBOLS)
    if unknown or args.max_attrs < 0:
        parser.error("--only takes create, update, delete or replace; "
                     "--max-attrs can't be negative")
    try:
        text = args.plan.read_text(encoding="utf-8") if args.plan else sys.stdin.read()
        plan = json.loads(text)
        if not isinstance(plan, dict):
            raise ValueError("expected a JSON object")
        summary = summarise(plan, args.max_attrs)
    except (OSError, ValueError, UnicodeDecodeError) as err:
        print(f"Can't read the plan: {err}", file=sys.stderr)
        return 1
    if "resource_changes" not in plan and "planned_values" not in plan:
        print("That doesn't look like `terraform show -json` output (no resource_changes).",
              file=sys.stderr)
        return 1
    if args.format == "json":
        print(json.dumps(summary, indent=1))
    else:
        print(render_text(summary, only, args.format == "markdown"))
    destroying = summary["totals"]["destroy"] > 0
    return 1 if args.fail_on_destroy and destroying else 0


if __name__ == "__main__":
    sys.exit(main())

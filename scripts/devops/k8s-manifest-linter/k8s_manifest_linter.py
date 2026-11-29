"""Lint Kubernetes manifests for missing limits and probes, risky settings and broken selectors."""
import argparse
import json
import re
import sys
from pathlib import Path

import yaml

SECRET_NAME = re.compile(r"(PASSWORD|PASSWD|SECRET|TOKEN|API_?KEY|PRIVATE_?KEY|CREDENTIAL)",
                         re.IGNORECASE)
WORKLOADS = {"Deployment", "StatefulSet", "DaemonSet", "ReplicaSet", "Job", "CronJob", "Pod"}
ONE_SHOT = {"Job", "CronJob"}
REMOVED_APIS = {"extensions/v1beta1", "apps/v1beta1", "apps/v1beta2", "networking.k8s.io/v1beta1",
                "policy/v1beta1", "batch/v1beta1", "rbac.authorization.k8s.io/v1beta1"}
ORDER = {"error": 0, "warning": 1, "info": 2}


def issue(level, rule, obj, message, fix="", container=""):
    return {"level": level, "rule": rule, "object": obj, "container": container,
            "message": message, "fix": fix}


def label_of(doc):
    meta = doc.get("metadata") or {}
    return f"{doc.get('kind')}/{meta.get('namespace', 'default')}/{meta.get('name', '?')}"


def pod_parts(doc):
    """(pod spec, template labels) for a workload document, or (None, None)."""
    kind, spec = doc.get("kind"), doc.get("spec") or {}
    if kind == "Pod":
        return spec, (doc.get("metadata") or {}).get("labels") or {}
    template = (spec.get("jobTemplate", {}).get("spec", {}).get("template") if kind == "CronJob"
                else spec.get("template"))
    if not isinstance(template, dict):
        return None, None
    return template.get("spec") or {}, (template.get("metadata") or {}).get("labels") or {}


def check_container(obj, container, pod, kind):
    found = []
    name = container.get("name", "?")
    image = str(container.get("image", ""))

    def add(level, rule, message, fix=""):
        found.append(issue(level, rule, obj, message, fix, name))

    if not image:
        add("error", "image-missing", "has no image")
    elif "@sha256:" not in image and (":" not in image.rsplit("/", 1)[-1]
                                     or image.endswith(":latest")):
        add("warning", "image-tag", f"image '{image}' isn't pinned to a version",
            "use an exact tag or a digest")
    resources = container.get("resources") or {}
    if not resources.get("limits"):
        add("warning", "no-limits", "has no resource limits",
            "set resources.limits.memory (and cpu) so one pod can't starve the node")
    if not resources.get("requests"):
        add("warning", "no-requests", "has no resource requests",
            "set resources.requests so the scheduler can place it")
    if kind not in ONE_SHOT and kind != "Pod":
        if not container.get("readinessProbe"):
            add("warning", "no-readiness", "has no readinessProbe",
                "add one so traffic only reaches pods that are ready")
        if not container.get("livenessProbe"):
            add("info", "no-liveness", "has no livenessProbe",
                "add one so a hung process is restarted")
    context = container.get("securityContext") or {}
    pod_context = pod.get("securityContext") or {}
    if context.get("privileged") is True:
        add("error", "privileged", "runs as a privileged container",
            "remove privileged: true and add only the capabilities needed")
    if context.get("allowPrivilegeEscalation") is not False:
        add("warning", "privilege-escalation", "doesn't set allowPrivilegeEscalation: false",
            "add securityContext.allowPrivilegeEscalation: false")
    if not (context.get("runAsNonRoot") or pod_context.get("runAsNonRoot")):
        add("warning", "run-as-root", "may run as root", "set runAsNonRoot: true")
    if context.get("runAsUser") == 0:
        add("warning", "run-as-root", "runs as user 0 (root)", "use a non-zero runAsUser")
    if not context.get("readOnlyRootFilesystem"):
        add("info", "writable-fs", "has a writable root filesystem",
            "set readOnlyRootFilesystem: true and mount writable paths as volumes")
    added = {str(c).upper() for c in (context.get("capabilities") or {}).get("add") or []}
    if added & {"ALL", "SYS_ADMIN", "NET_ADMIN"}:
        add("warning", "capabilities", f"adds broad capabilities ({', '.join(sorted(added))})")
    for var in container.get("env") or []:
        if SECRET_NAME.search(str(var.get("name", ""))) and var.get("value") not in (None, ""):
            add("warning", "inline-secret", f"{var['name']} has a secret written into the manifest",
                "use valueFrom.secretKeyRef")
    return found


def check_workload(doc):
    kind, obj = doc["kind"], label_of(doc)
    pod, labels = pod_parts(doc)
    if pod is None:
        return [issue("error", "no-template", obj, "has no pod template (spec.template)")]
    found = []
    for flag in ("hostNetwork", "hostPID", "hostIPC"):
        if pod.get(flag) is True:
            found.append(issue("warning", "host-namespace", obj, f"sets {flag}: true",
                               "pods should use their own network and process namespaces"))
    for volume in pod.get("volumes") or []:
        if "hostPath" in volume:
            found.append(issue("warning", "host-path", obj,
                               f"mounts the host path {volume['hostPath'].get('path')}",
                               "use a PersistentVolumeClaim or emptyDir"))
    for container in (pod.get("containers") or []) + (pod.get("initContainers") or []):
        found += check_container(obj, container, pod, kind)
    if not pod.get("containers"):
        found.append(issue("error", "no-containers", obj, "has no containers"))
    spec = doc.get("spec") or {}
    if kind in ("Deployment", "StatefulSet", "DaemonSet", "ReplicaSet"):
        wanted = (spec.get("selector") or {}).get("matchLabels") or {}
        if not wanted:
            found.append(issue("error", "no-selector", obj, "has no spec.selector.matchLabels"))
        elif any(labels.get(k) != v for k, v in wanted.items()):
            found.append(issue("error", "selector-mismatch", obj,
                               f"its selector {wanted} doesn't match the pod labels {labels}",
                               "make the template labels include every selector label"))
    if kind in ("Deployment", "StatefulSet") and spec.get("replicas", 1) == 1:
        found.append(issue("info", "single-replica", obj, "runs a single replica",
                           "use 2 or more for availability during updates and node failures"))
    if (doc.get("metadata") or {}).get("namespace") in (None, "default"):
        found.append(issue("info", "default-namespace", obj, "is in the default namespace"))
    return found


def lint_documents(docs):
    found, workloads = [], []
    for doc in docs:
        if not isinstance(doc, dict) or "kind" not in doc:
            continue
        if doc.get("apiVersion") in REMOVED_APIS:
            found.append(issue("error", "removed-api", label_of(doc),
                               f"uses apiVersion {doc['apiVersion']}, which current Kubernetes "
                               "no longer serves", "update to the stable apiVersion"))
        if doc["kind"] in WORKLOADS:
            found += check_workload(doc)
            workloads.append(doc)
    for doc in docs:
        if not isinstance(doc, dict) or doc.get("kind") != "Service":
            continue
        selector = (doc.get("spec") or {}).get("selector")
        if not selector:
            continue
        namespace = (doc.get("metadata") or {}).get("namespace", "default")
        matched = any((w.get("metadata") or {}).get("namespace", "default") == namespace
                      and all((pod_parts(w)[1] or {}).get(k) == v for k, v in selector.items())
                      for w in workloads)
        if not matched:
            found.append(issue("warning", "service-selects-nothing", label_of(doc),
                               f"its selector {selector} matches no workload in this file",
                               "check the labels on the pods it should reach"))
    return found


def lint_text(text):
    try:
        docs = [d for d in yaml.safe_load_all(text) if d is not None]
    except yaml.YAMLError as err:
        mark = getattr(err, "problem_mark", None)
        where = f" (line {mark.line + 1})" if mark else ""
        problem = getattr(err, "problem", err)
        return [issue("error", "yaml", "file", f"not valid YAML{where}: {problem}")]
    if not docs:
        return [issue("error", "empty", "file", "contains no Kubernetes objects")]
    found = lint_documents(docs)
    found.sort(key=lambda f: (ORDER[f["level"]], f["object"], f["container"], f["rule"]))
    return found


def collect(paths):
    files = []
    for path in paths:
        files += sorted(p for p in path.rglob("*") if p.suffix in (".yaml", ".yml")) \
            if path.is_dir() else [path]
    return files


def main(argv=None):
    parser = argparse.ArgumentParser(description="Lint Kubernetes manifests.")
    parser.add_argument("paths", nargs="+", type=Path, help="manifest files or folders")
    parser.add_argument("--ignore", action="append", default=[], metavar="RULE",
                        help="skip a rule, e.g. no-liveness (repeatable)")
    parser.add_argument("--strict", action="store_true", help="exit 1 on warnings too")
    parser.add_argument("--format", choices=["text", "json"], default="text")
    args = parser.parse_args(argv)
    results = {}
    try:
        for path in collect(args.paths):
            results[str(path)] = [f for f in lint_text(path.read_text(encoding="utf-8"))
                                  if f["rule"] not in args.ignore]
    except (OSError, UnicodeDecodeError) as err:
        print(f"Can't read the manifests: {err}", file=sys.stderr)
        return 1
    if not results:
        print("No YAML files found.", file=sys.stderr)
        return 1
    every = [f for found in results.values() for f in found]
    counts = {level: sum(f["level"] == level for f in every) for level in ORDER}
    if args.format == "json":
        print(json.dumps({"counts": counts, "files": results}, indent=1))
    else:
        for name, found in results.items():
            print(f"{name}: {len(found)} finding(s)")
            for f in found:
                target = f"{f['object']}" + (f" [{f['container']}]" if f["container"] else "")
                print(f"\n[{f['level'].upper()}] {target}: {f['message']}  ({f['rule']})")
                if f["fix"]:
                    print(f"    fix: {f['fix']}")
        print(f"\n{counts['error']} error(s), {counts['warning']} warning(s), "
              f"{counts['info']} suggestion(s) in {len(results)} file(s).")
    return 1 if counts["error"] or (args.strict and counts["warning"]) else 0


if __name__ == "__main__":
    sys.exit(main())

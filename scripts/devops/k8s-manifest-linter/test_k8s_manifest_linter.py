import json

import k8s_manifest_linter as kml
import pytest

GOOD = """apiVersion: apps/v1
kind: Deployment
metadata: {name: api, namespace: shop}
spec:
  replicas: 3
  selector: {matchLabels: {app: api}}
  template:
    metadata: {labels: {app: api}}
    spec:
      containers:
        - name: api
          image: registry.example.com/shop/api:1.4.2
          resources:
            requests: {cpu: 100m, memory: 128Mi}
            limits: {cpu: 500m, memory: 256Mi}
          livenessProbe: {httpGet: {path: /healthz, port: 8080}}
          readinessProbe: {httpGet: {path: /ready, port: 8080}}
          securityContext:
            runAsNonRoot: true
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
"""
BAD = """apiVersion: apps/v1
kind: Deployment
metadata: {name: web, namespace: shop}
spec:
  replicas: 1
  selector: {matchLabels: {app: web}}
  template:
    metadata: {labels: {app: web-frontend}}
    spec:
      hostNetwork: true
      volumes:
        - name: host
          hostPath: {path: /var/log}
      containers:
        - name: web
          image: nginx:latest
          env:
            - {name: DB_PASSWORD, value: hunter2}
            - {name: MODE, value: prod}
          securityContext:
            privileged: true
            runAsUser: 0
            capabilities: {add: [SYS_ADMIN]}
        - name: sidecar
          image: busybox
          resources: {requests: {cpu: 50m}}
---
apiVersion: v1
kind: Service
metadata: {name: web, namespace: shop}
spec:
  selector: {app: web}
  ports: [{port: 80}]
"""


def pick(found, rule, container=None):
    return [f for f in found if f["rule"] == rule and (container is None
                                                      or f["container"] == container)]


def test_a_good_deployment_is_clean():
    assert kml.lint_text(GOOD) == []


def test_bad_deployment_findings():
    found = kml.lint_text(BAD)
    rules = {f["rule"] for f in found}
    assert {"selector-mismatch", "privileged", "host-namespace", "host-path", "inline-secret",
            "no-limits", "no-requests", "no-readiness", "no-liveness", "image-tag",
            "run-as-root", "privilege-escalation", "capabilities", "single-replica",
            "service-selects-nothing", "writable-fs"} <= rules
    assert pick(found, "selector-mismatch")[0]["level"] == "error"
    assert pick(found, "privileged")[0]["container"] == "web"
    assert {f["container"] for f in pick(found, "image-tag")} == {"web", "sidecar"}
    assert len(pick(found, "inline-secret")) == 1 and "DB_PASSWORD" in pick(
        found, "inline-secret")[0]["message"]  # MODE isn't a secret name
    assert [f["container"] for f in pick(found, "no-requests")] == ["web"]  # sidecar has some
    assert pick(found, "no-limits", "sidecar") != []


def test_findings_are_sorted_errors_first():
    levels = [f["level"] for f in kml.lint_text(BAD)]
    assert levels == sorted(levels, key=kml.ORDER.get)


def test_service_matching_across_documents():
    assert not pick(kml.lint_text(GOOD + "---\napiVersion: v1\nkind: Service\nmetadata: "
                                  "{name: s, namespace: shop}\nspec: {selector: {app: api}}\n"),
                    "service-selects-nothing")
    other_namespace = GOOD + ("---\napiVersion: v1\nkind: Service\nmetadata: {name: s}\n"
                              "spec: {selector: {app: api}}\n")
    assert pick(kml.lint_text(other_namespace), "service-selects-nothing")


def test_pod_cronjob_and_job_are_handled_without_probe_noise():
    cron = """apiVersion: batch/v1
kind: CronJob
metadata: {name: nightly, namespace: ops}
spec:
  schedule: "0 2 * * *"
  jobTemplate:
    spec:
      template:
        spec:
          containers:
            - name: run
              image: tools:2.1
              resources: {requests: {cpu: 1}, limits: {cpu: 1, memory: 1Gi}}
              securityContext: {runAsNonRoot: true, allowPrivilegeEscalation: false,
                                readOnlyRootFilesystem: true}
"""
    assert kml.lint_text(cron) == []
    pod = """apiVersion: v1
kind: Pod
metadata: {name: p, namespace: ops}
spec:
  containers: [{name: c, image: x:1}]
"""
    rules = {f["rule"] for f in kml.lint_text(pod)}
    assert "no-readiness" not in rules and "no-limits" in rules


def test_pod_level_security_context_counts():
    text = GOOD.replace("securityContext:\n            runAsNonRoot: true\n",
                        "securityContext:\n").replace(
        "      containers:", "      securityContext: {runAsNonRoot: true}\n      containers:")
    assert not pick(kml.lint_text(text), "run-as-root")


def test_removed_apis_and_missing_pieces():
    old = "apiVersion: extensions/v1beta1\nkind: Deployment\nmetadata: {name: x}\nspec: {}\n"
    found = kml.lint_text(old)
    assert pick(found, "removed-api")[0]["level"] == "error"
    assert pick(found, "no-template")
    empty_selector = GOOD.replace("selector: {matchLabels: {app: api}}", "selector: {}")
    assert pick(kml.lint_text(empty_selector), "no-selector")
    no_containers = GOOD.split("containers:")[0] + "containers: []\n"
    assert pick(kml.lint_text(no_containers), "no-containers")


@pytest.mark.parametrize("text,rule", [("a: [unclosed", "yaml"), ("", "empty"),
                                       ("---\n---\n", "empty")])
def test_unusable_files(text, rule):
    found = kml.lint_text(text)
    assert [f["rule"] for f in found] == [rule]


def test_non_kubernetes_yaml_is_ignored():
    assert kml.lint_text("name: ci\non: push\njobs: {}\n") == []


def test_cli(tmp_path, capsys):
    folder = tmp_path / "k8s"
    folder.mkdir()
    (folder / "good.yaml").write_text(GOOD)
    (folder / "bad.yml").write_text(BAD)
    (folder / "notes.txt").write_text("ignored")
    assert kml.main([str(folder)]) == 1
    out = capsys.readouterr().out
    assert "good.yaml: 0 finding(s)" in out and "bad.yml:" in out
    assert "[ERROR] Deployment/shop/web [web]: runs as a privileged container  (privileged)" in out
    assert "file(s)." in out
    assert kml.main([str(folder / "good.yaml")]) == 0
    capsys.readouterr()
    assert kml.main([str(folder / "bad.yml"), "--ignore", "privileged", "--ignore",
                     "selector-mismatch", "--ignore", "removed-api", "--ignore", "no-selector",
                     "--format", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["counts"]["error"] == 0 and data["counts"]["warning"] > 3
    assert kml.main([str(folder / "bad.yml"), "--ignore", "privileged", "--ignore",
                     "selector-mismatch", "--strict"]) == 1


def test_cli_errors(tmp_path, capsys):
    assert kml.main([str(tmp_path / "missing.yaml")]) == 1
    assert "Can't read" in capsys.readouterr().err
    assert kml.main([str(tmp_path)]) == 1
    assert "No YAML files found" in capsys.readouterr().err

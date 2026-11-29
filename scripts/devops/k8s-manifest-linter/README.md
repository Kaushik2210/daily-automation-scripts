# k8s-manifest-linter

## Purpose
Lint Kubernetes YAML before it reaches a cluster: containers with no resource limits or probes,
`:latest` images, privileged pods, secrets written into the manifest, and selectors that don't match
the pods they are meant to select. Every finding says what is wrong, where, and how to fix it.

## Install
```
pip install -r requirements.txt
```
It needs PyYAML and Python 3.11+. It doesn't need `kubectl` or a cluster.

## Usage
```
python k8s_manifest_linter.py deployment.yaml
python k8s_manifest_linter.py k8s/                       # every .yaml/.yml file in the folder
python k8s_manifest_linter.py k8s/ --ignore no-liveness --ignore single-replica
python k8s_manifest_linter.py k8s/ --strict              # warnings fail too
python k8s_manifest_linter.py k8s/ --format json
```

Files can hold several documents separated by `---`. Exit code 1 means an **error** was found (or a
warning with `--strict`).

| Level | What it catches |
|---|---|
| error | selector doesn't match the pod template labels; privileged container; no containers; removed `apiVersion`s such as `extensions/v1beta1`; invalid YAML |
| warning | no resource limits or requests; no readinessProbe; image without a tag or `:latest`; may run as root; no `allowPrivilegeEscalation: false`; broad capabilities; `hostNetwork`/`hostPID`/`hostIPC`; `hostPath` volumes; secrets as plain `env` values; a Service whose selector matches no workload |
| info | no livenessProbe; writable root filesystem; a single replica; the default namespace |

Each finding ends with a rule name such as `no-limits`, which you can pass to `--ignore`. Probes are
not required for Jobs, CronJobs or bare Pods, where they don't apply.

## Example
`k8s-app.yaml`

```
k8s-app.yaml: 21 finding(s)

[ERROR] Deployment/shop/web: its selector {'app': 'web'} doesn't match the pod labels {'app': 'web-frontend'}  (selector-mismatch)
    fix: make the template labels include every selector label

[ERROR] Deployment/shop/web [web]: runs as a privileged container  (privileged)
    fix: remove privileged: true and add only the capabilities needed

[WARNING] Deployment/shop/web: sets hostNetwork: true  (host-namespace)
    fix: pods should use their own network and process namespaces

[WARNING] Deployment/shop/web [sidecar]: image 'busybox' isn't pinned to a version  (image-tag)
    fix: use an exact tag or a digest

[WARNING] Deployment/shop/web [sidecar]: has no resource limits  (no-limits)
    fix: set resources.limits.memory (and cpu) so one pod can't starve the node

[WARNING] Deployment/shop/web [sidecar]: has no readinessProbe  (no-readiness)
    fix: add one so traffic only reaches pods that are ready

[WARNING] Deployment/shop/web [sidecar]: doesn't set allowPrivilegeEscalation: false  (privilege-escalation)
    fix: add securityContext.allowPrivilegeEscalation: false

[WARNING] Deployment/shop/web [sidecar]: may run as root  (run-as-root)
    fix: set runAsNonRoot: true

[WARNING] Deployment/shop/web [web]: image 'nginx:latest' isn't pinned to a version  (image-tag)
    fix: use an exact tag or a digest

[WARNING] Deployment/shop/web [web]: DB_PASSWORD has a secret written into the manifest  (inline-secret)
    fix: use valueFrom.secretKeyRef

[WARNING] Deployment/shop/web [web]: has no resource limits  (no-limits)
    fix: set resources.limits.memory (and cpu) so one pod can't starve the node

[WARNING] Deployment/shop/web [web]: has no readinessProbe  (no-readiness)
    fix: add one so traffic only reaches pods that are ready

[WARNING] Deployment/shop/web [web]: has no resource requests  (no-requests)
    fix: set resources.requests so the scheduler can place it

[WARNING] Deployment/shop/web [web]: doesn't set allowPrivilegeEscalation: false  (privilege-escalation)
    fix: add securityContext.allowPrivilegeEscalation: false

[WARNING] Deployment/shop/web [web]: may run as root  (run-as-root)
    fix: set runAsNonRoot: true

[WARNING] Service/shop/web: its selector {'app': 'web'} matches no workload in this file  (service-selects-nothing)
    fix: check the labels on the pods it should reach

[INFO] Deployment/shop/web: runs a single replica  (single-replica)
    fix: use 2 or more for availability during updates and node failures

[INFO] Deployment/shop/web [sidecar]: has no livenessProbe  (no-liveness)
    fix: add one so a hung process is restarted

[INFO] Deployment/shop/web [sidecar]: has a writable root filesystem  (writable-fs)
    fix: set readOnlyRootFilesystem: true and mount writable paths as volumes

[INFO] Deployment/shop/web [web]: has no livenessProbe  (no-liveness)
    fix: add one so a hung process is restarted

[INFO] Deployment/shop/web [web]: has a writable root filesystem  (writable-fs)
    fix: set readOnlyRootFilesystem: true and mount writable paths as volumes

2 error(s), 14 warning(s), 5 suggestion(s) in 1 file(s).
```

## Notes
- A Service is only matched against workloads in the same file(s) and namespace.
- It lints what is written in the manifests; it doesn't know about admission policies or defaults
  that your cluster adds later.
- `kubectl apply --dry-run=server` checks validity against a real cluster; this tool checks
  practices that Kubernetes accepts without complaint.

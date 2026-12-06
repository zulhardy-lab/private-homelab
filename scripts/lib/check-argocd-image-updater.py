"""Fails if ansible/files/k8s/argocd-image-updater.yaml breaks the limits set for ArgoCD Image Updater.

Why: it is one more pod on 2 GB workers, it can write to Git, and upstream ships it with large limits and cluster-wide
roles. The file must keep it small and namespaced (docs/ARGOCD.md, "Image Updater"). Usage: check-argocd-image-updater.py FILE
"""
import re
import sys

import yaml


class StrictLoader(yaml.SafeLoader):
    """Like SafeLoader, but a duplicate key in a mapping is an error (plain PyYAML silently keeps the last one)."""


def _no_duplicate_keys(loader, node, deep=False):
    seen = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in seen:
            raise yaml.constructor.ConstructorError(None, None, f"duplicate key {key!r}", key_node.start_mark)
        seen.add(key)
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _no_duplicate_keys)

CLUSTER_SCOPED = {"Namespace", "CustomResourceDefinition", "ClusterRole", "ClusterRoleBinding"}
MAX_MEMORY_LIMIT_MI = 128
MAX_MEMORY_REQUEST_MI = 48


def mebibytes(value):
    match = re.fullmatch(r"(\d+)(Mi|Gi)", str(value))
    if not match:
        return None
    return int(match.group(1)) * (1024 if match.group(2) == "Gi" else 1)


problems = []
with open(sys.argv[1], encoding="utf-8") as f:
    docs = [d for d in yaml.load_all(f, Loader=StrictLoader) if d]

for doc in docs:
    kind, name = doc["kind"], doc["metadata"]["name"]
    if kind in ("ClusterRole", "ClusterRoleBinding"):
        problems.append(f"{kind}/{name}: no cluster-wide role (it watches the argocd namespace only)")
    if kind not in CLUSTER_SCOPED and doc["metadata"].get("namespace") != "argocd":
        problems.append(f"{kind}/{name}: namespace must be argocd")

deployments = [d for d in docs if d["kind"] == "Deployment"]
if len(deployments) != 1:
    problems.append(f"expected exactly one Deployment, found {len(deployments)}")
for dep in deployments:
    name = dep["metadata"]["name"]
    if dep["spec"].get("replicas") != 1:
        problems.append(f"Deployment/{name}: replicas must be 1")
    for c in dep["spec"]["template"]["spec"]["containers"]:
        if not re.search(r"@sha256:[0-9a-f]{64}$", c["image"]):
            problems.append(f"{name}/{c['name']}: image must be pinned by digest ({c['image']})")
        res = c.get("resources", {})
        limit = mebibytes(res.get("limits", {}).get("memory"))
        request = mebibytes(res.get("requests", {}).get("memory"))
        if limit is None or limit > MAX_MEMORY_LIMIT_MI:
            problems.append(f"{name}/{c['name']}: memory limit must be at most {MAX_MEMORY_LIMIT_MI}Mi")
        if request is None or request > MAX_MEMORY_REQUEST_MI:
            problems.append(f"{name}/{c['name']}: memory request must be at most {MAX_MEMORY_REQUEST_MI}Mi")

if problems:
    print(f"{len(problems)} problem(s) in {sys.argv[1]}:", file=sys.stderr)
    for line in problems[:20]:
        print(f"  {line}", file=sys.stderr)
    sys.exit(1)
print("argocd-image-updater.yaml: one pinned replica, small limits, namespaced, no cluster-wide role.")

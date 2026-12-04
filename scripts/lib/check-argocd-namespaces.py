"""Fails if an object in ansible/files/k8s/argocd.yaml that lives in a namespace has none.

Upstream's install.yaml expects `kubectl -n argocd apply`. Without a namespace on each object, they land in the
cluster's default namespace (this happened once: docs/changelog/bugfixes.md). Usage: check-argocd-namespaces.py FILE
"""
import sys

import yaml

CLUSTER_SCOPED = {"Namespace", "CustomResourceDefinition", "ClusterRole", "ClusterRoleBinding"}

bad = []
with open(sys.argv[1], encoding="utf-8") as f:
    for doc in yaml.safe_load_all(f):
        if not doc:
            continue
        if doc["kind"] == "ClusterRoleBinding":
            for subject in doc.get("subjects", []):
                if subject.get("kind") == "ServiceAccount" and subject.get("namespace") != "argocd":
                    bad.append(f'ClusterRoleBinding/{doc["metadata"]["name"]} subject {subject.get("name")} (namespace: {subject.get("namespace")})')
        if doc["kind"] in CLUSTER_SCOPED:
            continue
        namespace = doc["metadata"].get("namespace")
        if namespace != "argocd":
            bad.append(f'{doc["kind"]}/{doc["metadata"]["name"]} (namespace: {namespace})')
if bad:
    print(f"{len(bad)} object(s) not in namespace argocd:", file=sys.stderr)
    for line in bad[:10]:
        print(f"  {line}", file=sys.stderr)
    sys.exit(1)
print("argocd.yaml: every namespaced object is in namespace argocd.")

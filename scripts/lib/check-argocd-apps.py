"""Fails if ansible/files/k8s/argocd-apps.yaml gives ArgoCD's apps more room than the app deploy accounts have.

Why: the ArgoCD controller can write to the whole cluster, so the AppProject "apps" is the only limit on what an app's
chart may create (docs/ARGOCD.md, "Phase 2: apps"). It must allow exactly what the app deployer role
(app-platform.yaml, ClusterRole homelab-app-deployer) can create, in app namespaces only, and never a Secret.
The ApplicationSet "apps" must keep UAT automatic and PRD manual, and never delete anything.
Usage: check-argocd-apps.py FILE
"""
import os
import sys

import yaml

DEVOPS = "https://github.com/zulhardy-lab/devops-projects.git"
ENV_REPO = "https://github.com/zulhardy-lab/devops-projects-env.git"
IN_CLUSTER = "https://kubernetes.default.svc"
KINDS = {  # resource name in the deployer role -> (group, kind)
    "deployments": ("apps", "Deployment"),
    "statefulsets": ("apps", "StatefulSet"),
    "services": ("", "Service"),
    "configmaps": ("", "ConfigMap"),
    "persistentvolumeclaims": ("", "PersistentVolumeClaim"),
    "ingresses": ("networking.k8s.io", "Ingress"),
    "horizontalpodautoscalers": ("autoscaling", "HorizontalPodAutoscaler"),
    "jobs": ("batch", "Job"),
    "clusters": ("postgresql.cnpg.io", "Cluster"),
}

problems = []


def load(path):
    with open(path, encoding="utf-8") as f:
        return [d for d in yaml.safe_load_all(f) if d]


def deployer_kinds(platform_file):
    """(group, kind) pairs the deployer role may create, never Secrets."""
    out = set()
    for doc in load(platform_file):
        if doc["kind"] == "ClusterRole" and doc["metadata"]["name"] == "homelab-app-deployer":
            for rule in doc["rules"]:
                if "create" not in rule["verbs"]:
                    continue
                for res in rule["resources"]:
                    if res != "secrets":
                        out.add(KINDS[res])
    return out


def check_project(project, platform_file):
    spec = project["spec"]
    if set(spec.get("sourceRepos", [])) != {DEVOPS, ENV_REPO}:
        problems.append(f"AppProject apps: sourceRepos must be exactly {DEVOPS} and {ENV_REPO}")
    dests = spec.get("destinations", [])
    if {d.get("server") for d in dests} != {IN_CLUSTER} or {d.get("namespace") for d in dests} != {"*-uat", "*-prd"}:
        problems.append("AppProject apps: destinations must be the in-cluster server with namespaces *-uat and *-prd only")
    if spec.get("clusterResourceWhitelist"):
        problems.append("AppProject apps: no clusterResourceWhitelist (no cluster-scoped kinds)")
    allowed = {(w.get("group", ""), w["kind"]) for w in spec.get("namespaceResourceWhitelist", [])}
    if ("", "Secret") in allowed:
        problems.append("AppProject apps: Secret must not be allowed")
    want = deployer_kinds(platform_file)
    if allowed != want:
        problems.append(f"AppProject apps: namespaceResourceWhitelist differs from the deployer role: extra {sorted(allowed - want)}, missing {sorted(want - allowed)}")
    if not spec.get("orphanedResources", {}).get("warn"):
        problems.append("AppProject apps: orphanedResources.warn must be true")


path = sys.argv[1]
docs = load(path)
projects = [d for d in docs if d["kind"] == "AppProject" and d["metadata"]["name"] == "apps"]
if len(projects) != 1:
    problems.append(f"expected exactly one AppProject named apps, found {len(projects)}")
else:
    check_project(projects[0], os.path.join(os.path.dirname(path), "app-platform.yaml"))

if problems:
    print(f"{len(problems)} problem(s) in {path}:", file=sys.stderr)
    for line in problems:
        print(f"  {line}", file=sys.stderr)
    sys.exit(1)
print("argocd-apps.yaml: the apps project is limited to the deployer's kinds in app namespaces, no Secret.")

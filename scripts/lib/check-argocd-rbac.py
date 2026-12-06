"""Fails if the ArgoCD account "approver" in ansible/files/k8s/argocd.yaml can do more than the design allows.

The approver may look at every app and press Sync on the PRD apps (Sync is also what History and Rollback does), and
nothing else: no sync of UAT, no delete, no override, no create or update, no clusters or repositories, no exec. The
account has a login only (no API key), the default policy stays empty, and anonymous access stays off.
Usage: check-argocd-rbac.py FILE
"""
import fnmatch
import sys

import yaml

with open(sys.argv[1], encoding="utf-8") as f:
    docs = [d for d in yaml.safe_load_all(f) if d]


def configmap(name):
    return next(d for d in docs if d["kind"] == "ConfigMap" and d["metadata"]["name"] == name)


problems = []
cm = configmap("argocd-cm").get("data") or {}
rbac = configmap("argocd-rbac-cm").get("data") or {}

if cm.get("accounts.approver") != "login":
    problems.append("argocd-cm: accounts.approver must be exactly 'login' (no apiKey)")
if cm.get("accounts.approver.enabled", "true") != "true":
    problems.append("argocd-cm: accounts.approver.enabled must not be false")
if cm.get("users.anonymous.enabled", "false") != "false":
    problems.append("argocd-cm: anonymous access must stay off")
if rbac.get("policy.default"):
    problems.append("argocd-rbac-cm: policy.default must stay empty (the approver gets only what policy.csv grants)")

rules, groups = [], {}
for line in (rbac.get("policy.csv") or "").splitlines():
    parts = [p.strip() for p in line.split(",")]
    if parts[0] == "p":
        rules.append(parts[1:])
    elif parts[0] == "g":
        groups.setdefault(parts[1], set()).add(parts[2])


def can(subject, action, resource, obj):
    subjects = {subject} | groups.get(subject, set())
    for sub, res, act, o, eft in rules:
        if sub in subjects and res == resource and act in (action, "*") and fnmatch.fnmatchcase(obj, o) and eft == "allow":
            return True
    return False


CASES = [  # (action, resource, object, expected)
    ("get", "applications", "apps/x-prd", True),
    ("get", "applications", "apps/x-uat", True),
    ("sync", "applications", "apps/x-prd", True),
    ("sync", "applications", "apps/x-uat", False),
    ("sync", "applications", "default/x-prd", False),
    ("sync", "applications", "platform/descheduler", False),
    ("delete", "applications", "apps/x-prd", False),
    ("override", "applications", "apps/x-prd", False),
    ("create", "applications", "apps/x-prd", False),
    ("update", "applications", "apps/x-prd", False),
    ("action/apps/Deployment/restart", "applications", "apps/x-prd", False),
    ("get", "clusters", "https://kubernetes.default.svc", False),
    ("get", "repositories", "https://github.com/zulhardy-lab/devops-projects.git", False),
    ("create", "exec", "apps/x-prd", False),
    ("get", "logs", "apps/x-prd", False),
]
for action, resource, obj, want in CASES:
    if can("approver", action, resource, obj) != want:
        problems.append(f"approver {'must be able to' if want else 'must not be able to'} {action} {resource} {obj}")

if problems:
    print(f"{len(problems)} problem(s) in {sys.argv[1]}:", file=sys.stderr)
    for line in problems:
        print(f"  {line}", file=sys.stderr)
    sys.exit(1)
print("argocd.yaml: approver can view apps and sync PRD only; login only; anonymous off.")

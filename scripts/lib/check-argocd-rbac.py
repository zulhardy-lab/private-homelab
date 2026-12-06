"""Fails if the ArgoCD account "approver" in ansible/files/k8s/argocd.yaml can do more than the design allows.

The approver may look at every app (in the two app projects) and press Sync on the PRD apps (project apps-prd) (Sync is also what History and Rollback does), and
nothing else: no sync of UAT, no delete, no override, no create or update, no clusters or repositories, no exec. The
account has a login only (no API key), the default policy stays empty, and anonymous access stays off.
Usage: check-argocd-rbac.py FILE
"""
import fnmatch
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

with open(sys.argv[1], encoding="utf-8") as f:
    docs = [d for d in yaml.load_all(f, Loader=StrictLoader) if d]


def configmap(name):
    return next(d for d in docs if d["kind"] == "ConfigMap" and d["metadata"]["name"] == name)


EXPECTED_POLICY = [  # policy.csv must be exactly this: any other line is a change to what the approver may do
    "p, role:approver, applications, get, apps-*/*, allow",
    "p, role:approver, applications, sync, apps-prd/*, allow",
    "g, approver, role:approver",
]

problems = []
cm = configmap("argocd-cm").get("data") or {}
rbac = configmap("argocd-rbac-cm").get("data") or {}

if cm.get("accounts.approver") != "login":
    problems.append("argocd-cm: accounts.approver must be exactly 'login' (no apiKey)")
if cm.get("accounts.approver.enabled", "true") != "true":
    problems.append("argocd-cm: accounts.approver.enabled must not be false")
if cm.get("users.anonymous.enabled", "false") != "false":
    problems.append("argocd-cm: anonymous access must stay off")
extra_account_keys = sorted(k for k in cm if k.startswith("accounts.") and k not in ("accounts.approver", "accounts.approver.enabled"))
if extra_account_keys:
    problems.append(f"argocd-cm: no accounts other than approver (found {extra_account_keys})")
if sorted(rbac) != ["policy.csv"]:
    problems.append(f"argocd-rbac-cm: data must hold policy.csv only (found {sorted(rbac)}): no default policy, scopes or match mode")
policy_lines = [ln.strip() for ln in (rbac.get("policy.csv") or "").splitlines() if ln.strip() and not ln.strip().startswith("#")]
if policy_lines != EXPECTED_POLICY:
    problems.append(f"argocd-rbac-cm: policy.csv must be exactly {EXPECTED_POLICY}, is {policy_lines}")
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
    ("get", "applications", "apps-prd/x-prd", True),
    ("get", "applications", "apps-uat/x-uat", True),
    ("sync", "applications", "apps-prd/x-prd", True),
    ("sync", "applications", "apps-uat/x-uat", False),
    ("sync", "applications", "apps-uat/x-prd", False),
    ("sync", "applications", "apps/x-prd", False),
    ("sync", "applications", "default/x-prd", False),
    ("sync", "applications", "platform/descheduler", False),
    ("delete", "applications", "apps-prd/x-prd", False),
    ("override", "applications", "apps-prd/x-prd", False),
    ("create", "applications", "apps-prd/x-prd", False),
    ("update", "applications", "apps-prd/x-prd", False),
    ("action/apps/Deployment/restart", "applications", "apps-prd/x-prd", False),
    ("get", "clusters", "https://kubernetes.default.svc", False),
    ("get", "repositories", "https://github.com/zulhardy-lab/devops-projects.git", False),
    ("create", "exec", "apps-prd/x-prd", False),
    ("get", "logs", "apps-prd/x-prd", False),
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

"""Fails if ansible/files/k8s/argocd-apps.yaml gives ArgoCD's apps more room than the app deploy accounts have.

Why: the ArgoCD controller can write to the whole cluster, so the AppProjects "apps-uat" and "apps-prd" are the only limit
on what an app's chart may create (docs/ARGOCD.md, "Phase 2: apps"). It must allow exactly what the app deployer role
(app-platform.yaml, ClusterRole homelab-app-deployer) can create, in app namespaces only, and never a Secret.
The ApplicationSet "apps" must keep UAT automatic and PRD manual, and never delete anything.
Usage: check-argocd-apps.py FILE...   (the AppProject and ApplicationSet file, and the ImageUpdater file)
"""
import os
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

ALLOWED_PROJECT_KEYS = {"description", "sourceRepos", "destinations", "namespaceResourceWhitelist", "orphanedResources"}
ALLOWED_APPSET_KEYS = {"goTemplate", "goTemplateOptions", "syncPolicy", "generators", "template", "templatePatch"}
ORPHAN_IGNORE = {  # (group, kind, name): what onboarding creates in every app namespace, which no Application manages
    ("", "ConfigMap", "kube-root-ca.crt"),
    ("", "ServiceAccount", ""),
    ("rbac.authorization.k8s.io", "RoleBinding", ""),
}

# What the deployer role never creates but ArgoCD must be allowed to SEE: a project hides every object it does not allow
# from the app's resource tree, so without these two the Pods vanish, the app lists no running image, and Image Updater
# skips it ("seems not to be live"). A chart still cannot contain either kind: chart-check.sh in devops-projects refuses them.
CHILD_KINDS = {("apps", "ReplicaSet"), ("", "Pod")}

problems = []


def load(path):
    with open(path, encoding="utf-8") as f:
        return [d for d in yaml.load_all(f, Loader=StrictLoader) if d]


def deployer_kinds(platform_file, problems_out):
    """(group, kind) pairs the deployer role may create, never Secrets."""
    out = set()
    for doc in load(platform_file):
        if doc["kind"] == "ClusterRole" and doc["metadata"]["name"] == "homelab-app-deployer":
            for rule in doc["rules"]:
                if "create" not in rule["verbs"]:
                    continue
                for res in rule["resources"]:
                    if res == "secrets":
                        continue
                    if res not in KINDS:
                        problems_out.append(f"{platform_file}: the deployer role can create {res!r}; add it to KINDS in this check and to the AppProjects")
                    else:
                        out.add(KINDS[res])
    return out


def check_project(project, env, platform_file):
    name = f"AppProject apps-{env}"
    spec = project["spec"]
    extra = set(spec) - ALLOWED_PROJECT_KEYS
    if extra:
        problems.append(f"{name}: spec keys {sorted(extra)} are not allowed (no roles, sourceNamespaces, cluster-scoped kinds, ...)")
    if set(spec.get("sourceRepos", [])) != {DEVOPS, ENV_REPO}:
        problems.append(f"{name}: sourceRepos must be exactly {DEVOPS} and {ENV_REPO}")
    dests = spec.get("destinations", [])
    if [(d.get("server"), d.get("namespace")) for d in dests] != [(IN_CLUSTER, f"*-{env}")]:
        problems.append(f"{name}: destinations must be the in-cluster server with namespaces *-{env} only")
    allowed = {(w.get("group", ""), w["kind"]) for w in spec.get("namespaceResourceWhitelist", [])}
    if ("", "Secret") in allowed:
        problems.append(f"{name}: Secret must not be allowed")
    want = deployer_kinds(platform_file, problems) | CHILD_KINDS
    if allowed != want:
        problems.append(f"{name}: namespaceResourceWhitelist must be the deployer role's kinds plus ReplicaSet and Pod: extra {sorted(allowed - want)}, missing {sorted(want - allowed)}")
    orphaned = spec.get("orphanedResources", {})
    if not orphaned.get("warn"):
        problems.append(f"{name}: orphanedResources.warn must be true")
    for ignored in orphaned.get("ignore", []):
        if (ignored.get("group", ""), ignored.get("kind"), ignored.get("name", "")) not in ORPHAN_IGNORE:
            problems.append(f"{name}: orphanedResources.ignore may only hide what onboarding creates, not {ignored}")


def render_patch(patch, env):
    """Applies the one template construct templatePatch may use: {{- if eq .env "X" }} ... {{- end }}."""
    pattern = re.compile(r'[ ]*\{\{-? if eq \.env "(\w+)" \}\}\n(.*?)[ ]*\{\{-? end \}\}\n?', re.S)
    out = pattern.sub(lambda m: m.group(2) if m.group(1) == env else "", patch)
    if "{{" in out:
        problems.append("ApplicationSet apps: templatePatch uses a template construct this check does not understand")
    return yaml.safe_load(out) or {}


def expected_template():
    """The whole Application template. Anything else in it (a second source, another project, a finalizer, a sync
    option, an annotation) is a change to what apps may do and has to be made here on purpose."""
    pre = "argocd-image-updater.argoproj.io/"
    return {
        "metadata": {
            "name": "{{.path.basename}}-{{.env}}",
            "annotations": {
                pre + "image-list": "app=ghcr.io/zulhardy-lab/{{.path.basename}}",
                pre + "app.update-strategy": "newest-build",
                pre + "app.allow-tags": "regexp:^sha-[0-9a-f]{40}$",
                pre + "app.helm.image-spec": "image",
                pre + "write-back-method": "git:secret:argocd/git-creds",
                pre + "git-repository": ENV_REPO,
                pre + "git-branch": "main",
                pre + "write-back-target": "helmvalues:/{{.env}}/{{.path.basename}}/image.yaml",
            },
        },
        "spec": {
            "project": "apps-{{.env}}",
            "sources": [
                {
                    "repoURL": DEVOPS,
                    "targetRevision": "main",
                    "path": "apps/{{.path.basename}}/chart",
                    "helm": {
                        "valueFiles": ["values.yaml", "values-{{.env}}.yaml", "$values/{{.env}}/{{.path.basename}}/image.yaml"],
                        "parameters": [{"name": "ingress.host", "value": "{{.path.basename}}.{{.ip}}.nip.io", "forceString": True}],
                    },
                },
                {"repoURL": ENV_REPO, "targetRevision": "main", "ref": "values"},
            ],
            "destination": {"server": IN_CLUSTER, "namespace": "{{.path.basename}}-{{.env}}"},
            "syncPolicy": {
                "syncOptions": ["CreateNamespace=false"],
                "retry": {"limit": 5, "backoff": {"duration": "10s", "factor": 2, "maxDuration": "3m"}},
            },
        },
    }


def differences(want, got, path="template"):
    if isinstance(want, dict) and isinstance(got, dict):
        out = []
        for key in sorted(set(want) | set(got)):
            out += differences(want.get(key, MISSING), got.get(key, MISSING), f"{path}.{key}")
        return out
    if isinstance(want, list) and isinstance(got, list) and len(want) == len(got):
        return [d for i, (w, g) in enumerate(zip(want, got)) for d in differences(w, g, f"{path}[{i}]")]
    return [] if want == got else [f"{path} must be {want!r}, is {got!r}"]


MISSING = "(missing)"


def check_appset(appset):
    spec = appset["spec"]
    extra = set(spec) - ALLOWED_APPSET_KEYS
    if extra:
        problems.append(f"ApplicationSet apps: spec keys {sorted(extra)} are not allowed")
    if spec.get("goTemplate") is not True or spec.get("goTemplateOptions") != ["missingkey=error"]:
        problems.append("ApplicationSet apps: goTemplate with missingkey=error is required")
    if spec.get("syncPolicy") != {"preserveResourcesOnDeletion": True}:
        problems.append("ApplicationSet apps: syncPolicy must be exactly preserveResourcesOnDeletion: true")
    for line in differences(expected_template(), spec["template"]):
        problems.append(f"ApplicationSet apps: {line}")
    # generators: a matrix of the Git files generator (main) and the two environments
    gens = spec["generators"]
    inner = gens[0].get("matrix", {}).get("generators", []) if len(gens) == 1 else []
    git = next((g["git"] for g in inner if "git" in g), None)
    lst = next((g["list"] for g in inner if "list" in g), None)
    if len(inner) != 2 or not git or git.get("repoURL") != DEVOPS or git.get("revision") != "main" or [f["path"] for f in git.get("files", [])] != ["apps/*/argocd.yaml"]:
        problems.append("ApplicationSet apps: need a matrix of a Git files generator on devops-projects main, apps/*/argocd.yaml, and a list")
    envs = {e["env"]: e.get("ip") for e in (lst or {}).get("elements", [])}
    if envs != {"uat": "192.168.0.120", "prd": "192.168.0.121"}:
        problems.append("ApplicationSet apps: the list must be uat 192.168.0.120 and prd 192.168.0.121")
    # sync policy per environment, after templatePatch
    for env in ("uat", "prd"):
        merged = render_patch(spec.get("templatePatch", ""), env)
        want = {"spec": {"syncPolicy": {"automated": {"prune": False, "selfHeal": True}}}} if env == "uat" else {}
        if merged != want:
            problems.append(f"ApplicationSet apps: templatePatch for {env} must render {want or 'nothing (PRD is synced by a person)'}, renders {merged}")


def check_image_updaters(updaters):
    patterns = sorted(
        ref.get("namePattern") for u in updaters for ref in u["spec"].get("applicationRefs", []) if ref.get("useAnnotations") is True
    )
    if patterns != ["*-prd", "*-uat"] or len(updaters) != 2:
        problems.append("ImageUpdater: exactly two resources, for *-uat and *-prd, each with useAnnotations: true")
    for u in updaters:
        if "writeBackConfig" in u["spec"] or any("images" in ref for ref in u["spec"].get("applicationRefs", [])):
            problems.append(f"ImageUpdater {u['metadata']['name']}: settings come from the Application annotations, not from here")


docs = []
for path in sys.argv[1:]:
    docs += [(path, d) for d in load(path)]
projects = {d["metadata"]["name"]: (p, d) for p, d in docs if d["kind"] == "AppProject" and d["metadata"]["name"].startswith("apps")}
appsets = [d for p, d in docs if d["kind"] == "ApplicationSet" and d["metadata"]["name"] == "apps"]
updaters = [d for p, d in docs if d["kind"] == "ImageUpdater"]
if sorted(projects) != ["apps-prd", "apps-uat"]:
    problems.append(f"expected exactly the AppProjects apps-uat and apps-prd, found {sorted(projects)}")
for env in ("uat", "prd"):
    if f"apps-{env}" in projects:
        ppath, project = projects[f"apps-{env}"]
        check_project(project, env, os.path.join(os.path.dirname(ppath), "app-platform.yaml"))
if len(appsets) != 1:
    problems.append(f"expected exactly one ApplicationSet named apps, found {len(appsets)}")
else:
    check_appset(appsets[0])
check_image_updaters(updaters)

if problems:
    print(f"{len(problems)} problem(s):", file=sys.stderr)
    for line in problems:
        print(f"  {line}", file=sys.stderr)
    sys.exit(1)
print("ArgoCD apps: projects limited to the deployer's kinds in app namespaces (no Secret); UAT automatic, PRD manual; tags written to the env repo.")

"""Fails if ansible/files/k8s/argocd-apps.yaml gives ArgoCD's apps more room than the app deploy accounts have.

Why: the ArgoCD controller can write to the whole cluster, so the AppProject "apps" is the only limit on what an app's
chart may create (docs/ARGOCD.md, "Phase 2: apps"). It must allow exactly what the app deployer role
(app-platform.yaml, ClusterRole homelab-app-deployer) can create, in app namespaces only, and never a Secret.
The ApplicationSet "apps" must keep UAT automatic and PRD manual, and never delete anything.
Usage: check-argocd-apps.py FILE...   (the AppProject and ApplicationSet file, and the ImageUpdater file)
"""
import os
import re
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


def render_patch(patch, env):
    """Applies the one template construct templatePatch may use: {{- if eq .env "X" }} ... {{- end }}."""
    pattern = re.compile(r'[ ]*\{\{-? if eq \.env "(\w+)" \}\}\n(.*?)[ ]*\{\{-? end \}\}\n?', re.S)
    out = pattern.sub(lambda m: m.group(2) if m.group(1) == env else "", patch)
    if "{{" in out:
        problems.append("ApplicationSet apps: templatePatch uses a template construct this check does not understand")
    return yaml.safe_load(out) or {}


def check_appset(appset):
    spec = appset["spec"]
    if spec.get("goTemplate") is not True or "missingkey=error" not in spec.get("goTemplateOptions", []):
        problems.append("ApplicationSet apps: goTemplate with missingkey=error is required")
    if not spec.get("syncPolicy", {}).get("preserveResourcesOnDeletion"):
        problems.append("ApplicationSet apps: preserveResourcesOnDeletion must be true")
    tmpl = spec["template"]
    if tmpl["metadata"].get("finalizers"):
        problems.append("ApplicationSet apps: no finalizers on the Applications (deleting one must keep the workloads)")
    if tmpl["spec"].get("project") != "apps":
        problems.append("ApplicationSet apps: project must be apps")
    base_policy = tmpl["spec"].get("syncPolicy", {})
    if "automated" in base_policy:
        problems.append("ApplicationSet apps: the base template must not be automated (only UAT, through templatePatch)")
    options = base_policy.get("syncOptions", [])
    if "CreateNamespace=false" not in options or any(o.lower().startswith(("prune=true", "createnamespace=true")) for o in options):
        problems.append("ApplicationSet apps: syncOptions need CreateNamespace=false and no Prune=true")
    if not base_policy.get("retry"):
        problems.append("ApplicationSet apps: retry is required (a first sync can run before onboarding made the namespace)")
    # generators: a matrix of the Git files generator (main) and the two environments
    gens = spec["generators"]
    inner = gens[0].get("matrix", {}).get("generators", []) if len(gens) == 1 else []
    git = next((g["git"] for g in inner if "git" in g), None)
    lst = next((g["list"] for g in inner if "list" in g), None)
    if not git or git.get("repoURL") != DEVOPS or git.get("revision") != "main" or [f["path"] for f in git.get("files", [])] != ["apps/*/argocd.yaml"]:
        problems.append("ApplicationSet apps: need a Git files generator on devops-projects main, apps/*/argocd.yaml")
    envs = {e["env"]: e.get("ip") for e in (lst or {}).get("elements", [])}
    if envs != {"uat": "192.168.0.120", "prd": "192.168.0.121"}:
        problems.append("ApplicationSet apps: the list must be uat 192.168.0.120 and prd 192.168.0.121")
    # the two sources: chart from devops-projects, values from the separate env repo
    sources = tmpl["spec"].get("sources", [])
    if [s_["repoURL"] for s_ in sources] != [DEVOPS, ENV_REPO]:
        problems.append("ApplicationSet apps: sources must be the devops-projects chart, then the env repo (two different repositories)")
    elif sources[1].get("ref") != "values" or sources[1].get("targetRevision") != "main":
        problems.append("ApplicationSet apps: the env repo source must be ref: values on main")
    # Image Updater annotations: the env repo, main, the GitHub App Secret, one file per app and environment
    ann = tmpl["metadata"].get("annotations", {})
    pre = "argocd-image-updater.argoproj.io/"
    wants = {
        "write-back-method": "git:secret:argocd/git-creds",
        "git-repository": ENV_REPO,
        "git-branch": "main",
        "write-back-target": 'helmvalues:/{{.env}}/{{.path.basename}}/image.yaml',
        "app.helm.image-spec": "image",
        "app.update-strategy": "newest-build",
        "app.allow-tags": "regexp:^sha-[0-9a-f]{40}$",
        "image-list": "app=ghcr.io/zulhardy-lab/{{.path.basename}}",
    }
    for key, want in wants.items():
        if ann.get(pre + key) != want:
            problems.append(f"ApplicationSet apps: annotation {pre}{key} must be {want!r}")
    # sync policy per environment, after templatePatch
    for env in ("uat", "prd"):
        merged = render_patch(spec.get("templatePatch", ""), env)
        if "syncPolicy" in (merged.get("spec") or {}) and not merged["spec"]["syncPolicy"]:
            problems.append(f"ApplicationSet apps: templatePatch renders an empty syncPolicy for {env} (a null deletes the base policy)")
        auto = ((merged.get("spec") or {}).get("syncPolicy") or {}).get("automated")
        if env == "uat" and (not auto or auto.get("selfHeal") is not True or auto.get("prune") is not False):
            problems.append("ApplicationSet apps: UAT must be automated with selfHeal true and prune false")
        if env == "prd" and auto is not None:
            problems.append("ApplicationSet apps: PRD must have no automated sync (a person presses Sync)")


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
projects = [(p, d) for p, d in docs if d["kind"] == "AppProject" and d["metadata"]["name"] == "apps"]
appsets = [d for p, d in docs if d["kind"] == "ApplicationSet" and d["metadata"]["name"] == "apps"]
updaters = [d for p, d in docs if d["kind"] == "ImageUpdater"]
if len(projects) != 1:
    problems.append(f"expected exactly one AppProject named apps, found {len(projects)}")
else:
    ppath, project = projects[0]
    check_project(project, os.path.join(os.path.dirname(ppath), "app-platform.yaml"))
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
print("ArgoCD apps: project limited to the deployer's kinds in app namespaces (no Secret); UAT automatic, PRD manual; tags written to the env repo.")

# ArgoCD Phase 1 (observe platform manifests) Implementation Plan

> **Amendment:** the repo is now the private `zulhardy-lab/private-homelab`; sources use `git@github.com:zulhardy-lab/private-homelab.git` with a read-only deploy key (see the design's amendment and `docs/ARGOCD.md`, "Repository access"). Constraints below that name `homelab-V2` or an HTTPS URL are superseded.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run ArgoCD in the k3s cluster and have it observe `kube-state-metrics` and `descheduler` with manual sync, without changing how anything is deployed today.

**Architecture:** Ansible applies a vendored, pinned ArgoCD manifest (`argocd.yml` playbook, run by the existing approval-gated pipeline), then one AppProject and one ApplicationSet that generate two manual-sync Applications pointing at the existing files in `ansible/files/k8s/`. Ansible keeps applying those two files, so ArgoCD only observes.

**Tech Stack:** k3s v1.37.2, ArgoCD (upstream `install.yaml`, version chosen in Task 1), Ansible, Traefik Ingress, Trivy gate, yamllint/ansible-lint.

**Spec:** `docs/superpowers/specs/2026-12-04-argocd-design.md`

## Global Constraints

- Namespace `argocd`; ArgoCD pods run on `k8s01`/`k8s02` only (master01 is tainted).
- Images pinned by digest; ArgoCD version pinned and recorded in `docs/ARGOCD.md` with the date it was checked.
- No secrets in the repo. The initial admin password stays in the cluster's `argocd-initial-admin-secret`.
- Applications: source `https://github.com/zulhardy-lab/homelab-V2.git`, revision `main`, path `ansible/files/k8s`, destination namespace `kube-system`, **no `syncPolicy.automated`, no `resources-finalizer.argocd.argoproj.io` finalizer**.
- `argocd-server` and `argocd-repo-server`: 2 replicas each with `topologySpreadConstraints` across workers; application-controller and Redis: 1 each. Dex and the notifications controller are removed.
- OpenBao, `app-platform.yaml`, `app-deployer-rbac.yaml.tmpl`, `openbao-broker.yaml` stay out of ArgoCD. Ansible's apply tasks for descheduler and kube-state-metrics stay unchanged in this phase.
- Every accepted Trivy finding gets an entry in `.trivyignore.yaml` scoped to one ID and to `ansible/files/k8s/argocd.yaml`, with a statement.
- Repo rules: branch `feat/argocd` from `main`, no AI co-author or "Generated with" lines, PR body with Summary / Validation / Impact; changelog entry under "Added".

## Review Focus

- Large CRDs (ApplicationSet) exceed the client-side apply annotation limit: the playbook must apply with `--server-side`, and a second run must report no change.
- ArgoCD's default tracking label `app.kubernetes.io/instance` can collide with labels already in the two manifests: use annotation tracking.
- Deleting an Application or the ApplicationSet must not delete the managed workloads (no finalizer anywhere).
- Playbook re-run is idempotent and `--check` does not fail.
- Fresh Applications may show a harmless `OutOfSync` from API-defaulted fields on objects created with `kubectl apply`: handle with `ignoreDifferences` and document it, rather than hiding real drift.

---

### Task 1: Vendored, pinned ArgoCD manifest

**Files:**
- Create: `ansible/files/k8s/argocd.yaml`
- Modify: `.trivyignore.yaml`

**Interfaces:**
- Produces: namespace `argocd`; Services `argocd-server` (port 80) and `argocd-repo-server`; Deployments `argocd-server`, `argocd-repo-server`, `argocd-applicationset-controller`; StatefulSet `argocd-application-controller`; Deployment `argocd-redis`; ConfigMaps `argocd-cm`, `argocd-cmd-params-cm`; Ingress `argocd-server` (host `argocd.192.168.0.111.nip.io`, Traefik, to service port 80).

- [ ] **Step 1: Pick the version.** Read the latest stable ArgoCD release on GitHub, download its `manifests/install.yaml` into the scratchpad, and record version, download date and the file's SHA-256 (these go in `docs/ARGOCD.md` in Task 4).
- [ ] **Step 2: Build `argocd.yaml` from it** with these changes only: add `kind: Namespace argocd` first; delete Dex and notifications-controller resources (Deployments, Services, ServiceAccount, Role/RoleBinding, NetworkPolicies, ConfigMaps/Secret named for them); replace every image tag with `tag@sha256:<digest>` (look digests up with `crane digest` or `docker buildx imagetools inspect`); set `replicas: 2` on `argocd-server` and `argocd-repo-server` and add `topologySpreadConstraints` (`maxSkew: 1`, `topologyKey: kubernetes.io/hostname`, `whenUnsatisfiable: DoNotSchedule`, selector on the Deployment's own `app.kubernetes.io/name`); set `server.insecure: "true"` in `argocd-cmd-params-cm`; set `application.resourceTrackingMethod: annotation` in `argocd-cm`; add resource requests/limits where upstream has none (small: requests 50m/128Mi). Add the Ingress at the end under a comment "homelab addition, not upstream". Put a header comment with source URL, version, checksum, date and this list of changes (follow the header style of `descheduler.yaml`).
- [ ] **Step 3: Validate.** Run `yamllint -d relaxed ansible/files/k8s/argocd.yaml`. Expected: no errors. Then `grep -c "image:.*@sha256" ansible/files/k8s/argocd.yaml` equals the number of `image:` lines (`grep -c "image:"`).
- [ ] **Step 4: Run the Trivy gate** (`bash scripts/security-scan.sh repo`, or let PR CI run it). For each HIGH/CRITICAL misconfiguration it reports on `argocd.yaml`, add an entry to `.trivyignore.yaml` (`id`, `paths: ["ansible/files/k8s/argocd.yaml"]`, `statement` saying why it is accepted). Expected: gate passes and no entry is repo-wide.
- [ ] **Step 5: Commit** `feat: vendor pinned ArgoCD install manifest` (files above).

### Task 2: AppProject and ApplicationSet

**Files:**
- Create: `ansible/files/k8s/argocd-platform.yaml`

**Interfaces:**
- Consumes: CRDs `AppProject`, `ApplicationSet` from Task 1.
- Produces: AppProject `platform`; ApplicationSet `platform-manifests` generating Applications `kube-state-metrics` and `descheduler`.

- [ ] **Step 1: Write the AppProject `platform`** (namespace `argocd`): `sourceRepos` only `https://github.com/zulhardy-lab/homelab-V2.git`; `destinations` only `{server: https://kubernetes.default.svc, namespace: kube-system}`; `clusterResourceWhitelist` only `rbac.authorization.k8s.io/ClusterRole` and `.../ClusterRoleBinding`; no namespace-resource blacklist.
- [ ] **Step 2: Write the ApplicationSet `platform-manifests`:** `goTemplate: true`, list generator with elements `name: kube-state-metrics` and `name: descheduler`; template metadata `name: '{{.name}}'` with **no finalizers**; spec `project: platform`, source (repo, `targetRevision: main`, `path: ansible/files/k8s`, `directory.include: '{{.name}}.yaml'`), destination in-cluster `kube-system`; **no `syncPolicy`** at all.
- [ ] **Step 3: Validate.** `yamllint -d relaxed ansible/files/k8s/argocd-platform.yaml`; `grep -n "finalizers\|automated" ansible/files/k8s/argocd-platform.yaml` must print nothing.
- [ ] **Step 4: Commit** `feat: ArgoCD project and applicationset for platform manifests`.

### Task 3: Playbook and pipeline wiring

**Files:**
- Create: `ansible/playbooks/argocd.yml`
- Modify: `scripts/ci-homelab.sh` (the `PLAYBOOKS=(...)` line and the header list), `.github/workflows/homelab.yml` (header comment playbook list)

**Interfaces:**
- Consumes: `argocd.yaml` (Task 1), `argocd-platform.yaml` (Task 2).
- Produces: running ArgoCD with both Applications present; play name "Install ArgoCD".

- [ ] **Step 1: Write `argocd.yml`** on `hosts: k3s_server`, `become: true`, modelled on the descheduler play in `k3s.yml` (copy to `/etc/homelab/`, then `k3s kubectl apply`). Differences: apply `argocd.yaml` with `--server-side --force-conflicts`; `changed_when` on `(serverside-applied|created)` output lines, skipped in check mode like the descheduler task; wait for CRDs (`k3s kubectl wait --for=condition=Established crd/applications.argoproj.io crd/applicationsets.argoproj.io crd/appprojects.argoproj.io --timeout=120s`); wait for rollouts of `argocd-server`, `argocd-repo-server`, `argocd-applicationset-controller`, `argocd-redis` and `statefulset/argocd-application-controller` (`--timeout=300s`); then copy and apply `argocd-platform.yaml` the same way. Header comment states purpose and that Ansible stays the writer of the two platform files in this phase.
- [ ] **Step 2: Wire it in.** Add `argocd.yml` after `monitoring.yml` in `PLAYBOOKS` and in the header text of `ci-homelab.sh`; add it to the playbook list in the comment of `homelab.yml`. No change to the workflow's `paths` (`ansible/**` already matches).
- [ ] **Step 3: Verify.** From `ansible/`: `ansible-playbook --syntax-check playbooks/argocd.yml` (no error), `ansible-lint playbooks/argocd.yml` (no findings), then `bash scripts/lint.sh` from the repo root. Expected: "All checks passed."
- [ ] **Step 4: Commit** `feat: install ArgoCD through the homelab pipeline`.

### Task 4: Documentation and history

**Files:**
- Create: `docs/ARGOCD.md`
- Modify: `docs/changelog/changelog.md`, `README.md`, `AGENTS.md`, `docs/K3S.md`

- [ ] **Step 1: Write `docs/ARGOCD.md`** in the repo's plain style (see `docs/MONITORING.md`): what ArgoCD is and why it is here; version, source, SHA-256 and date from Task 1; what it manages (the two files) and what it does not (list from Global Constraints) and why; the manual-sync model; how to open the UI (`http://argocd.192.168.0.111.nip.io`), read the initial password with `kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d`, change it, then delete that secret; the **drift test** steps (below, filled in with the real result in Task 5); rollback (delete namespace `argocd` and the three CRDs; managed objects stay because there are no finalizers); the open decision that auto-sync bypasses the `platform` approval; resource cost.
- [ ] **Step 2: Changelog.** Add under "Added" in `docs/changelog/changelog.md`: purpose, behavior, constraints (follow the Descheduler entry's format).
- [ ] **Step 3: Pointers.** One line each in `README.md` (components list/table), `AGENTS.md` (Layout: ArgoCD observes `kube-state-metrics` and `descheduler`; Ansible still applies them) and `docs/K3S.md` (cluster at a glance).
- [ ] **Step 4: Verify.** `bash scripts/lint.sh` passes; `grep -rn "argocd" README.md AGENTS.md docs/K3S.md` shows the three pointers.
- [ ] **Step 5: Commit** `docs: ArgoCD phase 1`.

### Task 5: Open the PR, apply, observe, drift test

**Files:**
- Modify: `docs/ARGOCD.md` (result), `docs/changelog/changelog.md` (verified date)

- [ ] **Step 1: Push `feat/argocd` and open the PR** with Summary / Validation / Impact (no attribution lines). Expected: PR checks (`lint`, security scan) green. Ask the user to review and merge; the `homelab` workflow then waits for their `platform` approval.
- [ ] **Step 2: After the pipeline finishes, check the cluster** (on master01): `kubectl -n argocd get pods -o wide` shows all Ready, server and repo-server pods on different workers; `kubectl -n argocd get applications` lists `kube-state-metrics` and `descheduler`; `curl -s -o /dev/null -w '%{http_code}' http://argocd.192.168.0.111.nip.io/` returns 200.
- [ ] **Step 3: Observe the first state in the UI.** Expected `Synced` / `Healthy`. If `OutOfSync` only from API-defaulted fields, add a narrowly scoped `ignoreDifferences` to the ApplicationSet template (new commit and PR) and describe the reason in `docs/ARGOCD.md`.
- [ ] **Step 4: Drift test (with the user watching the UI).** Run `kubectl -n kube-system scale deployment kube-state-metrics --replicas=1`. Expected: Application `kube-state-metrics` becomes `OutOfSync`, diff shows `replicas: 1` against `2`. Press Sync in the UI. Expected: replicas return to 2, state `Synced`/`Healthy`, nothing else restarted. Confirm `argocd.argoproj.io/tracking-id` appears on the object.
- [ ] **Step 5: Record the result** (date, what was changed, what the UI showed) in `docs/ARGOCD.md` and add "verified on the homelab on <date>" to the changelog entry; commit `docs: record ArgoCD drift test` and push.

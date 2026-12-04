# ArgoCD, phase 1: observe platform manifests (design)

Date: 2026-12-04. Status: approved. Repo: `homelab-V2`, moved to `private-homelab`.

> **Amendment (same day, owner's decision):** the work moved to the repository `zulhardy-lab/private-homelab`, which
> is **public** (the owner tried private first, but a private repo on the Free plan cannot enforce branch rules or
> environment approvals). The Applications' source is `https://github.com/zulhardy-lab/private-homelab.git`, read with
> no credential, as in the original design. The pipeline scripts now name this repo (name and ID); OpenBao still has to
> be re-bootstrapped for it. Where the text below says `homelab-V2`, read `private-homelab`.

## Intent and why

The owner wants hands-on GitOps experience with ArgoCD, which is common in production Kubernetes. Success is
understanding how ArgoCD behaves (sync status, health status, drift detection, and later self-heal) before any
automation is switched on. Replacing the current deployment workflows is **not** the aim.

## Goals

- ArgoCD runs in the k3s cluster in its own namespace (`argocd`), reachable in a browser from the LAN.
- `kube-state-metrics` and `descheduler` (both in `kube-system`) appear as ArgoCD Applications, created by one
  ApplicationSet (to learn the Application and ApplicationSet patterns).
- Both Applications use **manual sync**. The UI shows their sync and health state.
- At least one deliberate drift test is run and recorded: change a live object by hand, see `OutOfSync` and the diff in
  the UI, then restore it with a manual sync.
- The existing security model keeps working unchanged.

## Non-goals (this phase)

- Auto-sync, self-heal and prune. They are a separate, later PR once the owner is comfortable.
- App-of-apps and ArgoCD managing its own install.
- Migrating application deployments (`devops-projects`) to GitOps.
- SSO, notifications, multi-cluster, private-repo credentials (the repo is public).

## Anti-goals (failure even if it technically works)

- ArgoCD and Ansible both **actively** rewriting the same object, so they overwrite each other.
- Bringing OpenBao, `app-platform.yaml`, `app-deployer-rbac.yaml.tmpl` or `openbao-broker.yaml` under ArgoCD. A bad
  sync could lock out the pipeline that would repair it.
- Deleting a managed workload because an Application was deleted (no cascade finalizer on the Applications).
- A secret in the repo.

## Constraints

- Platform pieces are applied by Ansible and the `homelab` workflow (approval gate `platform`, 10-minute OpenBao
  credentials). That stays the way ArgoCD itself gets installed.
- Repo conventions: pinned versions, images pinned by digest, no secrets, a changelog entry, docs updated,
  Trivy gate (`scripts/security-scan.sh`) must pass, branch `feat/...`, no AI attribution lines in commits and PRs
  beyond what the repo rules allow (see `AGENTS.md` and memory).
- Control plane (`master01`) is tainted: ArgoCD pods run on `k8s01` / `k8s02`.
- Each app needs at least 2 pods; ArgoCD is platform, but its stateless parts follow the same rule (below).
- Merging to `main` is gated by approval today. ArgoCD would apply a merged change without that gate once auto-sync is
  on. Irrelevant in this phase (manual sync) and a decision for the later phase.

## Approaches considered

- **A. Observe first (chosen by the owner).** Install, manual-sync Applications, drift test, then enable automation in
  a later PR. Slower, but the owner sees drift before anything heals itself.
- **B. Auto-sync and self-heal from the start.** Faster, less to learn about drift, and a bad first sync lands on a
  live cluster. Not chosen.
- **C. App-of-apps, ArgoCD self-managed.** Closest to production practice, but needs a bootstrap step and is harder
  to recover. Deferred to a later phase.

## Design (what the owner decided, plus my calls marked *[call]*)

**Install.**
- A new playbook `ansible/playbooks/argocd.yml` applies a vendored, pinned ArgoCD install manifest
  `ansible/files/k8s/argocd.yaml` to namespace `argocd`, the same way `k3s.yml` applies the descheduler. Added to
  `PLAYBOOKS` in `scripts/ci-homelab.sh`, to the workflow's header comment and to the path list if needed.
- *[call]* Official upstream manifest, not Helm, to match how the repo pins everything. Image tags are replaced by
  digests. Dex (SSO) and the notifications controller are left out to save memory.
- *[call]* Replicas: `argocd-server` 2 and `argocd-repo-server` 2, each with a `topologySpreadConstraints` across
  the two workers; `argocd-application-controller` 1 and Redis 1 (the HA variant is much heavier). Single instances
  mean a node failure pauses sync and the UI for about 40 s plus rescheduling; managed workloads keep running.
- *[call]* The UI is served through Traefik by an Ingress with a nip.io host (same convention as apps), plain HTTP on
  the LAN (`argocd-server` in insecure mode behind Traefik). The initial `admin` password is the generated
  `argocd-initial-admin-secret`; it is read from the cluster, never stored in the repo, and the doc says how to
  read it, change it and delete the secret.

**Managed resources.**
- One `AppProject` named `platform`: source repo `https://github.com/zulhardy-lab/homelab-V2.git` only, destination
  `kube-system` on the in-cluster server only, cluster-scoped kinds limited to those the two files contain
  (ClusterRole, ClusterRoleBinding).
- One `ApplicationSet` with a list generator (`kube-state-metrics`, `descheduler`). Each generated Application
  tracks `main`, path `ansible/files/k8s`, `directory.include` set to that one file, **no `automated` sync policy**,
  **no resources finalizer**. The files stay where they are (no move).
- *[call]* The ApplicationSet and AppProject are in `ansible/files/k8s/argocd-platform.yaml`, applied by the same
  playbook after ArgoCD is up.
- *[call]* In this phase the existing Ansible apply tasks for the two files stay, so Ansible remains the only writer
  and ArgoCD only observes (it applies only when the owner presses Sync, with identical content). The tasks are
  removed in the later PR that turns on auto-sync, so there is never an active second writer.

**Drift test (recorded in `docs/ARGOCD.md`).** Scale `kube-state-metrics` to 1 replica (or change the descheduler
schedule) with `kubectl`, show `OutOfSync` and the diff in the UI, press Sync, confirm restored. Self-heal itself is
shown later, when enabled.

**Docs and history.** New `docs/ARGOCD.md` (what it is, access, the manual-sync model, drift test steps, rollback);
entries in `docs/changelog/changelog.md` (Added); `README.md`, `AGENTS.md` layout, `docs/K3S.md` pointers.
Any bug found goes in `bugfixes.md`.

**Trivy.** The vendored manifest will raise misconfiguration findings. Each accepted one gets an entry in
`.trivyignore.yaml` scoped to one ID and to `ansible/files/k8s/argocd.yaml`, with a statement saying why, in the same
PR. Nothing is ignored repo-wide. The controller's cluster-wide permissions are upstream's design and noted in the
doc; the AppProject limits what Applications may deploy.

**Rollback.** Delete the `argocd` namespace and ArgoCD's CRDs. Because Applications have no finalizer, the managed
`kube-system` objects stay in place, and Ansible still owns them.

## Left to the builder

Exact ArgoCD version and digests (checked against the release at build time), the list of Trivy IDs to accept,
resource requests and limits, the nip.io host, whether `ci-homelab.sh` needs a kubeconfig step or the playbook alone
is enough, and the exact edit to keep Ansible's `kubectl apply` for the two files working next to ArgoCD.

## Verification

- `scripts/lint.sh` and the Trivy gate pass.
- After the pipeline applies it: all ArgoCD pods Ready on the workers, UI reachable, both Applications visible, first
  state is `Synced`/`Healthy` (any harmless diff from API defaults handled with `ignoreDifferences`, noted in the doc).
- Drift test performed and its result written in `docs/ARGOCD.md`.

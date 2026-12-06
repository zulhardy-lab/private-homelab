# ArgoCD for apps (phase 2): Image Updater, `apps` project and ApplicationSet — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let ArgoCD deploy apps from `devops-projects` that opt in with `apps/<app>/argocd.yaml`: UAT auto-syncs, PRD waits for a person, and ArgoCD Image Updater writes new image tags to a separate config repo, `zulhardy-lab/devops-projects-env`. No app opts in yet (step 3 does that).

**Architecture:** Two PRs here. **PR 2a** (merged) installs Image Updater (pinned, small). A **spike** then answers whether Git write-back works with our Application layout. **PR 2b** adds the AppProject `apps`, the ApplicationSet `apps`, the ImageUpdater resources, the restricted `approver` account and the docs, shaped by the spike's result.

> **Design change after spike round 1 (2026-12-06):** ArgoCD refuses an Application whose chart comes from one revision of a repository and whose `$values` come from another revision of the same repository (`cannot reference a different revision of the same repository`). So the image tags live in a **separate config repo**, `zulhardy-lab/devops-projects-env` (public, only `<env>/<app>/image.yaml` files on `main`), and the chart stays in `devops-projects`. The `env/*` branches in `devops-projects` are not used. The GitHub App is installed on the config repo **only**, so it cannot write to `devops-projects` at all.

**Tech Stack:** ArgoCD v3.6.4 (already installed), ArgoCD Image Updater v1.5.x (CRD style), Ansible (`argocd.yml`), k3s, GHCR, yamllint, Trivy gate, Python 3 for the structure checks.

**Spec:** `zulhardy-lab/devops-projects` → `docs/superpowers/specs/2026-12-06-argocd-coexisting-deploy-design.md` (approved 2026-12-06). Section 4 and 5 are this plan; copy the file into `docs/superpowers/specs/` here when starting, so the plan travels with its spec.

## Global Constraints

- **Platform approval needed** (this repo's rule) for every change here; it also touches authentication/authorization (`approver`) and secret management (GitHub App private key). The agent never merges or approves, never creates or prints a credential. Every credential below is created by the owner by hand.
- Branch `feat/argocd-apps-appset` from `main`; commits and PR bodies carry **no** AI co-author or "Generated with" lines; PR body has Summary / Validation / Impact; changelog entry under "Added" (and `docs/changelog/bugfixes.md` for any defect found).
- ArgoCD v3.6.4 stays as installed; ArgoCD never manages OpenBao, `app-platform.yaml`, `app-deployer-rbac.yaml.tmpl`, `openbao-broker.yaml`.
- Image Updater: namespace `argocd`, one replica, image pinned by digest, requests ≤ 20m CPU / 48Mi, memory limit ≤ 128Mi. Memory budget: requests across the workers stay under 75% with one worker lost (today about 66%; actual use about 86% — do not add more than this one pod).
- Two AppProjects, `apps-uat` and `apps-prd` (changed after review: the approver's right to sync PRD is then a rule about a project, not about how an Application is named): sources `https://github.com/zulhardy-lab/devops-projects.git` and `https://github.com/zulhardy-lab/devops-projects-env.git` only; destinations `https://kubernetes.default.svc` with namespace `*-uat` (`apps-uat`) or `*-prd` (`apps-prd`) only; **no** cluster-scoped kinds; namespaced kinds exactly what `homelab-app-deployer` may create (`app-platform.yaml`: Deployment, StatefulSet, Service, ConfigMap, PersistentVolumeClaim, Ingress, HorizontalPodAutoscaler, Job, `postgresql.cnpg.io` Cluster); **`Secret` refused**.
- ApplicationSet `apps`: Git files generator on `main`, `apps/*/argocd.yaml`, crossed with `[uat, prd]`; Application name `<app>-<env>`, namespace `<app>-<env>`; `preserveResourcesOnDeletion: true`; **no** `resources-finalizer`; `CreateNamespace=false`; `prune: false` everywhere. UAT: `automated` (selfHeal on, prune off) + `retry`. **PRD: no `automated` block.**
- Application sources: chart `apps/<app>/chart` from `devops-projects` `main` with `valueFiles: [values.yaml, values-<env>.yaml, $values/<env>/<app>/image.yaml]` and `ingress.host` set to `<app>.<ip>.nip.io` (uat `192.168.0.120`, prd `192.168.0.121`, as `scripts/lib/envs.sh` in devops-projects); second source `ref: values` from `devops-projects-env` `main`. The two sources are different repositories (ArgoCD refuses the same repository at two revisions).
- Image Updater watches tags matching `^sha-[0-9a-f]{40}$`, strategy `newest-build`, images `ghcr.io/zulhardy-lab/<app>`; it commits to `main` of `devops-projects-env`, only the file `<env>/<app>/image.yaml` of the environment it manages.
- `approver`: may `get` on `apps-*/*` and `sync` (this covers rollback) on `apps-prd/*` only; `policy.csv` is checked to be exactly these three lines; no `override`, `delete`, `create`, `update`, no `exec`. Anonymous access stays off. Password set by the owner.
- Docs: `docs/ARGOCD.md` gets "Phase 2: apps" and its open decisions are updated; `AGENTS.md`'s ArgoCD bullet (it says ArgoCD only observes) is updated.

## Owner prerequisites (by hand; the agent prints the commands, never the values)

1. The config repo `zulhardy-lab/devops-projects-env` (public, empty `main` with a README is enough), then `uat/dreadnought/image.yaml` and `prd/dreadnought/image.yaml` on `main`, each one line `image: ghcr.io/zulhardy-lab/dreadnought:sha-<the tag running today>` (a non-secret), and for the spike `spike/dreadnought/image.yaml`. Delete the unused `env/uat`, `env/prd`, `env/spike` branches in `devops-projects` and the ruleset made for them (`env-branches-app-only`).
2. A ruleset on `devops-projects-env` `main`: pull request required for everyone **except** the GitHub App and repository admins (the App writes tags directly; humans change tags by pull request).
3. A **GitHub App** (the organisation turns deploy keys off): `argocd-image-updater-homelab`, owned by `zulhardy-lab`, webhook off, permissions `Contents: read and write` (Metadata read is automatic) and nothing else. **Installed only on `devops-projects-env`** (remove it from `devops-projects`). The cluster Secret `argocd/git-creds` holds `githubAppID`, `githubAppInstallationID` and `githubAppPrivateKey` (done 2026-12-06; the IDs are not secret, the key never goes in Git or chat).
4. The GHCR package `dreadnought` is public (checked 2026-12-06).
5. Later (Task 5): the `approver` password, set with `argocd account update-password`.

## Review Focus

- The spike's answer decides Task 4's shape: if Git write-back to the config repo's `main` does not work with the GitHub App, **stop and ask the owner** (fallback in the spec: in-cluster only, no Git record).
- A new ArgoCD app needs its `<env>/<app>/image.yaml` in the config repo before its first sync (a missing values file is an error). The spike tells whether Image Updater can create the file itself.
- Per-app Image Updater configuration: v1 `ImageUpdater` names the image and the write-back file per app. If it cannot be templated from the Application, each ArgoCD app needs an entry here — contradicting "adding an app is just a folder". The spike must settle this; record the answer in the design and the README of step 3.
- A merge to `main` that adds `argocd.yaml` for an app whose namespaces do not exist yet: the first sync fails until onboarding ran (`retry`); the Application must recover on its own.
- Deleting the ApplicationSet or an `argocd.yaml` leaves workloads running.
- The `apps` project must refuse a `Secret`, a `Namespace`, a `ClusterRole`, and any destination outside `*-uat`/`*-prd` (e.g. `kube-system`, `argocd`).
- `approver` must not be able to sync `*-uat`, delete anything, or read `argocd/git-creds`.

---

### Task 1 (PR 2a): Image Updater, pinned and small

**Files:**
- Create: `ansible/files/k8s/argocd-image-updater.yaml`
- Modify: `ansible/playbooks/argocd.yml` (copy list, apply, rollout wait), `.trivyignore.yaml`, `docs/ARGOCD.md` (what is installed), changelog

**Interfaces:**
- Produces: Deployment `argocd/argocd-image-updater-controller`; CRD `imageupdaters.argocd-image-updater.argoproj.io`; ServiceAccount `argocd-image-updater-controller` with a Role/RoleBinding limited to the `argocd` namespace (no ClusterRole).

- [ ] **Step 1: Find the version.** Read the release page of `argoproj-labs/argocd-image-updater`; take the newest v1.x that builds against Argo CD 3.6 (v1.5.1 does, per its release notes). Download `config/install.yaml` at that tag to the scratchpad; record version, date and SHA-256. Look up the image digest with `crane digest` or `docker buildx imagetools inspect`.
- [ ] **Step 2: Write `argocd-image-updater.yaml`** from it with only these edits, listed in the header comment (style of `argocd.yaml`): namespace `argocd`; image as `tag@sha256:<digest>`; the resource requests/limits from Global Constraints; no ClusterRole (watch `argocd` only); no metrics Service/ServiceMonitor if upstream adds one; `readOnlyRootFilesystem` and non-root kept as upstream has them.
- [ ] **Step 3: Write the failing check** `scripts/lib/check-argocd-image-updater.py` (follow `check-argocd-namespaces.py`): asserts image uses `@sha256:`, one replica, memory limit ≤ 128Mi, request ≤ 48Mi, no `ClusterRole`/`ClusterRoleBinding` document, namespace `argocd` everywhere. Wire it into `scripts/lint.sh` (PR CI), and run it: Expected: FAIL before Step 2's file exists, PASS after.
- [ ] **Step 4: Wire the playbook.** Add the file to the `copy` loop; apply it with the same `--server-side --force-conflicts` command after ArgoCD's rollout wait; wait for the CRD `Established` and for `deployment/argocd-image-updater-controller`. Run `ansible-playbook --syntax-check`, `ansible-lint`, `yamllint`.
- [ ] **Step 5: Trivy.** Run `bash scripts/security-scan.sh repo`; for each accepted finding add one ID-scoped, path-scoped entry with a statement. Expected: gate passes, no repo-wide entry.
- [ ] **Step 6: Docs and commit.** Update `docs/ARGOCD.md` ("What is installed": version, checksum, date, memory) and the changelog. Commit `feat: install ArgoCD Image Updater (pinned, no cluster-wide role)`. Open PR 2a; **stop for the owner's approval and the `platform` approval gate**.

### Task 2 (spike, not committed): does write-back work with the config repo, and can its settings be given once?

Runs by hand on master01 after PR 2a is applied and the owner prerequisites are done. Everything it creates is deleted at the end. **Round 1 result (2026-12-06):** the `main` chart plus `env/spike` values layout inside `devops-projects` is refused by ArgoCD itself (same repository, different revision), so write-back never got a chance; round 2 uses the config repo.

**Spike result (done 2026-12-06, Image Updater v1.5.1, ArgoCD v3.6.4):** (a) yes: with the tags in the config repo, Image Updater committed the newest tag to `main` of `devops-projects-env`, touching only `spike/dreadnought/image.yaml`, and `devops-projects` was untouched. (b) yes: with `manifestTargets.helm.spec: image` it writes `image: <repo>:<tag>` as one string, which the chart takes as it is. (c) yes: one `ImageUpdater` with `applicationRefs: [{namePattern: "<pattern>", useAnnotations: true}]` read these Application annotations (`argocd-image-updater.argoproj.io/` prefix): `image-list: app=ghcr.io/zulhardy-lab/<app>`, `app.update-strategy: newest-build`, `app.allow-tags: regexp:^sha-[0-9a-f]{40}$`, `app.helm.image-spec: image`, `write-back-method: git:secret:argocd/git-creds`, `git-repository`, `git-branch: main`, `write-back-target: helmvalues:/<env>/<app>/image.yaml`. So the ApplicationSet sets them from the app name and environment and a new app needs no platform PR. (d) yes: the GitHub App Secret authenticated the HTTPS push. (e) not tested: seed `<env>/<app>/image.yaml` for every new app. Image Updater did **not** add any Helm override to the Application (its `helm` block kept only `valueFiles` and `ingress.host`), so it does not fight the ApplicationSet. Image Updater polls about every 2 minutes. Round 1 of the spike also showed ArgoCD refuses the chart and `$values` from two revisions of one repository, which is why the config repo exists.

**Files:** a scratch directory only (`spike/application.yaml`, `spike/imageupdater.yaml`); the result goes into `docs/ARGOCD.md` ("Phase 2: spike result") in Task 6.

- [ ] **Step 1: Apply a throwaway Application `spike-dreadnought`** in `argocd`, project `default`, destination namespace `spike` (create it by hand), with the two-source layout: chart `apps/dreadnought/chart` from `devops-projects` `main`, and `ref: values` from `devops-projects-env` `main`, `valueFiles` ending in `$values/spike/dreadnought/image.yaml` (an older tag, set by the owner). Expected: Application Synced and Healthy, running that older tag.
- [ ] **Step 2: Apply an `ImageUpdater` CR** `spike` in `argocd`: `applicationRefs: [{namePattern: spike-dreadnought, images: [{alias: app, imageName: ghcr.io/zulhardy-lab/dreadnought, commonUpdateSettings: {updateStrategy: newest-build, allowTags: "regexp:^sha-[0-9a-f]{40}$"}, manifestTargets/helm mapping so the value is `image` as one string}]}]`, `writeBackConfig: {method: git:secret:argocd/git-creds, gitConfig: {branch: main, writeBackTarget: "helmvalues:/spike/dreadnought/image.yaml"}}` with `repository: https://github.com/zulhardy-lab/devops-projects-env.git`; use `manifestTargets.helm.spec: image` so the full image string goes into the `image` key. Check the `image` value is written as the full reference `repo:tag` (the chart takes one string); if Image Updater writes `name`/`tag` pairs, the chart needs an `image` computed from them — record this as a finding, do not change the chart here.
- [ ] **Step 3: Push a new image tag** (an older tag in `image.yaml` is enough: set it by hand, let Image Updater move it forward). Expected: a commit by Image Updater on `main` of `devops-projects-env` only, the `spike/dreadnought/image.yaml` line changed, the Application re-synced. Read the controller log for the commit.
- [ ] **Step 4: Answer five questions, in writing:** (a) Does it commit the new tag to the config repo's `main` (file `spike/dreadnought/image.yaml`), and does `devops-projects` stay untouched? (b) Is the image value usable by the chart as it is written? (c) Can the ImageUpdater settings (image name, write-back file) be given **once** for all apps? Test round 2 with `useAnnotations: true` and annotations on the Application (an ApplicationSet could set them from `argocd.yaml`), against one entry per app. (d) Does Git write-back authenticate with the GitHub App Secret (`githubAppID`, `githubAppInstallationID`, `githubAppPrivateKey`) over HTTPS? If not, stop and ask the owner: the fallbacks (a personal access token, or allowing deploy keys in the organisation) are weaker. (e) If `spike/dreadnought/image.yaml` is deleted, does write-back create it, or must the owner seed it for every new app?
- [ ] **Step 5: Clean up.** Delete the `spike` Application, `ImageUpdater` and namespace, and the `spike/` folder of the config repo; confirm `kubectl -n spike get all` is gone.
- [ ] **Step 6: Decide.** (a), (b) and (d) yes → continue with Task 3. Any of them no → **stop and ask the owner** (the spec's fallback is in-cluster write-back with no Git record). (c) per app → Task 4 gets one `ImageUpdater` entry per ArgoCD app (an extra platform PR per new app); say so to the owner before building it.

### Task 3 (PR 2b): AppProject `apps`

**Files:**
- Create: `ansible/files/k8s/argocd-apps.yaml` (AppProject; Task 4 adds the ApplicationSet to the same file), `scripts/lib/check-argocd-apps.py`
- Modify: `ansible/playbooks/argocd.yml` (copy + apply the new file after `argocd-platform.yaml`), `scripts/lint.sh`

**Interfaces:**
- Produces: AppProjects `apps-uat` and `apps-prd` (Global Constraints). Consumed by Task 4 (`project: apps-{{.env}}`).

- [ ] **Step 1: Write the failing check** `scripts/lib/check-argocd-apps.py FILE`: parses the AppProjects `apps-uat` and `apps-prd` and fails unless (test names): `sourceRepos` is exactly the two URLs, devops-projects and devops-projects-env; `destinations` are exactly the in-cluster server with namespaces `*-uat` and `*-prd`; there is **no** `clusterResourceWhitelist` entry; `namespaceResourceWhitelist` equals the deployer kinds and contains no `Secret`; the kinds list is a subset of what `homelab-app-deployer` in `app-platform.yaml` can create (the script reads that file and compares). Run it; Expected: FAIL (file missing).
- [ ] **Step 2: Write the AppProject** to satisfy it. Add `orphanedResources: {warn: true}` so unmanaged objects in an app namespace show as warnings, not deletions. No sync windows yet.
- [ ] **Step 3: Wire into the playbook and `lint.sh`**; run the check, `yamllint`, `ansible-playbook --syntax-check`. Expected: pass.
- [ ] **Step 4: Commit** `feat: ArgoCD project for apps (deployer kinds only, no Secret)`.

### Task 4 (PR 2b): ApplicationSet `apps` and ImageUpdater resources

**Files:**
- Modify: `ansible/files/k8s/argocd-apps.yaml` (ApplicationSet), `scripts/lib/check-argocd-apps.py`
- Create: `ansible/files/k8s/argocd-image-updater-apps.yaml` (shape from the spike's answer (c))
- Modify: `ansible/playbooks/argocd.yml` (apply it, and wait for the CRD first)

**Interfaces:**
- Consumes: project `apps` (Task 3); the spike's result (Task 2); chart contract from devops-projects step 1 (`image` and `ingress.host` values, `values-<env>.yaml`).
- Produces: Applications `<app>-uat`, `<app>-prd` for every `apps/*/argocd.yaml` on `main`; none exist today.

- [ ] **Step 1: Extend the check (failing first)**: for the ApplicationSet assert (test names): `goTemplate: true` with `missingkey=error`; `preserveResourcesOnDeletion: true`; no `finalizers`; `project: apps`; a matrix of a Git files generator (`apps/*/argocd.yaml`, repo devops-projects, revision `main`) and a list `[uat 192.168.0.120, prd 192.168.0.121]`; `CreateNamespace=false` and no `Prune=true`; the rendered UAT template has `automated.selfHeal: true`, `automated.prune: false`; **the rendered PRD template has no `automated`** (use `templatePatch` or two ApplicationSets; the check renders each env's `syncPolicy` and asserts). Run: FAIL.
- [ ] **Step 2: Write the ApplicationSet** with the two sources and `retry` (`limit: 5`, backoff `10s` ×2, max `3m`) so a first sync before onboarding recovers. Add `ignoreDifferences` only for fields a real UAT sync shows as noise (record each with a comment saying which field and why; none up front).
- [ ] **Step 3: Write the ImageUpdater resources** per the spike: one `ImageUpdater` for UAT (`namePattern: "*-uat"`) and one for PRD (`"*-prd"`), both `gitConfig.branch: main`, repository `https://github.com/zulhardy-lab/devops-projects-env.git`, `method: git:secret:argocd/git-creds` (App credentials work over HTTPS; no SSH host key is involved), write-back target `helmvalues:/<env>/<app>/image.yaml` (given per app by annotation if the spike says so). Image name and write-back file as the spike found.
- [ ] **Step 4: Dry-run on the cluster:** `kubectl apply --server-side --dry-run=server -f` for both files. Expected: accepted. Then apply by the pipeline (after PR approval) and check `kubectl -n argocd get applications` shows **only** `kube-state-metrics` and `descheduler` (no `argocd.yaml` exists yet).
- [ ] **Step 5: Project refusal test (live, throwaway).** Apply a throwaway Application in project `apps` pointing at a scratch path of `devops-projects` containing a `Secret` — or use `argocd app sync --dry-run` on one made from a local manifest — and check each is **refused**: a `Secret`, a `Namespace`, a `ClusterRole`, destination namespace `kube-system`, destination `argocd`. Delete it afterwards. Expected: five refusals, nothing created.
- [ ] **Step 6: Commit** `feat: ArgoCD ApplicationSet for opted-in apps and Image Updater write-back`.

### Task 5 (PR 2b): the `approver` account

**Files:**
- Modify: `ansible/files/k8s/argocd.yaml` (`argocd-cm`: `accounts.approver: login`; `argocd-rbac-cm`: policy; add the edit to the header's list), `scripts/lib/check-argocd-apps.py` or a new `check-argocd-rbac.py`

- [ ] **Step 1: Write the failing check** using ArgoCD's own tool: `argocd admin settings rbac can role:approver <action> applications <project>/<app> --policy-file <rbac-csv>` for these cases, each with the expected answer: `get apps/x-prd` allow; `get apps/x-uat` allow; `sync apps/x-prd` allow; `sync apps/x-uat` **deny**; `delete apps/x-prd` **deny**; `override apps/x-prd` **deny**; `create`/`update` **deny**; `get clusters`/`repositories` (secrets-adjacent) **deny**; `exec` **deny**. Run: FAIL.
- [ ] **Step 2: Add the account and policy.** `policy.csv`: `p, role:approver, applications, get, apps-*/*, allow` and `p, role:approver, applications, sync, apps-prd/*, allow`; `g, approver, role:approver`. `policy.default` stays `role:readonly` only if it is today (check; do not widen). `accounts.approver.enabled` true, no API key (`apiKey` capability off), `users.anonymous.enabled` stays `false` (verify).
- [ ] **Step 3: Run the check; commit** `feat: ArgoCD approver account (sync PRD only)`. Do not set a password: the owner runs `argocd account update-password --account approver` after merge and stores it in their password manager.

### Task 6 (PR 2b): docs, changelog, review

**Files:**
- Modify: `docs/ARGOCD.md`, `AGENTS.md`, `docs/changelog/changelog.md` ("Added"), `docs/changelog/bugfixes.md` only if a defect turned up

- [ ] **Step 1: `docs/ARGOCD.md`:** add "Phase 2: apps" (what each new object is and why; the chart/two-sources layout; the PRD flow: Image Updater commit to `prd/<app>/image.yaml` in the config repo, OutOfSync, read the diff, `approver` presses Sync; how History and Rollback behaves and why UAT's button is off; credentials table with who creates what; rotation of the App's private key (generate a new one in the App's settings, replace the Secret, delete the old key); the spike result). Update "Open decisions": approval is **a person pressing Sync as `approver`**; auto-sync only in UAT; "Apps" decision resolved by this phase; note what is still open (SSO, notifications, External Secrets, one shared approver login).
- [ ] **Step 2: `AGENTS.md`:** replace the "only observes" bullet with the new boundary (platform files stay manual-sync and Ansible-applied; app Applications are generated from `devops-projects`; the keep-out list stays).
- [ ] **Step 3: Full local validation:** `bash scripts/lint.sh` and the new check scripts. Expected: all pass.
- [ ] **Step 4: One fresh whole-branch review** (most capable model) against this plan and the spec, using the Review Focus list. Fix Critical/Important in one pass, each with a failing test first.
- [ ] **Step 5: PR 2b** with Summary / Validation / Impact; Impact states: no app is on ArgoCD yet, one new pod (Image Updater), one new login (`approver`), two credentials created by the owner. **Stop for the owner's approval.**

### Verification after both PRs are merged and applied (owner-run, agent reads results)

1. `kubectl -n argocd get applications` lists only the two platform apps; `kubectl -n argocd get appproject apps`, `applicationset apps`, `imageupdater` exist; the Image Updater pod is Running and memory is within its limit.
2. The App can write only where intended: it is installed on `devops-projects-env` **only** (not on `devops-projects`, so it cannot change code or charts), has only Contents write, and the spike's commit landed in the config repo and nowhere else. The owner checks both in the App's installation page.
3. Logging in as `approver`: can sync a `*-prd` Application, cannot sync `*-uat`, cannot delete.
4. `kubectl top nodes` shows no node over 90% memory; requests still under the 75% rule with one worker lost.

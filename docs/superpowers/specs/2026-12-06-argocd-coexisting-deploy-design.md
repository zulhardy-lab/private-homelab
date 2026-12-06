# Deploy apps by GitHub Actions or by ArgoCD, side by side (design)

Date: 2026-12-06. Status: **approved by the owner on 2026-12-06.** Step 1 (chart + Helm-aware scripts) is merged and deployed (PR #46); steps 2 and 3 are not built yet. Step 2 plan: private-homelab `docs/superpowers/plans/2026-12-06-argocd-apps.md`.

## Intent and why

The owner wants GitOps next to the pipeline that exists today, not instead of it. Each app picks how it is
deployed: **push** (the `apps` workflow runs `kubectl apply`, as today, the default) or **ArgoCD**. For ArgoCD apps,
GitHub Actions only does CI (test, scan, build, push the image to GHCR). **Everything after that is ArgoCD:**
spotting the new image, deploying UAT, the PRD decision, diff, health, history and rollback. The owner can move an app
either way with a pull request.

The reason is learning and showcasing, as in private-homelab's phase 1 (`docs/ARGOCD.md`: "Apps: moving application
deployments from devops-projects to GitOps is a separate project"). This is that project, as a pilot.

"GitHub just holds the application code" has one limit: ArgoCD syncs from Git, so each ArgoCD app's Helm chart lives
in Git too (in its `apps/<app>/chart/` folder). GitHub does not deploy, promote or approve for these apps.

## Goals

- An app deploys by **exactly one** method. The choice is one file in the app's folder.
- Apps that don't opt in behave exactly as today.
- CI stays: tests, scans, image build, push to `ghcr.io/zulhardy-lab/<app>`, onboarding of namespaces.
- For ArgoCD apps: **UAT** updates by itself (auto-sync, self-heal) when a new image appears. **PRD** only changes when
  a person presses **Sync** in ArgoCD after reading the diff. ArgoCD's History and Rollback works on PRD.
- Use as much of ArgoCD as fits (see *ArgoCD features used*).
- Helm: one chart per ArgoCD app.
- No secret value in Git; every new credential is created by the owner by hand and is as narrow as possible.
- A pilot app (`dreadnought`) proves it before any other app moves.

## Non-goals

- Moving `hpa-demo`, `linux-quiz` or `profile-page` (RBAC, a database cluster, generated Secrets: each needs its own
  design). They keep push.
- Retiring the push pipeline.
- Managing real application secrets with ArgoCD (External Secrets + OpenBao): a later proposal. See *Secrets*.
- Auto-pruning: ArgoCD never deletes anything here, as the pipeline never does.
- Notifications, Argo Rollouts (canary / blue-green), SSO, multi-cluster: later, see *Left for later*.
- Changing OpenBao, `app-platform.yaml` or onboarding.

## Anti-goals (a failure even if it technically works)

- Push and ArgoCD both writing to the same app's namespace.
- A change reaching PRD without a person pressing Sync.
- ArgoCD (or its image updater) able to create more than the deploy accounts can today, or to change `main`.
- A token, key or password in Git.

## Constraints

- Repo rules (`docs/agent-rules/`): changes to GitHub Actions and deployment pipelines, architecture, dependencies,
  **authentication / authorization** and **secret management** need the owner's approval. The agent never merges or
  approves PRs and never creates or handles credentials. Changelog and bugfix history are updated with each change.
- ArgoCD (v3.6.4) is installed by private-homelab, in phase 1: its only project, `platform`, may touch `kube-system`.
  Everything on the ArgoCD side below is a **private-homelab change with platform approval**. The upstream
  application controller can read and write the whole cluster, so the AppProject is the only limit on an app.
- Namespaces `<app>-uat` / `<app>-prd` are made by onboarding (`app-onboarder`); onboarding keeps running for ArgoCD
  apps. If an Application syncs before its namespace exists (first deploy only), a sync `retry` covers it.
- `main` requires a pull request (ruleset). OpenBao accepts tokens from `apps.yml` on `main` only.
- Every app: at least 2 replicas spread over the workers; allowed kinds as in the README.
- Workers have 2 GB: the added pods must fit with one worker lost (see *Risks*).
- The repo is public, so ArgoCD reads it with no credential.

## Approaches considered

- **A. Pilot, push stays for everything else (chosen).** Low risk, easy to undo.
- **B. Move all apps, retire push.** Rejected: `linux-quiz` / `hpa-demo` don't fit a generic chart, and it removes
  a working pipeline before the new one is proven.

How the new image tag gets into ArgoCD (owner chose option 1 on 2026-12-06):

1. **Image Updater, Git write-back (chosen).** Tags change as commits in a separate config repo, `zulhardy-lab/devops-projects-env`: Git stays the record, and
   ArgoCD history matches Git. Costs one Git credential (a GitHub App), a new component and one small repo.
2. Image Updater, in-cluster only: no Git credential, but Git no longer says which image runs. Fallback if (1)
   cannot work with our Application layout (see *Spike*).

**Design change after the spike (2026-12-06).** The first layout kept the tags on `env/uat` / `env/prd` branches of
`devops-projects` itself, next to the chart on `main`. ArgoCD refuses that: an Application may not take the chart from
one revision of a repository and `$values` from another revision of the same repository (`cannot reference a different
revision of the same repository`). So the tags moved to the separate config repo. The chart stays in `devops-projects`.
3. CI commits the tag from a workflow: needs GitHub approval jobs, i.e. GitHub deploying. Rejected by the owner's
   wish that GitHub only hold the code. (A bot PR to `main` cannot work either: PRs opened with the workflow's token
   don't run the required checks.)

## Design (the owner's decisions, plus my calls marked *[call]*)

### 1. Choosing the method

*[call]* A file `apps/<app>/argocd.yaml` means "ArgoCD deploys this app". No file: push, as today. `deploy.disabled`
still wins (nothing deploys). The file is small YAML (`app: <name>`) so the ApplicationSet can find it.

| Switch | What happens |
|---|---|
| push → ArgoCD | `apps` stops deploying the app by push. The ApplicationSet creates `<app>-uat` and `<app>-prd`; they adopt the running objects (same content, so no restart if the render matches). |
| ArgoCD → push | `apps` deploys by push again. The Applications go away but their workloads stay (no finalizer, `preserveResourcesOnDeletion`). |

`scripts/changed-apps.sh` gets a mode `deployable-by push|argocd`. `apps.yml`'s `detect` outputs `push_apps`;
`deploy-uat` / `deploy-prd` use it. `onboarded` still runs for both. **That is the only workflow change** (CI/CD,
needs approval).

### 2. Chart

*[call]* `apps/<app>/chart/` (Chart.yaml, `values.yaml`, `values-uat.yaml`, `values-prd.yaml`, `templates/`), one
chart per app. Per-environment values hold the Ingress host (from `scripts/lib/envs.sh`'s convention) and anything
else that differs.

*[call]* **One source, two deployers.** When `chart/` exists, the push path renders it with `helm template` (same
values files, image and host passed in) and applies it as today. Flipping `argocd.yaml` changes *who* applies, never
*what*. Apps with `k8s/` keep placeholders unchanged. For `changed-apps.sh`, an "app" has `k8s/` or `chart/`.

Helm is pinned by version and checksum in the scripts, like Trivy. New dependency, covered by this approval. PR
checks for `chart/` apps: `helm lint`, `helm template` for both environments, the same manifest tests on the output,
and a check that an ArgoCD chart contains no `Secret`.

### 3. How the image reaches the cluster

```
merge to main -> test, scan, build, push ghcr.io/zulhardy-lab/<app>:sha-<commit>   (GitHub Actions, as today)
                 Image Updater (in the cluster) sees the new tag in GHCR
                   -> commits it to devops-projects-env  (uat/<app>/image.yaml)   -> <app>-uat auto-syncs
                   -> commits it to devops-projects-env  (prd/<app>/image.yaml)   -> <app>-prd shows OutOfSync + diff
                 owner presses Sync on <app>-prd (ArgoCD)                 -> PRD updated
```

*[call]* Each Application has two sources: the **chart** from `devops-projects` `main` (`apps/<app>/chart`) and the
**image values** from `devops-projects-env` `main` (a `ref: values` source, file `<env>/<app>/image.yaml`). So a chart
change on `main` also shows up in both environments, and PRD still waits for Sync. The config repo holds nothing but
image tags (public, so ArgoCD reads it with no credential).

*[call]* Image Updater watches `^sha-[0-9a-f]{40}$` tags, strategy `newest-build`. **PRD is offered the newest build,
which is not always the one UAT ran** if several merges happen in a row; the reviewer compares the PRD diff's tag with
the one UAT runs before pressing Sync.

*Spike (step 2 below):* round 1 found the same-repository rule above. Round 2 checks, with the config repo, that Image
Updater writes the tag through the GitHub App, that the image arrives as one string (`helm.spec`), and whether its
settings can be given once for all apps (`useAnnotations`, set from `argocd.yaml` by the ApplicationSet) or need an
entry per app. If write-back does not work, fall back to option 2, and ask the owner again before building it.

### 4. ArgoCD side (private-homelab, separate PRs)

- AppProject **`apps`** (built as two projects, `apps-uat` and `apps-prd`, with the same content except the destination namespace; see `docs/ARGOCD.md`): sources `https://github.com/zulhardy-lab/devops-projects.git` and `https://github.com/zulhardy-lab/devops-projects-env.git` only; destinations
  `*-uat` / `*-prd` on the in-cluster server only; **no cluster-scoped kinds**; namespaced kinds limited to what the
  deployers can create today (copy from `app-platform.yaml`); `Secret` refused. Optional sync window on PRD.
- ApplicationSet **`apps`**: Git *files* generator over `main`, `apps/*/argocd.yaml`, crossed with `[uat, prd]`,
  producing `<app>-<env>`. `preserveResourcesOnDeletion: true`, no finalizer, `CreateNamespace=false`. UAT:
  `automated` + `selfHeal`, `retry`. **PRD: no `automated` block (manual sync).** `prune: false` everywhere.
  `ignoreDifferences` for API defaults as needed. The CNPG and onboarding admission policies still apply.
- **Image Updater**, pinned by digest like ArgoCD, in `argocd`, small memory limits, reading GHCR (public: no
  credential) and writing to the config repo through a Git credential (below).
- **Accounts and roles** *(authentication / authorization change, needs approval)*: a local account `approver`
  whose role may only `get` and `sync` (and `action`/rollback) on `apps/*-prd`, plus the existing `admin` for
  platform work. The password is set by hand. Anonymous and everything else stay read-only or off.
- `docs/ARGOCD.md` updated: phase 2 (apps), and its open decisions resolved: the approval is **a person pressing
  Sync as `approver`**; auto-sync is on for apps in UAT only.

### 5. Credentials *(secret-management change: owner creates all of these by hand; none in Git)*

| What | Used by | Scope | Where it lives |
|---|---|---|---|
| GitHub App (installed **only on `devops-projects-env`**; permission `Contents: read and write`) | Image Updater | It can write only to the config repo, never to `devops-projects`: it cannot change code, charts or workflows. A ruleset on the config repo's `main` requires pull requests for everyone except this App and admins. Its tokens last one hour; only its private key is long-lived | Secret `argocd/git-creds` (`githubAppID`, `githubAppInstallationID`, `githubAppPrivateKey`), created with `kubectl`; rotate the key yearly |
| `approver` password | The owner | ArgoCD role above | The owner's password manager |
| GHCR pull token | Image Updater | **Only if** the package is private. Pods already pull the images without a pull secret, so it is probably public: checked at build time | n/a if public |

Nothing here is read by the pipeline, and `apps.yml` gets no new secret or permission.

### 6. Secrets in the apps

ArgoCD apps hold no secret values in Git. *[call]* In this version an ArgoCD app may only use Secrets that already
exist: none (the pilot), or operator-made (CNPG's `<app>-pg-app`). `generated-secrets` is a push-path step; Helm
rendered by ArgoCD has no equivalent (`lookup` returns nothing there, so it would regenerate on every sync). The
proper answer is External Secrets Operator reading from OpenBao, which is a platform addition and its own proposal.

### 7. ArgoCD features used

Applications and ApplicationSets (files generator × environments), AppProject guardrails, auto-sync + self-heal
(UAT), manual sync with a pre-sync **diff** (PRD), **History and Rollback** (PRD), health status, **Image Updater**
with Git write-back, sync `retry`, `ignoreDifferences`, RBAC with a restricted account, optional sync windows,
**sync waves / hooks** available to charts (e.g. a PreSync Job) once an app needs ordering.

### 8. Rollback

- **PRD, in ArgoCD (History and Rollback):** instant, changes the cluster only. the config repo's `prd/<app>/image.yaml` still has the new tag, so
  the Application shows OutOfSync and a Sync would redeploy it. Make Git agree next.
- **Durable, in Git:** revert the commit in the config repo (`prd/<app>/image.yaml` or `uat/<app>/image.yaml`), or pin the tag by committing the older one.
  Image Updater would move it forward again on the next new build, so for a bad *build* revert the code on `main`.
- **UAT:** auto-sync is on, so the rollback button is unavailable; use the Git way.
- **Whole app:** delete `argocd.yaml` to return to push.

## Delivery in three steps (each its own PR, approved separately)

1. **devops-projects:** `dreadnought` becomes a chart; push renders it; `changed-apps.sh`, tests and PR checks learn
   `chart/`. Nothing is on ArgoCD yet. *Verify:* the render equals what is deployed today (diff) and the push deploy
   to UAT and PRD behaves as before.
2. **private-homelab:** **spike** (Image Updater write-back to the config repo with a two-source Application, in a throwaway
   Application), then AppProject, ApplicationSet, Image Updater, the `approver` account, docs. The owner creates the
   config repo, its ruleset and the GitHub App. *Verify:* no Application appears yet (no `argocd.yaml`); the
   project refuses a `Secret` and a `kube-system` destination in a dry run; the App is installed on the config repo only
   (not on `devops-projects`).
3. **devops-projects:** `apps/dreadnought/argocd.yaml`, `deployable-by` in `changed-apps.sh` and `apps.yml`, README
   section "Deploying with ArgoCD", changelog.

## Success criteria

1. Merging a change to `dreadnought`'s app: after the build, a commit in the config repo (`uat/dreadnought/image.yaml`) appears by itself and
   `dreadnought-uat` becomes Synced/Healthy on the new image; the push jobs skip the app.
2. `dreadnought-prd` shows OutOfSync with the new image in the diff and **does not change** until `approver` presses
   Sync; then it runs the image.
3. Drift: `kubectl scale` on UAT is undone by self-heal; on PRD it shows OutOfSync and stays until Sync. Removing a
   manifest deletes nothing (prune off).
4. History and Rollback on `dreadnought-prd` returns it to the previous image.
5. Deleting `argocd.yaml` returns the app to push with no manifest change and no restart.
6. `hpa-demo`, `linux-quiz` and `profile-page` behave exactly as before.
7. The GitHub App is not installed on `devops-projects`, so it cannot push there; no secret value is in Git; `apps.yml` has no new secret.

## Risks and limits

- **Memory.** Image Updater is one more pod on 2 GB workers. Before step 2, the owner provides `kubectl top nodes`
  and the node allocation, and the sum must still fit with one worker lost (as `apps-with-db-ha-rules.md` requires).
- **Single ArgoCD controller / Redis.** A node loss pauses syncs about a minute; running apps are unaffected.
- **The GitHub App can write to the whole config repo at GitHub's level.** That is why it is installed there only, and
  not on `devops-projects`: verify the installation in step 2 and after any change. Rotate its private key.
- **Shared `approver` login, no SSO.** A Sync leaves no per-person record. Git (the config repo's `prd` commit) records what
  changed, not who pressed Sync. A forgotten Sync leaves PRD OutOfSync, visible but not alerted.
- **ArgoCD's controller is powerful.** The AppProject whitelist is the only limit on what a chart may create; review
  it closely.
- **No gate on UAT health for PRD.** The reviewer checks the UAT Application before syncing PRD.
- **First adoption** of objects the pipeline applied should be a no-op if the render matches; a difference restarts
  pods in UAT. Verified in step 1's diff.
- **PRD gets the newest build**, not necessarily UAT's (see section 3).

## Left for later

Notifications controller (alerts on OutOfSync/Degraded; needs a destination and its secret), Argo Rollouts, SSO and
per-person accounts, External Secrets with OpenBao, a read-only ArgoCD account for CI, moving the other three apps.

## Left to the builder

Image Updater version and configuration style, chart layout, the exact kinds in the AppProject, Helm and Image
Updater versions and digests, `ignoreDifferences`, retry settings, the check that GHCR packages are public, and the
test list.

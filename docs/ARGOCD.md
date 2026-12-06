# ArgoCD

ArgoCD is a GitOps tool: it compares what is in Git with what is running in the cluster and shows the difference.
Here it is a **learning step**, in phases. In phase 1 it only **watches** two platform manifests and changes nothing
unless you press Sync. Everything else is deployed the way it was before.

Installed by [`argocd.yml`](../ansible/playbooks/argocd.yml), which the homelab pipeline runs after the `platform`
approval. Design: [`docs/superpowers/specs/2026-12-04-argocd-design.md`](superpowers/specs/2026-12-04-argocd-design.md).

## Contents

- [What is installed](#what-is-installed)
- [What it watches, and what it does not](#what-it-watches-and-what-it-does-not)
- [Open the UI](#open-the-ui)
- [Words you'll see](#words-youll-see)
- [Drift test](#drift-test)
- [Phase 2: apps](#phase-2-apps)
- [Taking it away](#taking-it-away)
- [Open decisions for later phases](#open-decisions-for-later-phases)

## What is installed

| Part | Detail |
|---|---|
| Version | ArgoCD **v3.6.4**, from the upstream `manifests/install.yaml` at that tag |
| Source and check | Downloaded 2026-12-04; SHA-256 `e26d1a14dac27b38af2929a6936954da00f00d4b9721acae37d2fd1c59b2f88d`. Images are pinned by digest |
| Where | Namespace `argocd`, on the worker nodes (k8s01, k8s02 and, in this repo's cluster, k8s03; master01 runs no app pods) |
| Pods | `argocd-server` ×2 and `argocd-repo-server` ×2 (spread over the workers), `argocd-application-controller` ×1, `argocd-applicationset-controller` ×1, `argocd-redis` ×1 |
| Left out | Dex (single sign-on) and the notifications controller. Nothing here uses them and they cost memory |
| Memory | Limits: server 256 Mi, repo-server 512 Mi, controller 512 Mi, ApplicationSet controller 256 Mi, Redis 128 Mi (requests are much lower). No CPU limits |
| Image Updater | v1.5.1 (`argocd-image-updater.yaml`, downloaded 2026-12-06, SHA-256 `95a227049bd5e1e4968675294fdcf51ec42e97d309a76dc2e81bfc24b0e95708`), image pinned by digest. One pod; requests 20m / 48Mi, memory limit 128Mi. **Idle for now:** no `ImageUpdater` resource exists, so it watches and writes nothing. No ClusterRole (it reads the `argocd` namespace only). Edits to upstream: header of that file. Watch for `OOMKilled` once the first `ImageUpdater` is added |
| Edits to upstream | Listed at the top of [`argocd.yaml`](../ansible/files/k8s/argocd.yaml). Nothing else was changed |

The controller, the ApplicationSet controller and the server can read the whole cluster, as upstream designs them.
What the **Applications** may create is limited by the `platform` project (below).

**Single instances.** The controller and Redis run once. If their node goes down, the UI and sync pause until the pods
are rescheduled (about a minute); the managed workloads keep running, because ArgoCD is not in their path.

## What it watches, and what it does not

[`argocd-platform.yaml`](../ansible/files/k8s/argocd-platform.yaml) creates:

- the project **`platform`**: only this repo (`https://github.com/zulhardy-lab/private-homelab.git`) as a source, only the `kube-system` namespace as a destination, and only
  `ClusterRole` and `ClusterRoleBinding` as cluster-wide kinds;
- the ApplicationSet **`platform-manifests`**, which creates one Application per element of its list:

| Application | File in Git | Also applied by |
|---|---|---|
| `kube-state-metrics` | `ansible/files/k8s/kube-state-metrics.yaml` | `monitoring.yml` |
| `descheduler` | `ansible/files/k8s/descheduler.yaml` | `k3s.yml` |

Both track `main` and have **manual sync only**: no auto-sync, no self-heal, no prune. Ansible still applies both
files after every merge (with the same content), so there is only one active writer. The Ansible tasks are removed in
the later change that turns on auto-sync.

**Not managed by ArgoCD, on purpose:** OpenBao, `app-platform.yaml`, `app-deployer-rbac.yaml.tmpl` and
`openbao-broker.yaml`. They bootstrap the access the pipeline uses; a wrong sync there could lock out the pipeline that
would repair it. Application deployments (`devops-projects`) are Phase 2, below: only apps that opt in.

**Nothing deletes workloads.** The Applications have no deletion finalizer, and the ApplicationSet has
`preserveResourcesOnDeletion`. Deleting an Application, the ApplicationSet or ArgoCD itself leaves the pods running.

**Tracking.** ArgoCD marks what it manages with an annotation (`argocd.argoproj.io/tracking-id`), not with the
default `app.kubernetes.io/instance` label, which the manifests may already use.

## Open the UI

Address: **http://argocd.192.168.0.111.nip.io** (Traefik, plain HTTP, home network only; [nip.io](https://nip.io)
turns the name into 192.168.0.111; Traefik answers on every worker, so `argocd.192.168.0.112.nip.io` or
`argocd.192.168.0.113.nip.io` also work if k8s01 is down). Log in as `admin`. The first password is generated in the cluster and is not in
Git:

```bash
kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d; echo
```

After the first login, change it (User Info → Update password) and delete the generated secret:

```bash
kubectl -n argocd delete secret argocd-initial-admin-secret
```

## Words you'll see

| Word | Meaning |
|---|---|
| **Synced / OutOfSync** | The cluster matches Git / it does not (drift, or Git changed) |
| **Healthy / Progressing / Degraded** | Whether the pods, Deployments and so on are working |
| **Sync** | Make the cluster match Git. In phase 1 only a person does this |
| **Drift** | A change made in the cluster by hand (for example `kubectl scale`) that Git does not have |
| **Self-heal** | ArgoCD undoes drift by itself. Off for now |
| **ApplicationSet** | A template that creates several Applications from a list |

## Drift test

Run it with the UI open, on the `kube-state-metrics` Application. kube-state-metrics should have 2 replicas.

1. Make a change by hand:

   ```bash
   kubectl -n kube-system scale deployment kube-state-metrics --replicas=1
   ```

2. The Application becomes **OutOfSync** (the controller checks about every 3 minutes; press **Refresh** to see it at
   once). Open it → **App Diff**: the live `replicas: 1` against `replicas: 2` in Git. ArgoCD changes nothing.
3. Press **Sync** (then Synchronize). Replicas go back to 2 and the Application shows **Synced** and **Healthy**.
4. Check the object: `kubectl -n kube-system get deployment kube-state-metrics -o jsonpath='{.metadata.annotations}'`
   contains `argocd.argoproj.io/tracking-id`.

Self-heal is shown later, when it is switched on: the same step 1 should then be undone without anyone pressing Sync.

**Result:** not run yet.

## Phase 2: apps

Apps in `devops-projects` can now be deployed by ArgoCD instead of the `apps` workflow. Each app picks one method;
push (the workflow's `kubectl apply`) stays the default. Design: `docs/superpowers/specs/2026-12-06-argocd-coexisting-deploy-design.md`;
steps for a new app: `devops-projects` → `docs/agent-rules/apps-on-argocd-rules.md`.

**Nothing is switched on by this phase.** An app opts in with `apps/<app>/argocd.yaml` in `devops-projects`
(a later change there). Until one exists, the ApplicationSet creates no Application.

| Object | File | What it does |
|---|---|---|
| AppProjects `apps-uat`, `apps-prd` | [`argocd-apps.yaml`](../ansible/files/k8s/argocd-apps.yaml) | The only limit on an app (one project per environment, so a rule such as "sync PRD" is about a project, not about how an Application is named): sources are the `devops-projects` chart and the `devops-projects-env` repo; destinations are namespaces `*-uat` (`apps-uat`) or `*-prd` (`apps-prd`) only; no cluster-wide kinds; the namespaced kinds are what the app deployer role can create **plus ReplicaSet and Pod**, which an app never deploys but ArgoCD must be allowed to see (a project hides what it does not allow, and Image Updater needs the running Pods); **never a Secret** |
| ApplicationSet `apps` | same file | One Application per `apps/*/argocd.yaml` per environment: `<app>-uat` and `<app>-prd` |
| ImageUpdater `apps-uat`, `apps-prd` | [`argocd-image-updater-apps.yaml`](../ansible/files/k8s/argocd-image-updater-apps.yaml) | Tells Image Updater to watch the `*-uat` / `*-prd` Applications. Its settings are annotations on each Application, set by the ApplicationSet |
| Account `approver` | [`argocd.yaml`](../ansible/files/k8s/argocd.yaml) (`argocd-cm`, `argocd-rbac-cm`) | Login only (no API key). May view the apps in `apps-uat` and `apps-prd` and press **Sync** on the `apps-prd` ones; nothing else (no logs, no delete, no override). Sync is also what History and Rollback does |

**How a new image reaches the cluster**

```text
merge to main in devops-projects -> GitHub Actions: test, scan, build, push ghcr.io/zulhardy-lab/<app>:sha-<commit>
Image Updater (every ~2 min) sees the newer tag
   -> commits it to devops-projects-env:  uat/<app>/image.yaml   -> <app>-uat syncs by itself (auto-sync + self-heal)
   -> commits it to devops-projects-env:  prd/<app>/image.yaml   -> <app>-prd shows OutOfSync and a diff
a person presses Sync on <app>-prd as "approver"                 -> PRD runs the new image
```

- **Two repositories on purpose.** Each Application has two sources: the chart from `devops-projects` (`main`) and the
  image tag from `devops-projects-env` (`main`). ArgoCD refuses a chart and its values from two revisions of the *same*
  repository (found in the spike below), so the tags cannot live on a branch of `devops-projects`.
- **UAT** syncs by itself and heals drift, and it never prunes. **PRD** has no automated sync. No finalizer and
  `preserveResourcesOnDeletion`: deleting an Application or the ApplicationSet keeps the workloads.
- **What the `approver` must never tick.** The Sync dialog on a PRD app has **Prune**, **Force** and **Replace**. Leave all
  three off: Prune deletes what the chart stopped listing (possibly a PVC with data), Replace and Force delete and
  recreate objects. ArgoCD does not stop a person who may press Sync from ticking them, so there are two guards: this
  rule, and the annotation `argocd.argoproj.io/sync-options: Prune=false` that every object of an app's chart carries
  (devops-projects checks it), which keeps even a ticked Prune from deleting that object.
- **PRD gets the newest build**, which is not always the one UAT ran if several merges follow each other: compare the
  tag in the PRD diff with UAT's before pressing Sync.
- **Rollback.** PRD: History and Rollback work for the approver (tried on `dreadnought-prd`, a two-source Application,
  2026-12-06: the older chart and config revisions were deployed, the app showed OutOfSync against Git, and Sync
  returned it to the newest). Leave Prune off. The config repo still has the new tag, so make Git agree by reverting the
  tag commit (a pull request in `devops-projects-env`) and press Sync. UAT: auto-sync is on, so the button is off; revert in Git.
- **Deleting an Application by hand** (admin only; the approver cannot). The UI's default delete (Foreground or
  Background) also deletes the app's workloads; only **Non-cascading** keeps them. The ApplicationSet creates the
  Application again from Git, but a recreated PRD Application starts with an empty **History** (no rollback entries)
  and nothing deployed until the approver presses Sync; UAT redeploys by itself. Once the ApplicationSet did not create
  `dreadnought-uat` again (its status still listed it, the API did not) until its controller was restarted:
  `kubectl -n argocd rollout restart deploy/argocd-applicationset-controller`. To stop an app for good, delete its
  `argocd.yaml` and add `deploy.disabled` in `devops-projects`; deleting the Application does not stop it.
- **First sync of a new app.** Its `<env>/<app>/image.yaml` must exist in `devops-projects-env` (seed it by hand), and its
  namespaces must exist (onboarding makes them; the sync retries until they do).

**Credentials** (all created by the owner by hand; none in Git)

| What | Where | Scope |
|---|---|---|
| GitHub App `argocd-image-updater-homelab` | Secret `argocd/git-creds` (`githubAppID`, `githubAppInstallationID`, `githubAppPrivateKey`) | Contents read/write, installed **only on `devops-projects-env`**: it cannot write to `devops-projects`. A ruleset there requires pull requests for everyone except the App and admins. Its tokens last 1 hour; only the private key is long-lived: rotate it yearly (generate a new key in the App's settings, replace the Secret, delete the old key). The organisation disables deploy keys, which is why it is an App |
| `approver` password | The owner's password manager | `argocd account update-password --account approver`, logged in as `admin` |
| GHCR | none | The packages are public; Image Updater reads them without a credential |

**Spike result (2026-12-06, Image Updater v1.5.1, ArgoCD v3.6.4).** (1) The first layout, chart from `main` and tags on a
branch of the same repository, is refused by ArgoCD: *cannot reference a different revision of the same repository*.
(2) With the tags in `devops-projects-env`, Image Updater committed the newest tag to its `main` through the GitHub App,
only to the one file, writing `image: <repo>:<tag>` as one string (`app.helm.image-spec: image`). (3) One `ImageUpdater`
per environment with `useAnnotations: true` is enough: the image name and the file to write come from annotations on the
Application, so a new app needs no change here. (4) Image Updater did not add any Helm override to the Application.
Not tested: whether it creates a missing `image.yaml` (seed it).

**Check after applying**

```bash
kubectl -n argocd get appproject apps-uat apps-prd; kubectl -n argocd get applicationset apps; kubectl -n argocd get imageupdater
kubectl -n argocd get applications   # still only kube-state-metrics and descheduler until an app opts in
```

The ApplicationSet was **not tested live before merge** (the pull request checks only validate the files). The first real
test is the opt-in of `dreadnought`: if no Application appears, read `kubectl -n argocd describe applicationset apps`
(its conditions say why) and the application controller log; the `approver` cannot see logs, only `admin` can.

## Taking it away

```bash
kubectl delete -f ansible/files/k8s/argocd-platform.yaml
kubectl delete -f ansible/files/k8s/argocd.yaml
```

(or delete namespace `argocd` and the three CRDs `applications`, `applicationsets` and `appprojects` of
`argoproj.io`). `kube-state-metrics` and `descheduler` keep running and Ansible still owns them. Then remove
`argocd.yml` from `PLAYBOOKS` in [`scripts/ci-homelab.sh`](../scripts/ci-homelab.sh).

## Open decisions for later phases

- **Approval.** For the platform files, a merge to `main` still waits for the `platform` approval, and ArgoCD only
  observes them. For apps the approval is **a person pressing Sync as `approver`** (PRD); UAT syncs by itself. A shared
  login leaves no per-person record: SSO and per-person accounts are still open.
- **This repo's pipeline.** OpenBao's GitHub-login roles were set up for `homelab-V2` (bound to its repository ID).
  The scripts now name `private-homelab`, but `private-homelab` cannot deploy until `scripts/bootstrap-automation.sh` is
  re-run for it on master01 (docs/BOOTSTRAP.md). Until then the playbook is run by hand from master01.
- **Private again?** The repo is public, so ArgoCD needs no credential. If it becomes private, ArgoCD needs a read-only
  deploy key for it, as a Secret created by hand (never in Git), and the source URLs change to SSH.
- **Who writes.** When auto-sync is on for a file, remove its Ansible apply task so ArgoCD is the only writer.
- **Apps.** Done as Phase 2 for apps that opt in (`dreadnought` first). Still open: notifications on OutOfSync/Degraded,
  Argo Rollouts, External Secrets with OpenBao (so an ArgoCD app can have its own Secret), a read-only ArgoCD account for
  CI, moving the other apps.
- **Self-management.** ArgoCD managing its own install (app-of-apps) comes after the above.

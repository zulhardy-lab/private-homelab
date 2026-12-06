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
would repair it. Application deployments (`devops-projects`) are not touched either.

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

## Taking it away

```bash
kubectl delete -f ansible/files/k8s/argocd-platform.yaml
kubectl delete -f ansible/files/k8s/argocd.yaml
```

(or delete namespace `argocd` and the three CRDs `applications`, `applicationsets` and `appprojects` of
`argoproj.io`). `kube-state-metrics` and `descheduler` keep running and Ansible still owns them. Then remove
`argocd.yml` from `PLAYBOOKS` in [`scripts/ci-homelab.sh`](../scripts/ci-homelab.sh).

## Open decisions for later phases

- **Approval.** Today a merge to `main` that changes the platform waits for the `platform` approval. With auto-sync,
  ArgoCD would apply a merged change on its own, without that step. Decide how to keep an approval (manual sync for
  anything touching RBAC, or only auto-sync for low-risk manifests) before turning auto-sync on.
- **This repo's pipeline.** OpenBao's GitHub-login roles were set up for `homelab-V2` (bound to its repository ID).
  The scripts now name `private-homelab`, but `private-homelab` cannot deploy until `scripts/bootstrap-automation.sh` is
  re-run for it on master01 (docs/BOOTSTRAP.md). Until then the playbook is run by hand from master01.
- **Private again?** The repo is public, so ArgoCD needs no credential. If it becomes private, ArgoCD needs a read-only
  deploy key for it, as a Secret created by hand (never in Git), and the source URLs change to SSH.
- **Who writes.** When auto-sync is on for a file, remove its Ansible apply task so ArgoCD is the only writer.
- **Apps.** Moving application deployments from `devops-projects` to GitOps is a separate project.
- **Self-management.** ArgoCD managing its own install (app-of-apps) comes after the above.

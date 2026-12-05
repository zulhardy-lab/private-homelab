# Automation: what happens after you merge

**Reviewing and merging pull requests, and approving the risky steps, are done manually. Everything else is
automatic.** This guide explains how that works, step by step: which pipelines run, what they're allowed to do,
how approvals are enforced, the one-time setup, how to add an app, and what to do when something fails.

New here? Read the [README](../README.md) first: it explains the words used below (runner, OpenBao, namespace...).

## Contents

- [Two repos, one runner](#two-repos-one-runner)
- [What needs an approval, and why](#what-needs-an-approval-and-why)
- [What runs when you merge](#what-runs-when-you-merge)
- [How approvals are enforced](#how-approvals-are-enforced)
- [Tests and scans in this repo](#tests-and-scans-in-this-repo)
- [One-time setup](#one-time-setup)
- [Adding an app](#adding-an-app)
- [Removing an app](#removing-an-app)
- [What the pipelines are allowed to do](#what-the-pipelines-are-allowed-to-do)
- [Troubleshooting](#troubleshooting)

## Two repos, one runner

Two repositories share the homelab. Both use **one runner on master01**, registered to the `zulhardy-lab` organization:

| Repo | Owns | May do on the homelab |
|---|---|---|
| **homelab** (this one) | The VMs, k3s, OpenBao, Ansible, the runner, and **what an app gets** (its namespaces, accounts and permissions) | Anything, after the `platform` approval |
| **[devops-projects](https://github.com/zulhardy-lab/devops-projects)** | The apps: code, Kubernetes files, tests, images, and **which apps exist** (folders under `apps/`) | Onboard its apps (create their namespaces and deploy accounts); deploy them: UAT straight away, PRD after the `prd` approval |

## What needs an approval, and why

| Step | Repo | Approval? | Why |
|---|---|---|---|
| Lint and security scan of a PR | both | No | It can't change anything that's running |
| App tests, image build and scan | devops-projects | No | It can't change anything that's running |
| Deploy to **UAT** | devops-projects | No (environment `uat`) | UAT is for trying changes |
| Deploy to **PRD** | devops-projects | **Manual** (environment `prd`) | It's production |
| Homelab changes (`ansible/`: VMs, k3s, OpenBao, SSH) | homelab | **Manual** (environment `platform`) | It can change anything on the VMs |
| Onboarding an app (namespaces, deploy accounts) | devops-projects | No | It only creates empty `<app>-uat` / `<app>-prd` namespaces and the standard accounts in them, as `app-onboarder`, which an admission policy confines to exactly that |
| What onboarding creates (the template, the shared app RBAC, the admission policy) | homelab | **Manual** (`platform` run) | It decides every app's permissions |

## What runs when you merge

| You merge a change to… | Pipeline | What happens |
|---|---|---|
| `ansible/**`, `dashboard/**`, `cnpg-rebuild/**`, `scripts/ci-homelab.sh`, `scripts/onboard-app.sh`, `scripts/lib/**`, or the workflow file itself | [`homelab.yml`](../.github/workflows/homelab.yml) | 1. Waits for the `platform` approval. 2. Runs `base.yml`, `k3s.yml`, `openbao.yml`, `automation-access.yml`, `monitoring.yml`, `argocd.yml`, `cnpg.yml`, `dashboard.yml` and `keepalived.yml` on the VMs. 3. Applies [`app-platform.yaml`](../ansible/files/k8s/app-platform.yaml) and re-applies the onboarding template to every app already onboarded |
| Anything else here (docs, other scripts) | None after the merge | Only the PR checks ran |

✅ To watch it: 🌐 the repo's **Actions** tab → **homelab** → the newest run. A run that's **Waiting** needs your
approval: **Review deployments** → tick `platform` → **Approve and deploy**.

## How approvals are enforced

An approval is only useful if it can't be skipped. Here it's checked **three times**:

**1. GitHub won't start the job.** A job in environment `prd` or `platform` waits until a required reviewer
approves it.

**2. OpenBao won't hand out the credentials.** Every pipeline run gets a signed ID card from GitHub (an **OIDC
token**). It names the repo (by its ID), the workflow file, the branch, and the environment. The environment is
only on the card once the job has started, i.e. after approval. OpenBao has one login role per kind of job, and
each accepts exactly one repo, one workflow file and one environment:

| OpenBao login role | Accepts jobs from | Environment | Can get, for 10 minutes |
|---|---|---|---|
| `platform` | homelab `homelab.yml` | `platform` | SSH certificates for `automation`; cluster-admin tokens |
| `projects-check` | devops-projects `apps.yml` | none | Which apps are onboarded. Nothing else (used until devops-projects switches to `projects-onboard`) |
| `projects-onboard` | devops-projects `apps.yml` | none | Tokens for `app-onboarder` (create app namespaces and deploy accounts only) |
| `projects-uat` | devops-projects `apps.yml` | `uat` | Tokens for the UAT deploy accounts (`kubernetes/creds/uat-*`) |
| `projects-prd` | devops-projects `apps.yml` | `prd` | Tokens for the PRD deploy accounts (`kubernetes/creds/prd-*`) |

The UAT and PRD deploy tokens come from two OpenBao roles, `uat-deployer` and `prd-deployer`, which only accept
namespaces labelled with their environment (`homelab.zulhardy/env`) and an app. Only `app-onboarder` and admins can
set those labels, and the admission policy makes `app-onboarder` set them to match the namespace's name. So a UAT job
can't get a PRD token, and a new app needs no new OpenBao role.

All roles also require branch `main`, a push or manual run, and audience `openbao-homelab`. So a UAT job can't get
PRD credentials, devops-projects can't get admin credentials, and nothing gets admin credentials without an approved
`platform` job from this repo.

**3. The scripts check the environment's protection.** If the `prd` or `platform` environment has lost its required
reviewers, the scripts refuse to continue (`require_protected_environment` in
[`ci-openbao-login.sh`](../scripts/lib/ci-openbao-login.sh), and its copy in devops-projects).

## Tests and scans in this repo

| Check | When | Fails the pipeline when |
|---|---|---|
| Lint ([`lint.sh`](../scripts/lint.sh)): yamllint, Ansible syntax check, ansible-lint, shellcheck, the dashboard's and cnpg-rebuild's unit tests | Every PR | Any error |
| Repo scan ([`security-scan.sh repo`](../scripts/security-scan.sh)) | Every PR | Any secret; a HIGH or CRITICAL misconfiguration; a CRITICAL vulnerability that has a fix |

App tests (unit tests, integration tests, image scans, smoke tests) run in devops-projects.

Everything HIGH and above is printed in the log, even when it doesn't fail the run. To accept a specific finding
(a false positive, or an accepted risk), add an entry to [`.trivyignore.yaml`](../.trivyignore.yaml) at the repo root, limited to its ID and the files it applies to, with a `statement` saying why, in a pull
request.

All of this is free: GitHub's runners and environments are free for public repos, Trivy is open source, and UAT and
PRD run on the homelab VMs.

## One-time setup

You do this once, by hand. It's what gives the pipelines their powers in the first place.

### Step 1: GitHub settings

🌐 **This repo** → **Settings** → **Environments** → **New environment**:

| Name | Required reviewers | Deployment branches |
|---|---|---|
| `platform` | **Yourself** (your own GitHub account; leave "Prevent self-review" off if you're the only reviewer), admin bypass off | **Selected branches** → `main` |

🌐 **devops-projects** → **Settings** → **Environments**:

| Name | Required reviewers | Deployment branches |
|---|---|---|
| `uat` | None | **Selected branches** → `main` |
| `prd` | **Yourself**, admin bypass off | **Selected branches** → `main` |

⚠️ The names must match exactly: OpenBao checks them. (Older `uat` and `prd` environments in *this* repo aren't used
by anything here any more; deleting them is up to you.)

🌐 In **each** repo: **Settings** → **Rules** → **Rulesets** → `protect-main` → **Require status checks** →
**`lint`** and **`quality`**.

🌐 **Organization** (`zulhardy-lab`) → **Settings** → **Actions** → **Runner groups**: the group with the master01
runner must **allow public repositories**, and only the `homelab` and `devops-projects` repos. See
[BOOTSTRAP.md, Part 9](BOOTSTRAP.md#part-9--install-the-github-runner).

✅ Both repos show their environments, and the runner group lists the two repos.

### Step 2: Run the bootstrap

The bootstrap, [`scripts/bootstrap-automation.sh`](../scripts/bootstrap-automation.sh), sets up OpenBao, the
Kubernetes accounts and the VM access that the pipelines use.

🖥️ **On master01**, as your own admin user (not with `sudo`), in the repo folder:

```bash
cd ~/homelab-V2 && git pull
scripts/bootstrap-automation.sh
```

It asks for your **sudo password** and **2 of your 3 OpenBao recovery keys** (nothing you type is shown), then:

| Step | What it does |
|---|---|
| 0 | `base.yml`: hostnames master01 / k8s01 / k8s02; takes the runner user out of the `docker` group |
| 1 | `openbao.yml`: the auto-unseal key file and the root-only admin socket; restarts OpenBao |
| 2 | Switches OpenBao to **auto-unseal** (skipped if already done). Your 3 keys become **recovery keys** |
| 3 | Creates a **temporary root token** (over the admin socket, from 2 recovery keys) |
| 4 | `k3s.yml`: joins k8s01 and k8s02, fixes the node names, taints master01 so it runs no apps, publishes the cluster's certificate |
| 5 | Kubernetes: the `openbao-broker` and `homelab-platform` (cluster-admin) accounts in namespace `openbao` |
| 6 | OpenBao: the SSH certificate authority, the Kubernetes roles (`homelab-platform`, `app-onboarder`, `uat-deployer`, `prd-deployer`), the policies and the login roles `platform`, `projects-check`, `projects-onboard`, `projects-uat`, `projects-prd`; removes the old `apps-*` roles |
| 7 | `automation-access.yml`: the `automation` user on every VM; sshd trusts certificates signed by OpenBao |
| 8 | Applies [`app-platform.yaml`](../ansible/files/k8s/app-platform.yaml) and re-applies the onboarding template to every app already onboarded |
| 9 | Self-tests (below), and checks both repos' IDs and the GitHub environments |
| 10 | **Revokes the temporary root token** |

Why repo **IDs**? A repo's ID stays the same through renames and transfers, and a new repo with the same name gets a
different one. So OpenBao trusts the repo itself, not just its name. The IDs (`REPO_ID`, `PROJECTS_REPO_ID`) are at
the top of the script.

✅ The self-tests print something like this (with hpa-demo onboarded; with no app onboarded yet, the deployer
lines are skipped):

```
  127.0.0.1        master01: automation can sudo
  192.168.0.112    k8s02: automation can sudo
  192.168.0.111    k8s01: automation can sudo
  hpa-demo-uat deployer          deploy:yes  secrets:no  kube-system:no  prd:no  prd-token:no
  hpa-demo-prd deployer          deploy:yes  secrets:no  kube-system:no  uat:no  uat-token:no
  app-onboarder                  new app:yes  wrong env label:no  kube-guard-uat:no  label kube-system:no  secrets:no
  ...
  zulhardy-lab/homelab-V2             id 1482059163 (expected 1482059163)  OK
  zulhardy-lab/devops-projects     id 1473714389 (expected 1473714389)  OK
  zulhardy-lab/homelab-V2/platform        required reviewers: yes (expected yes)  OK
  zulhardy-lab/devops-projects/uat     required reviewers: no (expected no)  OK
  zulhardy-lab/devops-projects/prd     required reviewers: yes (expected yes)  OK
```

Running it again is safe. **Afterwards, back up the auto-unseal key** ([OPENBAO.md](OPENBAO.md#back-up-the-auto-unseal-key)).

## Adding an app

Nothing to do in this repo. The app goes into **devops-projects** as a folder under `apps/` (its layout and rules:
[its README](https://github.com/zulhardy-lab/devops-projects#add-your-own-project)), in one pull request.

When it's merged, devops-projects' pipeline onboards the app before deploying it. On master01 it gets a 10-minute
`app-onboarder` token from OpenBao and runs this repo's [`onboard-app.sh`](../scripts/onboard-app.sh) (checked out
from this repo's `main`), which creates, from [`app-deployer-rbac.yaml.tmpl`](../ansible/files/k8s/app-deployer-rbac.yaml.tmpl):
- the namespaces `<name>-uat` and `<name>-prd`, labelled with their app and environment;
- a `deployer` account in each, which the pipeline uses to deploy, and a read-only `app-reader` account the app's
  own pods may use. Their permissions are the shared ClusterRoles in
  [`app-platform.yaml`](../ansible/files/k8s/app-platform.yaml), bound inside the namespace only.

No OpenBao role is created: `uat-deployer` / `prd-deployer` find the namespace by its labels. Then the app deploys
to UAT, and to PRD after approval. Running it again is safe.

What `app-onboarder` can do, and why it's safe without an approval:

| It can | It can't |
|---|---|
| Create and update namespaces named `<app>-uat` / `<app>-prd` whose labels match the name | Create or relabel any other namespace (e.g. `kube-system`), or change an app's environment |
| Create the `deployer` and `app-reader` accounts, and the three standard bindings, inside app namespaces | Create Roles, other bindings, Secrets or tokens; touch anything outside app namespaces; delete anything |

RBAC alone can't restrict namespace names or labels, so the ValidatingAdmissionPolicy `homelab-app-onboarder` (in
`app-platform.yaml`) enforces the left column. It carries real weight: devops-projects refuses to onboard if a server
side dry run of a forbidden namespace (`kube-guard-uat`) is not denied, and the bootstrap self-tests check it too.

| Rule | Why |
|---|---|
| `<name>`: lowercase letters, digits and `-`; up to 40 characters; not `default`, `openbao` or `kube-*` | It becomes the namespaces `<name>-uat` and `<name>-prd` (`onboard-app.sh` checks it) |
| Only these object types: Deployment, StatefulSet, Service, ConfigMap, PersistentVolumeClaim, Ingress, HorizontalPodAutoscaler, Job, Secret (create only), and CloudNativePG Cluster (limited by the policy `homelab-app-postgres`, [POSTGRES.md](POSTGRES.md)) | That's what the `deployer` accounts may create. A Secret can be created once but never read back, changed or deleted by the pipeline (`secrets:no` in the self-tests below means it can't read them). Need more? Change `homelab-app-deployer` in `app-platform.yaml` in a PR here |
| Nothing gets deleted by the pipeline | The `deployer` can't delete anything. Removing objects or a whole app is a manual step, on purpose |
| App pods can only **read**, and only if they ask | A pod that sets `serviceAccountName: app-reader` may read its own namespace's pods, autoscalers and pod CPU/memory (e.g. hpa-demo's dashboard). No Secrets, no changes, nothing outside the namespace. Other pods get the default account, which has no permissions |

## Removing an app

**Step 1:** Delete its folder in devops-projects (or add `apps/<name>/deploy.disabled`), in a pull request. That
only stops future onboarding and deploys.

**Step 2:** Delete it from the cluster yourself. This is deliberately manual, because it deletes things.

🖥️ **On master01:**

```bash
kubectl delete namespace <name>-uat <name>-prd
```

There are no per-app OpenBao roles to remove any more. (Apps onboarded before the switch may still have
`kubernetes/roles/uat-<name>` / `prd-<name>`; deleting them needs an admin token, see
[OPENBAO.md](OPENBAO.md#admin-work-needs-recovery-keys).)

## What the pipelines are allowed to do

| Identity | Can do | Only when |
|---|---|---|
| `automation` (SSH, all VMs) | Anything, with sudo | An approved `platform` job from homelab `homelab.yml` on `main`, with a 10-minute certificate |
| `homelab-platform` (Kubernetes) | Anything in the cluster (cluster-admin) | An approved `platform` job, 10-minute token; only used to apply the app platform |
| `app-onboarder` (Kubernetes) | Create app namespaces and their standard deploy accounts (see [Adding an app](#adding-an-app)) | A job from devops-projects `apps.yml` on `main`, 10-minute token |
| `<app>-uat/deployer` | Create and update that app's objects in `<app>-uat` | A `uat` job from devops-projects `apps.yml` on `main`, 10-minute token |
| `<app>-prd/deployer` | Create and update that app's objects in `<app>-prd` | An approved `prd` job from devops-projects `apps.yml` on `main`, 10-minute token |
| `<app>-<env>/app-reader` | Read pods, autoscalers and pod metrics in its own namespace | The app's own pods, if they name it (`serviceAccountName: app-reader`) |

⚠️ **Accepted trade-off: an approved homelab run can change anything** on the VMs and in the cluster. Reviewing the
PR before merging, and the approval, are the controls. Because the runner is shared, a devops-projects job runs on
the same machine as OpenBao, but it still only gets the credentials its OpenBao role allows.

What stays manual, on purpose: reviewing and merging; approvals; the one-time setup above; `runner.yml`; and
**deleting** apps, namespaces, nodes or data.

## Troubleshooting

To find out what went wrong: 🌐 the repo's **Actions** tab → open the run → open the job → read the failed step's log.

| You see | Why | What to do |
|---|---|---|
| The job says **Waiting** | It needs approval (`prd` or `platform`) | Open the run → **Review deployments** → approve |
| A devops-projects job stays **Queued** | The runner group doesn't allow that repo, or public repos | Organization → **Settings** → **Actions** → **Runner groups** (setup step 1) |
| `has no required reviewers. Refusing to continue` | The `prd` or `platform` environment lost its protection | Add the reviewer back (setup step 1) |
| `claim "environment" is missing` / `does not match` | The job ran without its environment, or in the wrong one | Expected if the workflow was edited; environments must match the table above |
| `error validating claims` / `permission denied` when logging in | Not the expected repo, workflow or branch | Renamed a workflow or recreated a repo? Update `WF_PREFIX` or the repo IDs in the bootstrap and run it again |
| `denied request: ValidatingAdmissionPolicy 'homelab-app-onboarder'` (devops-projects) | Onboarding tried to create something the policy doesn't allow: usually a template change here that the policy doesn't know about yet, or a namespace with that name already exists without the app label | Keep `app-deployer-rbac.yaml.tmpl` and the policy in `app-platform.yaml` in step; a clashing namespace is renamed or removed by hand |
| `Admission guard homelab-app-onboarder is not enforcing` (devops-projects) | The policy or its binding is missing | Approve a homelab run (it applies `app-platform.yaml`), or run the bootstrap again |
| `OpenBao is sealed or not running` | OpenBao stopped, or its unseal key file is missing | 🖥️ `sudo systemctl status openbao`; see [OPENBAO.md](OPENBAO.md) |
| `Permission denied (publickey)` in a playbook | That VM doesn't trust the `automation` certificate | Run the bootstrap again (its step 7) |
| `forbidden` during a deploy | The app's files ask for an object type the `deployer` can't create | Change the files, or extend the RBAC template in a PR here |
| `pods ... is forbidden: pod node label selector conflicts` | A file asks for the other environment's node | Remove its `nodeSelector` |
| The security scan failed | A secret, an unsafe setting, or a fixable CRITICAL vulnerability | Fix it. Only if it's a false positive: add it to `.trivyignore.yaml` (its ID, its paths, why) in a PR |

To run a failed job again: open the run → **Re-run jobs**. To start a pipeline by hand: **Actions** → pick the
workflow → **Run workflow** (on `main`).

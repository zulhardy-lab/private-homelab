# homelab-V2

A DevOps homelab: three Debian virtual machines (VMs) at home, set up as a small but realistic platform for building,
testing and deploying apps, the way a company would. It's used to author and test a group capstone project (a web
app with a database, hosted on Microsoft Azure), and to learn and show DevOps skills along the way.

This page explains **what's in the homelab and how it works**, in plain language. Every term is explained the first
time it appears, and there's a word list below. To **build** one yourself, start with
[docs/BOOTSTRAP.md](docs/BOOTSTRAP.md), a step-by-step guide.

## Contents

- [The three repositories](#the-three-repositories)
- [Words you'll see](#words-youll-see)
- [The machines](#the-machines)
- [The big picture](#the-big-picture)
- [How a change reaches the homelab, step by step](#how-a-change-reaches-the-homelab-step-by-step)
- [What each tool does](#what-each-tool-does)
- [How each part is kept safe](#how-each-part-is-kept-safe)
- [Apps that run here](#apps-that-run-here)
- [What's in this repo](#whats-in-this-repo)
- [Guides: rebuild it yourself](#guides-rebuild-it-yourself)
- [Known gaps](#known-gaps)

## The three repositories

| Repository | What it holds |
|---|---|
| **homelab-V2** (this one) | The platform itself: the VMs' setup, Kubernetes, the secrets vault, the pipeline runner, and **which apps are allowed to run** here. It stays at home |
| **[devops-projects](https://github.com/zulhardy-lab/devops-projects)** | Small apps to learn with (e.g. hpa-demo). It tests, builds and deploys them, but can only deploy apps this repo has allowed |
| **The capstone project** | Its own repository (name not decided yet): on GitHub for now, moving to Azure DevOps later, running on temporary Azure resources. Not part of this repo |

**Two steps are always done manually: reviewing and merging pull requests, and approving the risky steps**
(production deploys and infrastructure changes). Everything else runs automatically: tests, security scans, image
builds and UAT deploys.

## Words you'll see

| Word | Meaning |
|---|---|
| **VM** (virtual machine) | A computer simulated in software. Here: master01, k8s01 and k8s02 |
| **Pull request (PR)** | "Here are my changes, please add them to `main`." Checks run on it before it can be merged |
| **Pipeline / workflow** | Automatic steps GitHub runs after an event, e.g. a merge (`.github/workflows/*.yml`) |
| **Runner** | The computer that runs a pipeline's steps. GitHub has its own; this homelab also has one at home, on master01 |
| **Ansible / playbook** | A tool that sets up machines from a written description (a *playbook*), the same way every time |
| **Kubernetes / k3s** | Software that runs apps in containers across several machines and keeps them running. k3s is a small version |
| **Node** | One machine in the Kubernetes cluster |
| **Namespace** | A separate area inside Kubernetes. Each app gets `<app>-uat` and `<app>-prd` |
| **UAT / PRD** | Two environments: UAT (user acceptance testing) for trying changes, PRD (production) for the "real" copy |
| **OpenBao** | A secrets vault. Here it hands pipelines credentials that expire after 10 minutes |
| **OIDC token** | A short-lived ID card GitHub gives each pipeline run, saying which repo, branch and workflow it is |
| **Onboarding** | Allowing an app to run here: giving it namespaces, accounts and vault roles |
| **Trivy** | A scanner that looks for leaked secrets, unsafe settings and known vulnerabilities |
| **Pinned** | Fixed to an exact version and checked by checksum, so nothing changes without you knowing |

## The machines

| Machine | Size | Role |
|---|---|---|
| **master01** (192.168.0.110) | Debian 13.8, 4 GB RAM, 4 vCPU | The "operations" machine: Kubernetes **control plane** (k3s server), the pipeline **runner**, the **OpenBao** vault, **Ansible**. Runs no app pods |
| **k8s01** (192.168.0.111) | Debian 13.8, 2 GB RAM, 4 vCPU | Kubernetes worker: runs **UAT** and **PRD** apps |
| **k8s02** (192.168.0.112) | Debian 13.8, 2 GB RAM, 4 vCPU | Kubernetes worker: runs **UAT** and **PRD** apps |

UAT and PRD are kept apart by namespace and credentials: each app has its own `<app>-uat` and `<app>-prd` namespaces,
and every app runs at least 2 pods, one on each worker. [docs/K3S.md](docs/K3S.md) explains how.

## The big picture

```mermaid
flowchart TB
    subgraph GH["GitHub (cloud)"]
        REPO["Repos: homelab and devops-projects"]
        GHA["GitHub's runners: tests, scans, builds"]
        GHCR["GitHub Container Registry: app images"]
    end
    subgraph O1["master01 - 192.168.0.110"]
        RUN["Runner (user gha-runner)"]
        BAO["OpenBao vault"]
        ANS["Ansible"]
        K3S["k3s control plane"]
    end
    subgraph D1["k8s01 - 192.168.0.111"]
        AGD["UAT app pods"]
    end
    subgraph P1["k8s02 - 192.168.0.112"]
        AGP["PRD app pods"]
    end
    REPO -->|"starts"| GHA
    GHA -->|"publishes tested, scanned images"| GHCR
    RUN -.->|"connects OUT to GitHub only"| REPO
    RUN -->|"logs in with its GitHub ID card"| BAO
    RUN -->|"runs playbooks"| ANS
    ANS -->|"SSH, 10-minute certificate"| AGD
    ANS -->|"SSH, 10-minute certificate"| AGP
    RUN -->|"10-minute Kubernetes token"| K3S
    K3S --- AGD
    K3S --- AGP
    AGD -->|"pull images"| GHCR
    AGP -->|"pull images"| GHCR
```

Three things to notice:

1. **Nothing at home is open to the internet.** The runner connects *out* to GitHub and asks for work; GitHub never
   connects in.
2. **No passwords or keys are stored in the pipelines.** Each run proves who it is with GitHub's ID card, and
   OpenBao gives it credentials that expire after 10 minutes.
3. **Apps are built and checked in the cloud, not at home.** The VMs only download finished, scanned images.

The nodes talk to each other on 6443/tcp (Kubernetes API), 8472/udp (Flannel networking) and 10250/tcp (kubelet).

## How a change reaches the homelab, step by step

```mermaid
flowchart LR
    A["Change on a branch"] --> B["Pull request"]
    B --> C["Checks on GitHub's runners: lint, security scan"]
    C -->|"fail"| A
    C -->|"pass"| D["Review and merge (manual)"]
    D --> E{"What changed?"}
    E -->|"ansible/ and pipeline scripts"| F["Approval: platform (manual)"]
    F --> F2["Ansible playbooks on all VMs"]
    F2 --> F3["App platform: shared app RBAC, onboarder account, admission policy"]
    F3 -.->|"lets devops-projects onboard and deploy its apps"| G["devops-projects pipeline: onboard, UAT, then PRD after approval"]
```

**Step 1: Open a pull request.** You change something on a branch, e.g. a playbook in `ansible/`, and open a PR.

**Step 2: PR checks run** on GitHub's machines ([`pr-checks.yml`](.github/workflows/pr-checks.yml)), never at home:
the files are checked for mistakes (yamllint, Ansible's syntax check and ansible-lint, shellcheck) and Trivy scans
the repo. A summary check, `quality`, must pass before the PR can be merged.

**Step 3: Review and merge (manual).** `main` is protected: you can't push to it directly.

**Step 4: Approve the platform run (manual).** If the merge changed `ansible/` or the pipeline's scripts, the
[`homelab.yml`](.github/workflows/homelab.yml) pipeline starts and **waits** for approval in the `platform`
environment (**Actions** → the run → **Review deployments**).

**Step 5: Apply the change.** After approval, the runner on master01 gets a 10-minute SSH certificate from OpenBao and
runs the playbooks on all three VMs: `base.yml`, `k3s.yml`, `openbao.yml`, `automation-access.yml`, `monitoring.yml`, `dashboard.yml`. Running them
again when nothing changed is safe: they only fix what's different.

**Step 6: Apply the app platform** (same run). With a 10-minute admin token, it applies the rules every app gets
(shared app RBAC, the `app-onboarder` account and the admission policy that confines it), and re-applies them to
the apps already onboarded. Safe to repeat.

**Step 7: The apps onboard and deploy themselves**, from the devops-projects pipeline: a new folder under `apps/`
gets its namespaces and deploy accounts there and then, then deploys to UAT straight away, PRD after its own manual
approval. See [its README](https://github.com/zulhardy-lab/devops-projects#how-a-change-gets-deployed-step-by-step).

| Step | Where it runs | Approval? |
|---|---|---|
| PR checks | GitHub's machines | No |
| Review and merge | GitHub | **Manual** |
| Apply homelab changes (+ app platform) | Runner on master01 | **Manual** (environment `platform`) |
| App tests, builds, onboarding, UAT deploy | devops-projects | No |
| App PRD deploy | devops-projects | **Manual** (environment `prd`) |

**Why it's built this way:**

- **The pipeline's logic lives in [`scripts/`](scripts/)**; the workflow files only call it. Moving to Azure
  Pipelines later means rewriting short YAML files, not the logic.
- **Approvals only where the risk is:** production deploys and infrastructure. Tests, scans, builds, onboarding (empty
  namespaces and deploy accounts, nothing else) and UAT deploys can't break anything that matters, so they don't wait.
- **Approvals are checked twice:** GitHub won't start the job until it's approved, and OpenBao won't hand out PRD or
  admin credentials to a job that isn't in the approved environment.
- **The platform decides what an app gets; the projects repo decides which apps exist.** devops-projects can create
  an app's namespaces and standard deploy accounts, nothing else: it can't change their permissions, create vault
  roles, or touch any other namespace. It never gets an admin credential.
- **One job at a time at home:** there's a single runner, shared by both repos, so their jobs queue.

The full details (who may do what, the one-time setup, troubleshooting) are in [docs/AUTOMATION.md](docs/AUTOMATION.md).

## What each tool does

| Job | Tool | Where | What it does here |
|---|---|---|---|
| **Version control** | GitHub | Cloud | Holds the code. `main` is protected by the `protect-main` ruleset: PR required, checks must pass, no force pushes, no deletion |
| **Continuous integration** | GitHub Actions on GitHub's runners (`ubuntu-24.04`) | Cloud | Checks and scans every PR here. App tests and builds happen in devops-projects |
| **Testing** | Python `unittest`, shell integration tests | GitHub's runners, then the cluster | In devops-projects: unit tests, a test against the built container, and a smoke test after each deploy |
| **Security scanning** | Trivy 0.76.2 (free, open source), pinned by SHA-256 | GitHub's runners | Secrets, unsafe settings (Kubernetes, Ansible) and known vulnerabilities; devops-projects also scans every image before publishing it ([`security-scan.sh`](scripts/security-scan.sh)) |
| **Approvals** | GitHub Environments: `platform` here; `uat`, `prd` in devops-projects | Cloud | `platform` and `prd` jobs wait for a manual approval; `uat` doesn't |
| **Continuous deployment** | GitHub Actions self-hosted runner 2.338.2, registered to the `zulhardy-lab` organization | master01 | One runner for both repos, inside the home network. Connects **out** to GitHub only ([`runner.yml`](ansible/playbooks/runner.yml)) |
| **Configuration management (infrastructure as code)** | Ansible, from Debian's packages | master01 → all VMs | Installs and configures everything on the VMs, the same way every time ([`ansible/`](ansible/)) |
| **Container orchestration** | k3s v1.37.2+k3s1 | master01 = control plane, k8s01 / k8s02 = workers | Runs the app pods and restarts failed ones; keeps UAT and PRD apart by namespace and runs at least 2 pods per app, and apps can spread them over the workers ([K3S.md](docs/K3S.md)) |
| **Web traffic in** | Traefik + Klipper-lb (come with k3s); keepalived floating IPs `192.168.0.120` (UAT) and `.121` (PRD) | All VMs, ports 80/443; the floating IPs on whichever worker is healthy | Receives web requests and sends each to the right app by its address. The floating IPs move to another worker within seconds if theirs goes down ([FLOATING-IPS.md](docs/FLOATING-IPS.md)) |
| **Load balancing** | Kubernetes Service | Cluster | Spreads requests across all of an app's ready pods |
| **Autoscaling** | metrics-server (comes with k3s) + HorizontalPodAutoscaler | Cluster | Measures pod CPU and adds or removes pods to stay near a target |
| **Service discovery** | CoreDNS (comes with k3s) | Cluster | Lets pods find each other by name, e.g. `http://hpa-demo.hpa-demo-uat.svc` |
| **Image registry** | GitHub Container Registry (GHCR) | Cloud | Stores the built images; the cluster downloads them from here |
| **Secrets vault** | OpenBao 2.7.3 | master01, `127.0.0.1:8200` only | Checks each pipeline job's GitHub ID card, then hands out 10-minute SSH certificates and Kubernetes tokens. Unlocks itself after a restart ([OPENBAO.md](docs/OPENBAO.md)) |
| **Pipeline access to the VMs** | OpenSSH certificates + the `automation` user | All VMs | The pipeline logs in as `automation` only with a 10-minute certificate from OpenBao. No keys or passwords stored ([`automation-access.yml`](ansible/playbooks/automation-access.yml)) |
| **Secret and supply-chain safety** | GitHub secret scanning + push protection; pinning | Cloud + repo | Blocks pushes that contain secrets. The runner, k3s, Trivy and OpenBao are checked by SHA-256, base images by digest, Actions by commit SHA |
| **Monitoring** | `kubectl top` (metrics-server); Prometheus 3.16.0, node_exporter 1.13.1, kube-state-metrics 2.20.0 | Cluster; VMs | Live figures per node and pod, and 15 days of CPU, memory and disk history per VM ([MONITORING.md](docs/MONITORING.md)). No alerts yet |
| **GitOps (observe only)** | ArgoCD 3.6.4 | Cluster, namespace `argocd` | Shows whether `kube-state-metrics` and `descheduler` in the cluster match Git. Manual sync only: it changes nothing by itself, and Ansible and the pipeline still deploy everything ([ARGOCD.md](docs/ARGOCD.md)) |
| **App databases** | CloudNativePG 1.30.2 (PostgreSQL operator) | Cluster, namespace `cnpg-system` | Runs the PostgreSQL databases apps declare, with a standby on another worker that takes over if the primary's worker goes down; a copy lost with its worker is rebuilt on a free worker after 10 minutes. What an app may ask for is limited by an admission policy ([POSTGRES.md](docs/POSTGRES.md)) |
| **Dashboard** | This repo's [`dashboard/`](dashboard/README.md) (Python standard library) | master01, `192.168.0.110:8080` | One page with the VMs, pods, apps, pipeline runs and a network diagram. No login |

**Docker isn't installed on the VMs.** Images are built and tested on GitHub's runners, and k3s has its own
container runtime (containerd). Removing Docker also removed the runner's `docker` group membership, which was
effectively root access.

## How each part is kept safe

| Part | How |
|---|---|
| **Code** | Every change goes through a PR; the `quality` check must pass; merging is always done manually |
| **Pipelines** | PR checks never run at home; outsiders' PRs need approval before anything runs; each run gets only the permissions it needs. OpenBao trusts only `homelab.yml` on `main` of this repo (admin) and `apps.yml` on `main` of devops-projects (deploy only), each checked by the repo's ID, and gives PRD or admin credentials only to approved jobs |
| **Apps** | Every app under devops-projects' `apps/` onboards itself, as `app-onboarder`: it can only create `<app>-uat` / `<app>-prd` namespaces and the standard deploy accounts inside them (RBAC plus an admission policy; no deletes, no Secrets, no Roles). What an app gets is decided here, behind the `platform` approval |
| **Runner** | Runs as the ordinary user `gha-runner`, not root and not in the `docker` group; only used after a merge; only the homelab and devops-projects repos can use it |
| **VMs** | The pipeline's `automation` user only accepts 10-minute certificates signed by OpenBao. Your admin account's `sudo` still asks for a password |
| **Kubernetes** | The admin credential stays on master01 (readable only by your admin user). Each app has its own deploy account per environment: one namespace only, can create Secrets but never read or change them, no deleting. UAT can't touch PRD. App pods run as non-root with read-only file systems |
| **Secrets** | OpenBao only listens on master01 itself, over TLS. No admin token is kept; the recovery keys and the unseal key backup are yours to keep safe |
| **Supply chain** | No `latest` tags anywhere; every download checked by checksum or digest; no "download and run" install scripts |
| ⚠️ **Accepted trade-off** | **An approved homelab run can change anything** on the VMs and in the cluster. Reviewing the PR, and the approval, are the controls |

An AI assistant helps write code here, under the rules in [AGENTS.md](AGENTS.md). It can only propose changes as
pull requests, holds no passwords, keys or tokens, and doesn't run commands on the VMs.

**Emergency stop:** on master01, `sudo systemctl stop 'actions.runner.*'` stops all pipeline jobs, and
`sudo systemctl stop openbao` stops all pipeline credentials.

## Apps that run here

The apps themselves live in **[devops-projects](https://github.com/zulhardy-lab/devops-projects)**, and that repo
decides which apps exist. This repo decides **what an app gets**: its namespaces, accounts and permissions
([`app-deployer-rbac.yaml.tmpl`](ansible/files/k8s/app-deployer-rbac.yaml.tmpl),
[`app-platform.yaml`](ansible/files/k8s/app-platform.yaml)). Right now there's **hpa-demo**, a load-balancing and
autoscaling demo with a live dashboard.

Adding an app is one pull request, in devops-projects: see [Adding an app](docs/AUTOMATION.md#adding-an-app).

## What's in this repo

```
ansible/              Ansible settings, the machine lists (inventories) and the playbooks
dashboard/            Web dashboard for the homelab, served from master01 (see its README)
scripts/              What the pipelines actually do: lint, scan, apply the playbooks, onboard apps, the bootstrap
.github/workflows/    Short pipeline files that call the scripts
docs/BOOTSTRAP.md     Step-by-step guide: build the homelab from nothing
docs/K3S.md           The Kubernetes cluster and how UAT and PRD are kept apart
docs/OPENBAO.md       The secrets vault and how pipelines log in
docs/MONITORING.md    Metrics: Prometheus and what feeds it
docs/AUTOMATION.md    The pipelines, approvals, the one-time bootstrap, adding an app
docs/changelog/       Change history: changelog.md (what changed) and bugfixes.md (bugs: cause, fix, risk, open issues)
AGENTS.md             Rules for the AI assistant working in this repo
```

## Guides: rebuild it yourself

Follow them in this order:

1. [docs/BOOTSTRAP.md](docs/BOOTSTRAP.md): from nothing to three working VMs, GitHub settings and the runner
2. [docs/K3S.md](docs/K3S.md): the Kubernetes cluster
3. [docs/OPENBAO.md](docs/OPENBAO.md): the secrets vault
4. [docs/AUTOMATION.md](docs/AUTOMATION.md): GitHub environments and the one-time bootstrap

Want something smaller first? [homelab-lite](https://github.com/zulhardy-lab/homelab-lite) is a two-VM version for
laptops, with Docker instead of Kubernetes.

## Planned

| What | Why |
|---|---|
| LitmusChaos (pinned 3.33.0) | Chaos experiments, e.g. killing pods to show Kubernetes healing itself |
| Monitoring dashboards (e.g. Prometheus + Grafana) | History and alerts, not only live numbers |

## Known gaps

- `runner.yml` isn't run by the pipeline: it would restart the runner in the middle of its own job, and it needs a
  fresh registration token. Runner updates are done by hand (rarely).
- Deleting an app's folder in devops-projects doesn't remove it from the cluster. Removing running apps is a manual
  step, on purpose (nothing automated can delete).
- Onboarding has no approval: any merge to devops-projects' `main` can create app namespaces (empty, confined by the
  admission policy, no quota on how many). Deploying to PRD still needs the `prd` approval.
- [Unverified] Limiting the runner group to specific workflows may not be available on GitHub's free organization
  plan. OpenBao's per-repo, per-workflow login roles are the control in place instead.
- UAT and PRD share one cluster (one control plane, one Traefik). Separate clusters would isolate them more, but need
  more RAM. The capstone's Azure setup can use separate resources per environment.
- UAT and PRD pods can share a node, so a noisy UAT pod can starve a PRD pod on the same worker. Resource requests and
  limits in the app manifests, reviewed in pull requests, are the control for that.

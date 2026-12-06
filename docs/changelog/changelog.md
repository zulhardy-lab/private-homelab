# Changelog

## Unreleased

### Fixed

- `network.yml` now runs `tailscale set --netfilter-mode=off` on every VM (and the join command in `docs/TAILSCALE.md` has the
  flag). **Why:** Tailscale's own nftables rules (`ts-input`, `ts-forward`, `ts-postrouting`) use arithmetic on the packet
  mark, which the `iptables-save` bundled with k3s cannot read, so k3s's NetworkPolicy sync aborted every pass and the
  ArgoCD pods were refused across nodes (recorded in `bugfixes.md`). **Behavior:** Tailscale adds no firewall rules;
  the NetworkPolicy rules update again. **Constraints:** needs `network.yml` run by hand on each VM, then a `k3s-agent` (`k3s` on
  master01) restart; Tailscale subnet routing and exit nodes would not work with it, and nothing here uses them.
- ArgoCD apps projects `apps-uat` and `apps-prd` now also allow `ReplicaSet` and `Pod`. **Why:** a project hides the live
  objects it does not allow, so an app showed no Pods and no running image, and Image Updater skipped it (recorded in
  `bugfixes.md`). **Behavior:** the app tree shows its Pods; Image Updater commits new tags. **Constraints:** a chart still
  cannot deploy either kind (`chart-check.sh`); the check requires exactly the deployer kinds plus these two. After the apply,
  hard-refresh the app once.

### Added

- ArgoCD Phase 2, apps: the AppProjects `apps-uat` and `apps-prd`, the ApplicationSet `apps`, two `ImageUpdater` resources and the account
  `approver` (`argocd-apps.yaml`, `argocd-image-updater-apps.yaml`, `argocd.yaml`). **Why:** apps from `devops-projects` can
  opt in (`apps/<app>/argocd.yaml`) to be deployed by ArgoCD while the others keep the push pipeline (design:
  `docs/superpowers/specs/2026-12-06-argocd-coexisting-deploy-design.md`). **Behavior:** nothing is switched on: no app has
  opted in, so no Application is created. After an opt-in, UAT syncs by itself and PRD waits for a person to press Sync
  as `approver`; Image Updater writes new image tags to the new repo `devops-projects-env` (a separate repository, because
  ArgoCD refuses a chart and its values from two revisions of one). Automated UAT never prunes, no finalizer is used, and the
  `approver` must not tick Prune, Force or Replace on a PRD sync (`docs/ARGOCD.md`). **Constraints:** the projects allow exactly the app deployer role's kinds, in `*-uat` (`apps-uat`) or `*-prd`
  (`apps-prd`) only, and never a Secret; the `approver` can view apps and Sync PRD only, no API key; needs the platform approval and, by hand, the
  GitHub App Secret `argocd/git-creds` and the `approver` password. Checked by `check-argocd-apps.py` and
  `check-argocd-rbac.py` in `lint.sh`. Docs: `docs/ARGOCD.md`, "Phase 2: apps".

- ArgoCD Image Updater v1.5.1, installed by `argocd.yml` (`ansible/files/k8s/argocd-image-updater.yaml`). **Why:** first
  piece of deploying apps from `devops-projects` with ArgoCD (plan: `docs/superpowers/plans/2026-12-06-argocd-apps.md`):
  it will write the new image tag of an opted-in app to Git. **Behavior:** idle. No `ImageUpdater` resource exists, so it
  watches nothing and writes nothing, and no app is affected. One pod in `argocd` (requests 20m / 48Mi, memory limit
  128Mi, image pinned by digest, one replica). **Constraints:** upstream's ClusterRoles, NetworkPolicies and metrics
  Service are removed (no cluster-wide role); its Role can read Secrets and ConfigMaps in `argocd` and edit Applications
  there, as upstream designs it. Needs the `platform` approval. `scripts/lib/check-argocd-image-updater.py` (run by
  `lint.sh`) keeps the limits. The GitHub App (the organisation turns deploy keys off), branches and ruleset it will use are created by the owner in a later step.

- Floating IPs for web traffic: keepalived on k8s01–k8s03 (`keepalived.yml`, run by `homelab.yml` last) holds
  `192.168.0.120` (UAT) and `192.168.0.121` (PRD) on a healthy worker. **Why:** apps were reached at a worker's own
  IP (UAT k8s01, PRD k8s02), so shutting that worker down made the app unreachable although its pods and database
  had moved. **Behavior:** unicast VRRP between the workers, a health check that Traefik answers on the worker,
  failover in about 3 s for a worker that is off (6 s if only Traefik fails), nopreempt. The firewall template now lets VRRP (protocol 112) in from the cluster nodes
  on the workers. **Constraints:** run `network.yml` by hand on the workers before approving the apply
  (`keepalived.yml` stops otherwise); devops-projects' `envs.sh` switches to the new addresses after this is
  applied and checked. Docs: `docs/FLOATING-IPS.md`.

- `cnpg-rebuild`: a CronJob in `cnpg-system` (every minute) that rebuilds a CloudNativePG copy lost with its worker.
  **Why:** CloudNativePG waits for a lost worker to come back before it replaces that copy, so after a worker loss
  an app database ran on one copy until then. **Behavior:** when a copy's worker has been NotReady for 10 minutes
  (`REBUILD_AFTER_SECONDS`), it deletes that copy's PVCs and force-deletes its stuck pod; the operator then clones a
  new copy onto the free worker. Never the primary, never during a failover, only with a Ready primary and a free
  worker, at most one per Cluster per run. **Constraints:** ClusterRole `homelab-cnpg-rebuild` (read nodes/Clusters,
  read/delete pods and PVCs); admission policy `homelab-cnpg-rebuild` limits its deletes to CloudNativePG objects in
  app namespaces. A shutdown longer than 10 minutes also rebuilds (suspend the CronJob for long maintenance).
  Script `cnpg-rebuild/rebuild.py` (standard library), 18 unit tests run by `lint.sh`. Docs: `docs/POSTGRES.md`.

- CloudNativePG 1.30.2, the PostgreSQL operator, in namespace `cnpg-system` (`ansible/files/k8s/cnpg.yaml`, applied by
  the new playbook `cnpg.yml`, which `homelab.yml` runs after `argocd.yml`). **Why:** devops-projects' `linux-quiz`
  went down when the worker holding its single PostgreSQL pod was shut down; a `local-path` volume can't move, so
  the database needs a standby on another worker that takes over by itself. **Behavior:** app deployers may create
  and change `clusters.postgresql.cnpg.io` in their namespace (no delete); the new ValidatingAdmissionPolicy
  `homelab-app-postgres` refuses superuser access, SQL run as the superuser, data copied in or out, pg_hba/pg_ident/
  ldap/shared_preload_libraries and managed roles/Services. **Constraints:** no backups yet (`backup` and `plugins`
  are refused until there is object storage). Upstream manifest unchanged except the operator image pinned by digest.
  Docs: `docs/POSTGRES.md`.

- The app `deployer` accounts (ClusterRole `homelab-app-deployer`) may **create** Secrets in their own namespace.
  **Why:** devops-projects' `linux-quiz` needs a database password that exists only in the cluster; its deploy script
  will generate it and create the Secret `linux-quiz-db` once. **Behavior:** create only: no get/list/watch, so the
  pipeline still can't read any Secret (the bootstrap self-test's `secrets:no` is unchanged), and no
  update/patch/delete. Trivy's KSV-0041 is accepted for `app-platform.yaml` in `.trivyignore.yaml`.
  **Constraints:** takes effect when `app-platform.yaml` is next applied by `homelab.yml`; the onboarder and its
  admission policy are unchanged.

### Fixed

- `docs/POSTGRES.md` no longer says the rebuilt database copy is the next number (`-3`): it can come back under the
  lost copy's name (seen in UAT as `linux-quiz-pg-1` on k8s02). It now says a new copy comes up about 10 minutes
  after the worker went down.

- `cnpg-rebuild` never rebuilt a lost copy when its own job pod had been on the worker that went down: the pod
  stayed `Terminating`, its Job never finished, and `concurrencyPolicy: Forbid` held back every later run. The job
  now runs on master01 only (`files/k8s/cnpg-rebuild.yaml`); `docs/POSTGRES.md` says how to clear a stuck run.
- `docs/POSTGRES.md`: the policy check used a `<app>` placeholder, which the shell reads as a redirect
  (`-bash: app: No such file or directory`). It now sets `app=linux-quiz` first and shows the real denial message
  (checked on the cluster 2026-12-05).

- `AGENTS.md` named the UAT login role `projects-dev`; it is `projects-uat` (environment `uat`), as
  `scripts/bootstrap-automation.sh` creates it and `docs/OPENBAO.md` describes it. Documentation only: no role or
  pipeline changed (`bugfixes.md`).
- `network.yml --check` no longer fails on a VM that has no Tailscale yet: the unpack, the service starts and the
  handlers and the command links are skipped in check mode (`bugfixes.md`). A real run is unchanged.
- The host firewall now always allows `k8s03` (192.168.0.113), the worker added by hand, on the cluster ports (6443,
  10250, 8472) and node-to-node SSH, through the new `firewall_extra_node_ips` in `group_vars/all.yml`. **Problem:**
  the allowed-node list came only from the inventory in use, and the pipeline's `automation.ini` does not list `k8s03`,
  so applying `network.yml` with it would have cut `k8s03` off from the API. **Behavior:** addresses are merged with
  the inventory's and listed once; nothing else changes. Apply `network.yml` to `k8s03` itself by hand with your local
  inventory.

### Changed

- `k8s03` (192.168.0.113, the worker added by hand) is now in `hosts.ini` and `automation.ini`, in `k3s_agent`, and in
  the bootstrap's SSH self-test and old-node check. **Why:** the pipeline's inventory listed three VMs, so each run of
  `monitoring.yml` dropped `k8s03` from Prometheus and then failed its wait (Prometheus still counted the removed
  node's last reading as up for 5 minutes), and `network.yml` could not see the node. **Behavior:** every pipeline
  playbook now also runs on `k8s03` over SSH as `automation` (certificate from OpenBao). **Constraints:** `k8s03` needs
  the `automation` user and SSH trust first: run `automation-access.yml` against it by hand before the next pipeline
  run, or that run fails with `k8s03: unreachable`. `docs/AddNodeManual.md` says which repo does what. `dashboard/README.md` and `docs/AddNodeManual.md` now say the
  dashboard follows the cluster's nodes (the old text said `server.py` lists them by name; it no longer does).
- Dashboard follows the cluster: VMs are no longer a fixed list of three. They are whatever Prometheus scrapes plus the
  nodes the cluster reports, so a worker added to or removed from the inventory appears or disappears in the VM cards,
  totals, graph, pods-per-node list, legend, network diagram (workers stack three to a column) and topology within one
  refresh. New workers get a colour that stays with them. **Constraint:** CPU, RAM and disk need the node's
  `node_exporter` scraped (re-run `monitoring.yml` after adding it to the inventory).
- Dashboard clock defaults to 12-hour format (the 12H/24H switch is unchanged).
- Dashboard remembers the open tab across a refresh (`#net`, `#topo` in the address).
- Dashboard network diagram labels are smaller (like the legend).
- Pods on a node that stops answering now move after **30 seconds** instead of Kubernetes' 300 (`k3s.yml` sets the
  API server's `default-not-ready-toleration-seconds` and `default-unreachable-toleration-seconds` from
  `node_failure_toleration_seconds` in `group_vars/all.yml`). **Why:** a homelab does not need to wait 5 minutes for
  a failover (seen when k8s02 was shut down). **Behavior:** with node detection (about 40 s) pods are back in about
  70 s; it is added to pods when they are created, so existing pods keep 300 s until restarted. **Constraints:**
  restarts k3s on master01 once when applied; a short wait can move pods during a brief network outage. Documented in
  `docs/K3S.md`, "When a node goes down".
- App pod rule relaxed: each app needs a minimum of 2 pods, no longer "one on each node". Spreading across workers
  is optional and set in the app's manifests. Updated `AGENTS.md`, `README.md`, `docs/K3S.md` and the `k3s.yml` header.
- kube-state-metrics now runs **2 replicas**, one per worker (`kube-state-metrics.yaml`, `topologySpreadConstraints`).
  **Why:** with one replica, shutting down the worker it ran on stopped all cluster figures (the dashboard showed "No
  cluster data") until the pod was recreated. **Behavior:** the replicas are not sharded, both serve the same data and
  Prometheus reaches either through the fixed Service address; if one worker goes down the Service stops using its
  replica once Kubernetes marks the pod not ready (about 40 s), without waiting for a new pod. **Constraints:** about
  32 Mi more memory per replica; one more pod on a worker.

### Added

- **Cloudflare Tunnel connector** (`ansible/files/k8s/cloudflared.yaml`, `ansible/playbooks/cloudflared.yml`,
  `docs/CLOUDFLARE-TUNNEL.md`). **Purpose:** show an app (first: `dreadnought` PRD) to people outside the home with no
  router port open. **Behavior:** namespace `cloudflared`, 2 replicas on different workers (v2026.12.0, image pinned by
  digest, non-root, read-only filesystem, no Kubernetes token), a PodDisruptionBudget, and a NetworkPolicy limiting
  the pods to DNS, the dreadnought pods and Cloudflare. The tunnel token is a Secret created by hand, never in the
  repo; the public hostname and the Cloudflare Access policy are set in the Cloudflare dashboard. **Constraints:** the
  playbook is run by hand and is not in the pipeline; ArgoCD does not manage it (its `platform` project is
  `kube-system` only). Applied and verified on 2026-12-04 with `dreadnought` (PRD): Healthy, 2 replicas on two workers, the game loads through
  Cloudflare; the NetworkPolicy's blocking was not tested. The doc follows Cloudflare's current screens (add the route
  after the connector runs).
- ArgoCD v3.6.4 in the cluster (`ansible/playbooks/argocd.yml`, `ansible/files/k8s/argocd.yaml`,
  `ansible/files/k8s/argocd-platform.yaml`, `docs/ARGOCD.md`), phase 1 of learning GitOps. **Purpose:** see in a UI
  whether the cluster matches Git, and learn Applications, ApplicationSets and drift detection before any
  automation. **Behavior:** installed into namespace `argocd` by the pipeline (after the `platform` approval); an
  ApplicationSet creates two Applications, `kube-state-metrics` and `descheduler`, that track `main` with **manual
  sync only**; the UI is at `http://argocd.192.168.0.111.nip.io`; it reads this public repository over HTTPS, so it needs no credential. Ansible still applies both files, so nothing that
  runs changes unless someone presses Sync. **Constraints:** OpenBao, `app-platform.yaml` and the RBAC bootstrap files
  are not managed by ArgoCD; no auto-sync, self-heal, app-of-apps or app deployments yet; the `platform` project limits
  Applications to this repo and `kube-system`; Applications have no deletion finalizer, so removing ArgoCD leaves the
  workloads in place; server and repo-server run 2 replicas, the controller and Redis 1; Dex and notifications are
  left out; images pinned by digest; Trivy findings on the vendored manifest are accepted per ID in
  `.trivyignore.yaml`. When auto-sync is added, a merge to `main` will no longer wait for the `platform` approval for
  those files (see `docs/ARGOCD.md`, "Open decisions"). Not yet verified on the homelab.
- **Host firewall and Tailscale** (`ansible/playbooks/network.yml`, `docs/TAILSCALE.md`). Every VM now drops inbound
  traffic unless it is on the list: cluster ports (6443, 10250, 8472) between the three VMs only, node_exporter from
  master01 only, SSH, web traffic and the dashboard from the home network, everything from the tailnet and from the
  node's own pods. **Purpose:** the home network has no VLANs, so anything on it (a TV, a guest) could reach the
  Kubernetes API and the kubelets. Tailscale (pinned static release, checksum verified) gives private access from
  anywhere with no router port open. **Behavior:** nftables, in its own table, INPUT hook only, so k3s, Flannel and
  Tailscale keep their rules and Traefik's 80/443 are unchanged; the rules are validated with `nft -c` before they
  replace `/etc/nftables.conf`; `tailscaled` is installed and started but not joined (the login is yours, one command
  per VM). **Constraints:** SSH stays open to the home network until `firewall_ssh_from_lan` is set to `false`;
  Traefik is still reachable from the whole home network, and there are no NetworkPolicies yet (both are follow-ups).
  Apply one VM at a time, workers first, with a console open.
  `docs/AddNodeManual.md` now runs `network.yml` before `k3s.yml`, because the rules list the inventory's VMs only.
- `docs/AddNodeManual.md`: how a user adds an **extra worker by hand** (local inventory edit, trusting its SSH host
  key, key copy, installing Python, `base.yml` + `k3s.yml`, optional monitoring), what the pipeline will and won't do
  for it, why existing apps don't move to it, and troubleshooting. Documentation only: the repository stays
  master01 + k8s01 + k8s02 and the inventory, dashboard and README are unchanged. Steps 1 to 6 were done on the
  homelab; removing a node is marked unverified.
- Descheduler (`ansible/files/k8s/descheduler.yaml`, applied by `k3s.yml`): a CronJob in `kube-system`, every 5
  minutes, that evicts a pod whose `DoNotSchedule` spread constraint is no longer met, so the scheduler re-places it
  on the other worker. **Purpose:** apps drifted to one worker after a host restart and a rollout, and nothing moved
  them back (`bugfixes.md`). **Behavior:** only the `RemovePodsViolatingTopologySpreadConstraint` plugin; at most 1
  eviction per namespace per run, only if the pod fits elsewhere; `kube-system` skipped; PodDisruptionBudgets
  respected. **Constraints:** v0.37.0, image pinned by digest; RBAC trimmed from upstream (no metrics, Secrets or
  Leases); verified on the homelab on 2026-12-04 (clean run, and one eviction of a deliberately unbalanced
  `dreadnought-uat` that re-placed on the other worker). Apps without a spread constraint (such as `profile-page`) are not touched.
- Dashboard **Topology** view: home network, Traefik, applications and pods grouped by node, from kube-state-metrics
  (no new permissions). Pods, applications and nodes appear and disappear as the cluster changes, with a list of
  changes since the page was opened. `/api/state` gained `topology`.
- The dashboard tests check that `app.js` has no syntax errors (when Node.js is installed).
- Dashboard graph: CPU, memory and disk tabs, a Live view (last minute, every 5 seconds) and 15, 30 and 60 minute
  ranges (`/api/graph`). It replaces the CPU-only last-60-minutes graph and the memory bars under it.
- The PR checks run the dashboard's unit tests (`scripts/lint.sh`, check `lint`).
- Dashboard with live data on ops01 (`dashboard/server.py`, `ansible/playbooks/dashboard.yml`):
  `http://192.168.0.102:8080`, no login. A standard-library Python service reads Prometheus and GitHub's public
  pipeline runs; anything it can't read shows as unknown. The homelab pipeline runs the playbook
  (`scripts/ci-homelab.sh`), and `dashboard/**` changes now start the pipeline (`homelab.yml`).
- Monitoring, cluster and status data (`monitoring.yml`): kube-state-metrics 2.20.0 in `kube-system` (list/watch on
  nodes, pods, deployments, autoscalers and Ingresses only; fixed ClusterIP `10.43.0.200`; image pinned by digest),
  and a `homelab-status` timer on ops01 that records whether OpenBao is sealed and the runner service is up. Prometheus
  collects both.
- Monitoring (`ansible/playbooks/monitoring.yml`, `docs/MONITORING.md`): node_exporter 1.13.1 on every VM (its LAN
  address, port 9100, no login) and Prometheus 3.16.0 on ops01 (`127.0.0.1:9090` only; 15 days, 4 GB cap), as systemd
  services with pinned checksums. The homelab pipeline now runs this playbook (`scripts/ci-homelab.sh`). The one-time
  bootstrap doesn't: on a rebuilt homelab it is installed by the next pipeline run.
- Homelab dashboard, first version (`dashboard/`): a static page with VM totals, per-VM CPU, memory and disk, a usage
  heatmap, pods per node, a pod list, application links, a pipeline feed, alerts and an interactive 2D/3D network
  diagram. **Sample data only**: not connected to anything, not installed on a VM and not deployed by a pipeline.
  Plain HTML, CSS and JavaScript with bundled fonts (SIL Open Font License); a Content-Security-Policy blocks remote
  loads. Local tests: `python3 -m unittest discover -s dashboard/tests` (not run by the PR checks).
- Self-service app onboarding: a folder under devops-projects' `apps/` is enough to onboard an app, without a change
  here and without an admin credential. New `ansible/files/k8s/app-platform.yaml` (applied by the homelab pipeline
  and the bootstrap): the shared ClusterRoles `homelab-app-deployer`, `homelab-app-reader` and
  `homelab-openbao-mint-deployer-token`; the `app-onboarder` account (namespace `openbao`), which may only create
  app namespaces, the `deployer` / `app-reader` accounts and the three standard RoleBindings (via `bind`, no Role
  creation, no deletes, no Secrets); and the ValidatingAdmissionPolicy `homelab-app-onboarder`, which confines it to
  `<app>-dev` / `<app>-prd` namespaces whose labels and node pin match their name.
- OpenBao (`scripts/bootstrap-automation.sh`): Kubernetes roles `app-onboarder`, `dev-deployer` and `prd-deployer`
  (the last two select namespaces by `homelab.zulhardy/env` + `homelab.zulhardy/app` labels instead of one role per
  app), policy and GitHub login role `projects-onboard` (devops-projects `apps.yml`, no environment). The broker may
  now `get` namespaces, to evaluate the label selector.
- Bootstrap self-tests: a DEV deployer role can't mint a PRD token (and the reverse); `app-onboarder` can create a
  valid app namespace but not a mislabelled one, `kube-guard-dev`, a label on `kube-system` or a Secret (server-side
  dry runs).
- `scripts/lib/app-platform.sh`: `apply_app_platform` and `onboarded_apps`, shared by the pipeline and the bootstrap.
- Trivy now scans the deployer's rules (they moved from the `.tmpl` file into `app-platform.yaml`) and flags
  KSV-0056 (create/patch Services and Ingresses). Accepted in the new `.trivyignore.yaml`, for that ID in
  `app-platform.yaml` only (Trivy doesn't honour inline `trivy:ignore` comments in Kubernetes YAML): apps need their
  own Service and Ingress, only inside their namespace, with no Endpoints, EndpointSlices, NetworkPolicies or
  deletes. The permissions themselves are unchanged. `scripts/security-scan.sh` reads `.trivyignore.yaml` (scoped by
  ID and path) in preference to a plain `.trivyignore`.

- `docs/OPENBAO.md`, "Leftover root token": how to revoke a temporary root token that the bootstrap couldn't
  revoke, by its accessor, without putting recovery keys on a command line.

### Changed

- **Ported to the V2 layout: Debian 13.8 and master01 / k8s01 / k8s02.** Hosts are `master01` (192.168.0.110, control
  plane, runner, OpenBao, Ansible), `k8s01` (192.168.0.111) and `k8s02` (192.168.0.112), replacing ops01 / dev01 /
  prd01 on Ubuntu 26.04. `base.yml` now requires Debian 13 and installs `sudo`, `curl`, `acl` and friends; Ansible and
  the bootstrap use the normal `sudo` (the `sudo.ws` workaround is gone). Runner name `master01`, labels
  `homelab,master`. The repo is `zulhardy-lab/homelab-V2` (ID 1482059163) in the bootstrap, login helper and dashboard.
- **UAT and PRD both run on both workers.** The `dev` environment is now `uat`: namespaces `<app>-uat` / `<app>-prd`,
  OpenBao roles `uat-deployer` / `prd-deployer`, login role and policy `projects-uat`, GitHub environment `uat` in
  devops-projects (rename it there too). The node `env` labels, the namespace node-selector annotation and the
  `PodNodeSelector` admission plugin are gone; the admission policy now rejects a node-selector annotation. master01 is
  tainted `control-plane:NoSchedule` so it runs no apps. Every app is expected to run at least 2 pods, one per worker.
- BOOTSTRAP.md: new step 5.3b installs `python3` on the workers before the first Ansible run (minimal Debian has none).
- Dashboard: hosts, IPs, `uat` naming and the repo name follow the new layout; tests updated.
- Larger text, hexagons and spacing in the Topology view.
- The dashboard's tabs are now called Dashboard, Network Diagram and Topology.
- The network diagram draws every app pod on dev01 and prd01 (it showed at most three): seven squares per VM, then
  a "+N" count whose hover text names the rest. The legend explains the squares.
- The dashboard network diagram's boxes and text are larger, and the diagram scales to fill its space.
- The dashboard network diagram's links now end at the edges of the boxes, so they no longer cross box labels.
- Prometheus reads node_exporter every 5 seconds instead of every 15, for the live graph: more data on disk (the
  4 GB cap still applies).
- `ansible/files/k8s/app-deployer-rbac.yaml.tmpl`: now also holds the app Namespace (labels and node-selector in one
  object, so onboarding is a single apply), and its RoleBindings point at the shared ClusterRoles instead of
  per-namespace Roles (same permissions). Placeholders are `__APP__` / `__ENV__`.
- `scripts/onboard-app.sh`: one `kubectl apply` per environment; it no longer writes OpenBao roles, so it can run as
  `app-onboarder` (from devops-projects) as well as with an admin token.
- `scripts/ci-homelab.sh` step 4 and bootstrap step 8: apply `app-platform.yaml`, move existing app namespaces off
  their old per-namespace Roles (one-time; a RoleBinding's roleRef can't be changed, so those bindings are recreated),
  then re-apply the template to every app found by its `homelab.zulhardy/app` namespace label.
- OpenBao policy `platform` can no longer create or change `kubernetes/roles/*`: nothing in the pipeline needs it.
  `projects-dev` / `projects-prd` keep `dev-*` / `prd-*` until devops-projects has switched to `dev-deployer` /
  `prd-deployer`.
- Docs (`README.md`, `AGENTS.md`, `docs/AUTOMATION.md`, `docs/OPENBAO.md`, `docs/BOOTSTRAP.md`): adding an app is one
  PR in devops-projects; what an app gets is still decided here.

- `.gitattributes` (new): every text file is stored and checked out with LF line endings on every OS, so local
  shellcheck and yamllint runs on Windows see the same files as CI. `docs/agent-rules/project-knowledge.md`, the
  only file stored with CRLF, was renormalized to LF (line endings only, no content change). See bugfixes.md.

- `README.md`: "What's in this repo" lists `docs/changelog/`.
- `docs/changelog/bugfixes.md`: "Open Issues" lists the findings from the 2026-11-30 compliance audit that are still
  open.
- `docs/changelog/bugfixes.md`: only S1, S3(b), S5, D1 and D2 remain under "Open Issues". The other audit findings
  moved to "Fixed Issues", subsection "Accepted Risks", marked Accepted Risk, Deferred or Won't Fix. None of them was
  fixed by this change.

- `AGENTS.md`: `platform` and `projects-check` / `projects-dev` / `projects-prd` are now correctly described as
  OpenBao GitHub-login roles set up by `scripts/bootstrap-automation.sh` (they were called "Ansible roles"; the repo
  has playbooks only, no Ansible roles).
- `docs/agent-rules/project-knowledge.md`: title is now "Project Knowledge Rules", the instruction to read
  `PROJECT_KNOWLEDGE.md` now points at the file's real path, and the history files are referred to by their real
  paths, `docs/changelog/changelog.md` and `docs/changelog/bugfixes.md` (they were `CHANGELOG.md` and `BUGFIXES.md`).

### Fixed

- `scripts/bootstrap-automation.sh`: OpenBao recovery keys are no longer passed to `python3` as command-line
  arguments, where any local user could read them. They now go through stdin. Entering fewer than 2 keys stops the
  script immediately with a clear message. See bugfixes.md.
- `scripts/bootstrap-automation.sh`: a failed revoke of the temporary root token is no longer silent. The script
  shows the error, prints the token's accessor and exits 1. If the token lookup fails, only bao's error is shown
  (no Python traceback). See bugfixes.md.

### Removed

- The dashboard network diagram's 3D view, with its 2D/3D switch, rotate buttons and drag to rotate. The diagram is
  now 2D only, at a fixed size: the zoom buttons, scroll to zoom and reset are gone too.
- The Hyper-V host in the dashboard: its box and legend entry in the network diagram, and the footer note that it
  isn't monitored.
- The dashboard's sample data (`dashboard/static/sample.js`).
- `homelab_apps` (`ansible/inventory/group_vars/all.yml`) and its reader `scripts/lib/homelab-apps.sh`: the manual
  app allowlist. Apps that were onboarded stay onboarded (they're found by their namespace label).

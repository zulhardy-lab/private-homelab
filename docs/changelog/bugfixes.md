# Bug Fixes

## Open Issues

From the compliance audit of 2026-11-30 (`main` at `6f272c5`). IDs match the audit report. When one is fixed, move
it to "Fixed Issues" with its problem, root cause, fix and regression risk.

### Security

| ID | Severity | Issue | Where |
|---|---|---|---|
| S1 | High | App namespaces have no Pod Security labels, so a merged manifest can run a privileged or hostPath pod and get root on k8s01 / k8s02 | `scripts/onboard-app.sh`, `ansible/files/k8s/app-deployer-rbac.yaml.tmpl` |
| S3(b) | Medium | The bootstrap's root token never expires, so a hard kill (power loss, `kill -9`) still leaves it valid without a message. Fix: swap it for a 1-hour token | `scripts/bootstrap-automation.sh` |
| S5 | Medium | Tokens on command lines: the deployer token in the self-test, the runner registration token passed to `config.sh` | `scripts/bootstrap-automation.sh`, `ansible/playbooks/runner.yml` |

### DevOps

| ID | Severity | Issue | Where |
|---|---|---|---|
| D1 | Medium | No `concurrency:` on the apply workflow: an older run approved last can roll the VMs back | `.github/workflows/homelab.yml` |
| D2 | Medium | Self-tests print `CHECK` but the bootstrap still exits 0 | `scripts/bootstrap-automation.sh` |

## Fixed Issues

#### ArgoCD pods refused connections across nodes: Tailscale's rules stopped the NetworkPolicy sync (2026-12-06)
- **Problem:** the ArgoCD UI and apps failed intermittently (`connection refused` to Redis `:6379` and the repo-server
  `:8081`, `Unable to load data`), from before the reboot. Pods on the same node as the target worked; pods on other nodes
  were refused immediately (not a timeout). The `argocd-redis-network-policy` log showed thousands of `DROP by policy`.
- **Root cause:** k3s enforces NetworkPolicies with kube-router, which reads the node's rules with the `iptables-save`
  bundled in k3s before every update. Tailscale (1.106.4, nftables mode) had added native rules to the same tables with
  arithmetic on the packet mark (`meta mark set meta mark & 0xff04ffff | 0x00040000` in `ts-forward`, `ct mark &` rules
  in the mangle table). `iptables-save` cannot parse them: `Parsing nftables rule failed ... meta sreg is not an immediate`
  (k3s log, `npc_iptables.go:175 Aborting sync`) on all workers. Every sync aborted, so each node kept the policy rules from
  before the failures, which list the old pod addresses. A pod restarted onto another node got a new address that those
  rules did not allow, so it was rejected. The firewall table `homelab_fw` was ruled out first: loaded alone in a test
  namespace it parses fine.
- **Fix:** `network.yml` sets `tailscale set --netfilter-mode=off` (only when not already `NetfilterMode` 0), and the join
  command in `docs/TAILSCALE.md` carries `--netfilter-mode=off`. Tailscale then adds no firewall rules at all.
  Roll out one VM at a time, workers first: run `network.yml --limit <vm>`, then restart `k3s-agent` (`k3s` on master01) so
  the policy rules are rebuilt from the current pods, then check the two commands in "Check that it works".
- **Regression risk:** with netfilter off, Tailscale subnet routing and exit nodes do not work; nothing here uses them.
  The firewall still accepts `tailscale0` (`homelab_fw`), so tailnet access to the VMs is unchanged.
- **Applied and confirmed (2026-12-06):** done by hand, one VM at a time (k8s02, k8s01, k8s03, master01), each with the
  k3s restart. On every VM `tailscale debug prefs` shows `NetfilterMode` 0, no `ts-input` rule is left, the VM is still
  on the tailnet, and the k3s log has no `meta sreg` line after the restart. On k8s02 the restart rebuilt the policy
  rules (41 to 39 `KUBE-NWPLCY` lines), and a connection from `argocd-server` (another node) to Redis on k8s02 went from
  refused to open before the other VMs were changed. All four nodes stayed `Ready`.

#### An Application deleted by hand was not recreated until the ApplicationSet controller restarted (2026-12-06)
- **Problem:** after `dreadnought-uat` was deleted in the UI (Background delete), the ApplicationSet did not create it
  again, even after `argocd.argoproj.io/application-set-refresh=true`. `kubectl get application` said `NotFound`, while
  the ApplicationSet's status still listed it as Synced and Healthy. Its log showed `created Application` at 06:16:49,
  updates until 06:21:18, then nothing. `dreadnought-prd`, deleted the same way, came back.
- **Root cause:** not proven. The controller most likely kept a stale view of the Application (the delete was slow
  because ArgoCD removes the workloads first) and missed the final delete.
- **Fix:** `kubectl -n argocd rollout restart deploy/argocd-applicationset-controller`; the Application came back at once.
  Written down in `docs/ARGOCD.md` ("Deleting an Application by hand"). No config change.
- **Regression risk:** none; documentation only. The restart touches no Application or workload.

#### Image Updater skipped every ArgoCD app: the project hid the Pods (2026-12-06)
- **Problem:** after `dreadnought` opted in, a new image was built but Image Updater never committed its tag. The log
  said `images_considered=0 images_skipped=1`, and at debug level `Image 'zulhardy-lab/dreadnought' seems not to be live
  in this application, skipping`. `status.summary.images` of `dreadnought-uat` was empty, and its tree in the UI stopped
  at the Deployment: no ReplicaSet, no Pods. `kube-state-metrics` and `descheduler` listed their images.
- **Root cause:** the AppProjects `apps-uat` / `apps-prd` allowed only the kinds a chart may deploy. ArgoCD hides every
  live object its project does not allow, so the ReplicaSet and Pods disappeared from the tree, the app listed no running
  image, and Image Updater only updates images that are running. The spike used a project without a whitelist, so it
  worked. (The PR checks cannot see this: it needs a running app.)
- **Fix:** both projects also allow `ReplicaSet` and `Pod` (an app never deploys them: `chart-check.sh` in
  `devops-projects` still refuses both kinds). `check-argocd-apps.py` requires exactly the deployer kinds plus these two.
  Confirmed live first by patching `apps-uat`, then a hard refresh: the image list and the Pods appeared.
- **Regression risk:** a chart could contain a bare Pod or ReplicaSet if `chart-check.sh` were bypassed; that is no more
  power than a Deployment's pod template. A project change needs a hard refresh of the app to take effect.

#### Docs named the rebuilt database copy `-3` (2026-12-05)
- **Problem:** the docs said a copy lost with its worker comes back as a new instance numbered `-3`. In the UAT test
  (k8s01 shut down) the rebuild worked, but the new copy came back as `linux-quiz-pg-1` on k8s02, with a new volume,
  streaming as a synchronous standby. The name made it look as if the rebuild had not run.
- **Root cause:** the docs guessed the operator's naming; CloudNativePG 1.30 recreated the missing instance under its
  old name.
- **Fix:** `docs/POSTGRES.md` only says a new copy comes up on a free worker about 10 minutes after the worker went down, with no
  name or number. Check it by its worker and a new PVC, not by its name.
- **Regression risk:** none; documentation only.

#### `cnpg-rebuild` never rebuilt the copy lost with k8s01 (2026-12-05)
- **Problem:** with k8s01 shut down for 18 minutes, `linux-quiz-pg-1` stayed `Terminating` on k8s01 and no
  `linux-quiz-pg-3` was created, although the rebuild should have acted after 10 minutes. The CronJob showed `ACTIVE 1`
  and `LAST SCHEDULE 18m`; its only job, `cnpg-rebuild-29941177`, was `FailureTarget` and its pod `Terminating`, and
  its log could not be read (`dialing 192.168.0.111:10250 ... 502 Bad Gateway`): that pod was on k8s01.
- **Root cause:** the job pod could run on any worker. The run that started just before k8s01 went down was on
  k8s01. A pod on a lost node stays `Terminating` until the node answers, so the Job never finishes; with
  `concurrencyPolicy: Forbid` the CronJob starts no new run while one is active. The rebuild blocked itself on exactly
  the failure it is there for. The unit tests cover the decision (`rebuild.py`), not where the job runs.
- **Fix:** the job runs on master01 only (`nodeSelector` on the control-plane label and a toleration for its taint)
  in `ansible/files/k8s/cnpg-rebuild.yaml`. If master01 is down the API server is down too, so the job can't be held
  up by a node it could otherwise act on. `docs/POSTGRES.md` says how to spot and clear a stuck run.
- **Regression risk:** low. The job adds 32 Mi / 10 m requests on master01 for a few seconds a minute. If master01
  reboots during a run, that run is stuck until master01 is back, which is when the CronJob can run again anyway.
  Check after the apply: `kubectl -n cnpg-system get pods -o wide` shows new `cnpg-rebuild-*` pods on master01.

#### `POSTGRES.md`'s policy check failed with `-bash: app: No such file or directory` (2026-12-05)
- **Problem:** running the "Checking it" commands in `docs/POSTGRES.md` as written printed
  `-bash: app: No such file or directory` instead of the expected denial, so the admission policy was not checked.
- **Root cause:** the command used `<app>-uat` as a placeholder; the shell reads `<app` as "read input from the file
  app".
- **Fix:** the example sets `app=linux-quiz` and uses `${app}`; the expected output is the real message, as seen on
  the cluster: `homelab-app-postgres` denied the request with "Clusters may not enable superuser access".
- **Regression risk:** none; documentation only. In shell examples, use a variable, never `<placeholder>`.

#### `AGENTS.md` still named the UAT login role `projects-dev` (2026-12-04)
- **Problem:** `AGENTS.md` listed devops-projects' OpenBao login roles as `projects-check` / `projects-onboard` /
  `projects-dev` / `projects-prd`. The UAT role is `projects-uat` (GitHub environment `uat`). An agent designing a new
  devops-projects app read it and concluded the platform still used a `dev` environment, which would have led to a
  needless rename on one side.
- **Root cause:** the change that renamed the `dev` environment to `uat` (changelog, "UAT and PRD both run on both
  workers") updated `scripts/bootstrap-automation.sh`, `docs/OPENBAO.md` and `docs/AUTOMATION.md` but not
  `AGENTS.md`. An earlier `AGENTS.md` correction (roles described as OpenBao login roles, not Ansible roles) was made
  while the role was still `projects-dev`, and the name was not revisited.
- **Fix:** `AGENTS.md` says `projects-uat`. The remaining `projects-dev` mentions are correct: the old-role cleanup
  list in `scripts/bootstrap-automation.sh` and past changelog entries.
- **Regression risk:** none; documentation only, no role, policy or pipeline changed. When an environment or role
  is renamed again, search the whole repo for the old name, `AGENTS.md` included.

#### `network.yml --check` failed on a VM without Tailscale (2026-12-04)
- **Problem:** the dry run recommended in `docs/TAILSCALE.md` stopped at "Unpack Tailscale" with `dest
  '/opt/tailscale/1.106.4' must be an existing dir`.
- **Root cause:** in check mode the task before it only reports that it would create the folder, so the unpack had
  nothing to unpack into. Starting `nftables` and `tailscaled` and the two handlers have the same dependency on
  earlier tasks (the package, the unit file).
- **Fix:** `when: not ansible_check_mode` on the unpack, the two service starts and both handlers, as the other
  playbooks do. A real run is unchanged.
- **Second miss, same day:** the dry run then failed at "Link the tailscale and tailscaled commands" (`src file does
  not exist`, the unpack having been skipped). Guarded the same way; the rest of the playbook was re-read for other
  steps that depend on an earlier one, and none is left.
- **Regression risk:** none for real runs; a dry run no longer shows those steps (it still shows the downloads, the
  rules file diff and the unit file).

#### Firewall would have cut off the hand-added worker (2026-12-04)
- **Problem:** found before `network.yml` was applied anywhere. The firewall's allowed-node set came only from the
  inventory in use. `k8s03` (192.168.0.113, added by hand) is not in the pipeline's `automation.ini`, so a run with that
  inventory would drop its traffic to the API (6443), kubelet (10250) and Flannel (8472), and the node would leave the
  cluster. The first sign was `monitoring.yml` failing because the pipeline had silently removed `k8s03` from Prometheus.
- **Root cause:** the rules trusted the inventory as the list of cluster nodes, but the cluster has a node the pipeline
  inventory does not know.
- **Fix:** `firewall_extra_node_ips` in `group_vars/all.yml` (192.168.0.113), merged with the inventory's addresses.
- **Regression risk:** any other node added by hand must be added to that list too (`docs/TAILSCALE.md`, "Adding a
  worker"). Not yet applied on the cluster; check `kubectl get nodes` after each VM.

#### ArgoCD landed in the `default` namespace (2026-12-04)
- **Problem:** the first pipeline run of `argocd.yml` ended with "deployments.apps argocd-redis not found" in
  namespace `argocd`, although "Apply ArgoCD" said ok. All ArgoCD Deployments, the StatefulSet, Services, ConfigMaps,
  ServiceAccounts, Roles and NetworkPolicies had been created in the cluster's `default` namespace.
- **Root cause:** upstream's `install.yaml` has no `metadata.namespace` on namespaced objects and expects
  `kubectl -n argocd apply`. The vendored `argocd.yaml` added the Namespace but not the namespaces, and the playbook
  did not pass `-n`. The apply reported success (it created everything, in the wrong place) and `changed_when: false`
  hid its output. Trivy's earlier "in default namespace" messages were the hint. Local checks only parsed the YAML.
- **Fix:** `namespace: argocd` on every namespaced object in `argocd.yaml`; `scripts/lib/check-argocd-namespaces.py`
  (run by `scripts/lint.sh`) fails if one is missing. Objects already created in `default` are removed by hand:
  `kubectl -n default delete all,cm,secret,sa,role,rolebinding,networkpolicy -l app.kubernetes.io/part-of=argocd`, then
  `kubectl -n default delete secret argocd-redis` if it exists. Cluster-scoped objects (CRDs, ClusterRoles) were
  already correct and stay.
- **Regression risk:** a future upgrade that re-vendors upstream's file must keep the namespaces (the check catches
  it). The cleanup command selects on the `app.kubernetes.io/part-of=argocd` label: read what it lists first.

#### Monitoring went down when one worker was shut down (2026-12-04)

- **Problem:** after k8s01 was shut down, the dashboard showed "No cluster data: showing the last readings". Node
  graphs for the other VMs kept working.
- **Root cause:** kube-state-metrics (pods, deployments, autoscalers, nodes) ran as a single replica, on k8s01. The
  topology view and cluster figures come only from it, so losing that worker stopped them until the pod was
  recreated. Inferred from the dashboard message and the pod's location; not checked on the cluster while k8s01 was
  down.
- **Fix:** 2 replicas spread one per worker (`ansible/files/k8s/kube-state-metrics.yaml`).
- **Regression risk:** the replicas are not sharded, so every metric exists twice if something scrapes the pods
  directly; Prometheus scrapes the single Service address, so each scrape gets one replica's copy. Counters read from
  two replicas can differ slightly between scrapes. If both workers are down there is still no cluster data. If a
  third worker is added, the pods stay one per worker on two of the three.

#### Pods not evenly spread across k8s01 / k8s02 (2026-12-04)

- **Problem:** `hpa-demo` (UAT and PRD) ran both pods on k8s02 although its manifest had a `DoNotSchedule` spread
  constraint. After `kubectl rollout restart` the opposite happened: both pods on k8s01 (k8s01 7 pods, k8s02 2).
  Redeploying the same manifest changed nothing.
- **Root cause:** (1) Kubernetes checks a spread constraint only when a pod is placed and never moves a running
  pod, so a reboot (the host was shut down and started) or an HPA scale-in leaves pods wherever they ended up.
  (2) The constraint's `labelSelector` was only `app: <name>`, so during a rolling update the old pods were counted
  with the new ones, and the new pods all landed on the other node. (3) A redeploy with an unchanged pod template has
  the same template hash, so no rollout happens. The exact trigger of the first imbalance is **not confirmed**: the
  node's Ready time (14:40Z) is earlier than the surviving pods' creation, and the events had expired.
- **Fix:** `matchLabelKeys: [pod-template-hash]` added to the constraint in `devops-projects`
  (`apps/hpa-demo`, `apps/dreadnought`), which changes the pod template, so the next deploy rolls the pods; and the
  descheduler (`ansible/files/k8s/descheduler.yaml`) to correct drift after reboots and scale-in.
- **Verified:** on 2026-12-04 the CronJob ran clean (no permission errors, 0 evictions when balanced). With
  `dreadnought-uat` deliberately unbalanced (both pods on k8s02) it evicted exactly one pod and the replacement
  landed on k8s01.
- **Regression risk:** The descheduler evicts running pods: an app with a single replica and a spread constraint
  could be evicted (limited by 1 per namespace per run and `nodeFit`, but it can still restart a pod). Apps without a
  constraint are untouched. New apps that copy the old constraint (without `matchLabelKeys`) will show the rollout
  problem again; the descheduler repairs it within about 5 minutes.

### Accepted Risks

These audit findings are **not fixed**. They are listed here because a decision was made about them for a
single-maintainer personal homelab. Status: **Accepted Risk** (kept as it is until a review condition applies),
**Deferred** (to be fixed or checked later) or **Won't Fix** (no change planned).

| Status | IDs |
|---|---|
| Accepted Risk | S6, S8, S9, S10, S11, D6, D7, G2, G4, G5 |
| Deferred | S4, S7, D3, D4, D8, Doc5, Doc6 |
| Won't Fix | D5, D9, G1, G3 |

#### OpenBao broker token never expires (audit finding S4)

- **Severity:** Medium
- **Status:** Deferred
- **Problem:** The `openbao-broker` token never expires and can mint cluster-admin tokens; there is no rotation
  procedure (`ansible/files/k8s/openbao-broker.yaml`, `scripts/bootstrap-automation.sh`).
- **Reason accepted:** Deferred, not permanently accepted. Using the token needs a stolen copy plus access to the
  cluster API, which is unlikely on a home network, and a rotation procedure needs design and testing.
- **Consequences:** A copied token gives cluster-admin until someone notices and replaces the broker's Secret and
  OpenBao's copy of it.
- **Compensating controls:** The broker's RBAC is for minting tokens of named accounts. OpenBao listens on 127.0.0.1
  only. The bootstrap's temporary copy is written with `umask 077` and deleted on exit. App deploy accounts can't read
  Secrets.
- **Review when:** A suspected compromise of master01 or of a cluster-admin credential; the cluster API becoming
  reachable from outside the home network; another person getting access; a rebuild of the homelab.
- **Date accepted:** 2026-11-30

#### Sudo password written to a temporary file (audit finding S6)

- **Severity:** Medium
- **Status:** Accepted Risk
- **Problem:** The bootstrap writes the sudo password to a file in `/tmp`; a hard kill leaves it on disk
  (`scripts/bootstrap-automation.sh`).
- **Reason accepted:** The bootstrap is run rarely, by hand, by the only administrator. The file is needed for
  Ansible's `--become-password-file`.
- **Consequences:** After a hard kill, root or the same user can read the password until the file is removed.
- **Compensating controls:** The file is inside a `mktemp -d` folder with mode 700, and the exit trap deletes it.
- **Review when:** Other people get accounts on master01; the bootstrap starts running unattended or often. After any
  hard kill, delete the leftover folder by hand.
- **Date accepted:** 2026-11-30

#### Org-wide runner access not verified (audit finding S7)

- **Severity:** Medium
- **Status:** Deferred
- **Problem:** The org-wide runner may be usable by any org repo unless its runner group is limited
  (`ansible/inventory/group_vars/all.yml`, GitHub org settings).
- **Reason accepted:** Deferred only until the setting is checked. It could not be read during this review (the API
  needs `admin:org`), so the risk is not accepted as permanent.
- **Consequences:** If the group isn't limited, a workflow in another org repo could run code on master01, the control
  plane, as `gha-runner`.
- **Compensating controls:** `docs/BOOTSTRAP.md` and `docs/AUTOMATION.md` say to limit the group to `homelab` and
  `devops-projects` [Unverified that this is set]. The runner is not root and not in the `docker` group. PR checks run
  on GitHub-hosted runners. In `homelab`, fork PRs from all external contributors need approval. OpenBao logins are
  limited by repo ID, workflow file and `main`.
- **Review when:** Check the setting at the next opportunity. Also when a repo is added to the org or an outside
  collaborator joins.
- **Date accepted:** 2026-11-30

#### Privileged design trade-offs (audit finding S8)

- **Severity:** Low
- **Status:** Accepted Risk
- **Problem:** Passwordless sudo for `automation`, cluster-admin for the pipeline, a static unseal key, and root
  generation on the admin socket (`automation-access.yml`, `openbao-broker.yaml`, `openbao.yml`).
- **Reason accepted:** These are deliberate: the pipeline must manage every VM and the cluster, and OpenBao must
  unseal after a reboot without anyone typing keys.
- **Consequences:** An approved malicious or faulty change can alter anything on the VMs and in the cluster. Root on
  master01 can open the vault.
- **Compensating controls:** PR review, required checks and `platform` environment approval. `automation` logs in only
  with a 10-minute certificate. Kubernetes tokens are short-lived. The admin socket is mode 0600 and generating a root
  token needs 2 recovery keys. The emergency stop is documented.
- **Review when:** A second maintainer or contributor; sensitive or third-party data stored in the vault; any service
  exposed to the internet.
- **Date accepted:** 2026-11-30

#### `projects-check` can read every Kubernetes role (audit finding S9)

- **Severity:** Low
- **Status:** Accepted Risk
- **Problem:** `projects-check` can read every OpenBao Kubernetes role, including `homelab-platform`
  (`scripts/bootstrap-automation.sh`).
- **Reason accepted:** The access is read-only on role definitions, and the configuration is already public in this
  repo.
- **Consequences:** A job using this login learns role names and settings. It can't get a credential with it.
- **Compensating controls:** The policy grants only `read` on `kubernetes/roles/*`. The login is limited to
  devops-projects' `apps.yml` on `main`, for 10 minutes.
- **Review when:** Remove the role once devops-projects uses `projects-onboard`; review sooner if role definitions
  ever hold anything sensitive.
- **Date accepted:** 2026-11-30

#### Dependencies not hash-pinned (audit finding S10)

- **Severity:** Low
- **Status:** Accepted Risk
- **Problem:** `pip install` without hashes; apt packages not pinned (`.github/workflows/pr-checks.yml`,
  `ansible/playbooks/runner.yml`).
- **Reason accepted:** Maintaining hash lists and apt pins costs more than it protects here, and unpinned apt packages
  receive updates.
- **Consequences:** A tampered or broken upstream package could affect a lint run or master01.
- **Compensating controls:** The pip packages named in the workflow are version-pinned. PR checks run on GitHub-hosted
  runners with `contents: read`. apt verifies the signed Ubuntu archive. Direct downloads are checked by checksum.
- **Review when:** A PR check job gets secrets or write permissions; a supply-chain incident affecting one of these
  packages.
- **Date accepted:** 2026-11-30

#### Self-test SSH accepts unknown host keys (audit finding S11)

- **Severity:** Low
- **Status:** Accepted Risk
- **Problem:** The bootstrap self-test SSH uses `StrictHostKeyChecking=accept-new`
  (`scripts/bootstrap-automation.sh`).
- **Reason accepted:** It is a one-off check on the home network that only runs `sudo -n true` and prints the
  hostname.
- **Consequences:** A machine impersonating a VM during the bootstrap could fake a passing self-test.
- **Compensating controls:** Login uses a temporary key and a short-lived certificate, and the private key isn't sent
  to the server. A changed key that is already known is still rejected. The pipeline uses the runner's `known_hosts`.
- **Review when:** The self-test starts doing more than checking access; the VMs move to an untrusted network.
- **Date accepted:** 2026-11-30

#### No dry run before applying (audit finding D3)

- **Severity:** Medium
- **Status:** Deferred
- **Problem:** No `--check --diff` run before playbook changes are applied to all VMs (`scripts/ci-homelab.sh`,
  workflows).
- **Reason accepted:** Deferred. A `--check` run only partly covers some playbooks (see `docs/MONITORING.md`), so a
  useful dry run needs work on the playbooks first.
- **Consequences:** A faulty change is found only while it is being applied, and can leave one or more VMs partly
  changed.
- **Compensating controls:** PR lint (syntax check, ansible-lint), review and `platform` approval. Changes can be
  reverted by a new PR, though a revert doesn't uninstall everything.
- **Review when:** A failed apply that a dry run would have caught; a change to SSH, networking, k3s or OpenBao that
  is hard to undo.
- **Date accepted:** 2026-11-30

#### Missing automated tests (audit finding D4)

- **Severity:** Medium
- **Status:** Deferred
- **Problem:** No automated tests for the app-name check, the RBAC template, the onboarder admission policy (only the
  bootstrap self-test checks it) or the bootstrap fixes (`scripts/`).
- **Reason accepted:** Deferred. These parts change rarely, and testing the admission policy needs a cluster in CI.
- **Consequences:** A regression could widen onboarding or deploy permissions, or break the bootstrap, without a
  failing check.
- **Compensating controls:** The bootstrap self-test (permissions, DEV/PRD separation, admission policy), PR review,
  lint and the Trivy scan. The new tests in the PR checks cover the dashboard only.
- **Review when:** Before the next change to `onboard-app.sh`, the RBAC template, `app-platform.yaml` or the
  bootstrap; any permission regression.
- **Date accepted:** 2026-11-30

#### Socket script is hard to read and not linted (audit finding D5)

- **Severity:** Low
- **Status:** Won't Fix
- **Problem:** `bao-admin-socket.py` is hard to read and crashes on an empty key list; there is no Python lint
  (`scripts/lib/bao-admin-socket.py`, `scripts/lint.sh`).
- **Reason accepted:** A small script used only by the bootstrap. Its one caller now requires exactly 2 keys.
- **Consequences:** Harder maintenance. Calling it by hand with no keys ends in a Python traceback instead of a clear
  message.
- **Compensating controls:** The bootstrap checks the key count. Keys are read from stdin only.
- **Review when:** The script gains another caller or action, or needs more than a small edit.
- **Date accepted:** 2026-11-30

#### Swallowed revoke and cleanup errors (audit finding D6)

- **Severity:** Low
- **Status:** Accepted Risk
- **Problem:** Errors are swallowed in the pipeline's token revoke and the bootstrap's cleanup of old roles
  (`scripts/lib/ci-openbao-login.sh`, `scripts/bootstrap-automation.sh`).
- **Reason accepted:** The pipeline's token expires by itself, and deleting an already missing role is expected to
  fail.
- **Consequences:** A failed revoke leaves a token valid until it expires. A failed delete can leave an old login role
  in place without a message.
- **Compensating controls:** The pipeline's login roles set a 10-minute token lifetime (15 at most). The bootstrap's
  root-token revoke does report failure.
- **Review when:** Token lifetimes are raised; an old role or policy is found still present.
- **Date accepted:** 2026-11-30

#### Duplicated configuration (audit finding D7)

- **Severity:** Low
- **Status:** Accepted Risk
- **Problem:** Two inventories, hard-coded IPs and `BAO_ADDR`, and Docker-group removal twice (inventories,
  `scripts/`, `base.yml`, `runner.yml`).
- **Reason accepted:** Three VMs with static addresses that rarely change.
- **Consequences:** An address or setting changed in one place only can break the pipeline or the bootstrap.
- **Compensating controls:** PR review. The two inventories serve different users (the administrator and the
  pipeline).
- **Review when:** A VM is added, renamed or gets a new address.
- **Date accepted:** 2026-11-30

#### OpenBao TLS certificate is never renewed (audit finding D8)

- **Severity:** Low
- **Status:** Deferred
- **Problem:** The certificate lasts 1,095 days and is never renewed (`ansible/playbooks/openbao.yml`).
- **Reason accepted:** Deferred because expiry is years away. It will happen, so this is not accepted as permanent.
- **Consequences:** After expiry, clients can't verify OpenBao and every job that logs in to it fails.
- **Compensating controls:** The playbook can create a new certificate and publish it if the marker
  `/opt/openbao/tls/.homelab-san-cert` is removed first [Unverified: not tested].
- **Review when:** Read the expiry date on master01 (`openssl x509 -enddate -noout -in /etc/openbao/tls-ca.crt`) and
  renew at least 90 days before it; review no later than 2028-11-30.
- **Date accepted:** 2026-11-30

#### Relaxed YAML lint; branches need not be up to date (audit finding D9)

- **Severity:** Low
- **Status:** Won't Fix
- **Problem:** yamllint uses the `relaxed` profile, and PR branches needn't be up to date before merging
  (`scripts/lint.sh`, ruleset `protect-main`).
- **Reason accepted:** Stricter rules would mostly add style work, and one maintainer rarely merges competing PRs.
- **Consequences:** Style problems get through, and two PRs that pass separately could fail together on `main`.
- **Compensating controls:** Required `lint` and `quality` checks, ansible-lint, and no direct pushes to `main`.
- **Review when:** Several PRs are often open together; `main` breaks after a merge.
- **Date accepted:** 2026-11-30

#### README claims unenforced pod hardening (audit finding Doc5)

- **Severity:** Low
- **Status:** Deferred
- **Problem:** `README.md` says app pods run non-root with read-only file systems; nothing here enforces it until S1
  is fixed.
- **Reason accepted:** Deferred until S1, which decides what the README can truthfully say.
- **Consequences:** Readers may rely on a protection that this repo doesn't enforce.
- **Compensating controls:** S1 stays open and records the gap. App manifests are reviewed in pull requests.
- **Review when:** When S1 is fixed, or if S1 is postponed further (then correct the README).
- **Date accepted:** 2026-11-30

#### `[Unverified]` claims not followed up (audit finding Doc6)

- **Severity:** Low
- **Status:** Deferred
- **Problem:** `[Unverified]` notes were never followed up (`ansible/playbooks/k3s.yml`, `README.md`, `docs/K3S.md`).
- **Reason accepted:** Deferred. The claims are clearly marked, and checking them needs tests on the live cluster and
  GitHub settings.
- **Consequences:** A DEV/PRD or runner protection may not behave as described; for example, a manifest setting
  `nodeName` may get around node pinning.
- **Compensating controls:** The claims are labelled `[Unverified]`. Manifests are reviewed, and OpenBao's per-repo,
  per-workflow login roles limit credentials.
- **Review when:** Work on node pinning, runner groups or k3s upgrades; a second contributor.
- **Date accepted:** 2026-11-30

#### Earlier commits name Claude as author (audit finding G1)

- **Severity:** High (by rule)
- **Status:** Won't Fix
- **Problem:** 39 earlier commits have Claude as author and `Co-Authored-By`; no check prevents new ones (git
  history).
- **Reason accepted:** Removing them means rewriting published history, which changes commit IDs and requires lifting
  the protection on `main`.
- **Consequences:** The history keeps breaking the authorship rule, and a new breach could be merged unnoticed.
- **Compensating controls:** `docs/agent-rules/repository-rules.md` forbids AI authors and co-authors. `protect-main`
  blocks force pushes. No commit on `main` dated 2026-11-29 or later has a Claude co-author trailer. There is no
  automated check. This acceptance covers the existing commits.
- **Review when:** Any new commit with AI authorship (then add a CI check); a history rewrite for another reason.
- **Date accepted:** 2026-11-30

#### No pull request template (audit finding G2)

- **Severity:** Medium
- **Status:** Accepted Risk
- **Problem:** There is no PR template; PR #37 and #32 lack required sections (`.github/`).
- **Reason accepted:** One maintainer writes and reviews the PRs.
- **Consequences:** PRs may lack validation or impact notes, which makes later investigation harder.
- **Compensating controls:** `docs/agent-rules/repository-rules.md` lists the required sections. The changelog records
  significant changes.
- **Review when:** A second contributor; PRs repeatedly missing sections.
- **Date accepted:** 2026-11-30

#### Branch names outside the convention (audit finding G3)

- **Severity:** Low
- **Status:** Won't Fix
- **Problem:** Merged PRs used branch names outside `feat/`, `fix/` and `chore/` (`add-AI-rule`, `docs/*`).
- **Reason accepted:** The PRs are merged, so renaming their branches changes nothing.
- **Consequences:** Inconsistent names in the history only.
- **Compensating controls:** Every change still goes through a PR with required checks.
- **Review when:** Automation starts to depend on branch prefixes.
- **Date accepted:** 2026-11-30

#### Merged branches not deleted (audit finding G4)

- **Severity:** Low
- **Status:** Accepted Risk
- **Problem:** Merged branch `add-AI-rule` was not deleted (GitHub).
- **Reason accepted:** A leftover branch has no effect on `main` or the pipelines.
- **Consequences:** Merged branches pile up and make the branch list harder to read.
- **Compensating controls:** The homelab apply job runs only from `main`.
- **Review when:** The branch list gets hard to use (then turn on automatic branch deletion, off on 2026-11-30).
- **Date accepted:** 2026-11-30

#### No independent approval (audit finding G5)

- **Severity:** Low
- **Status:** Accepted Risk
- **Problem:** 0 required approvals, no CODEOWNERS, and self-review allowed on `platform` (ruleset, environment
  `platform`).
- **Reason accepted:** There is a single maintainer, so requiring another reviewer would block all changes.
- **Consequences:** A mistake or a compromised maintainer account can merge and apply a change with no second person.
- **Compensating controls:** PRs and the `lint` and `quality` checks are required, force pushes and deletion of `main`
  are blocked, and `platform` still needs a deliberate approval.
- **Review when:** A second maintainer joins; a compromise of the GitHub account is suspected.
- **Date accepted:** 2026-11-30

### 2026-11-30

- Initial bug tracking document created.

#### Recovery keys visible to other processes during the bootstrap (audit finding S2)

- **Problem:** `scripts/bootstrap-automation.sh` passed both OpenBao recovery keys to `python3` as command-line
  arguments, to build the JSON for `scripts/lib/bao-admin-socket.py`. While that process ran, any local user on
  master01 (including `gha-runner`, which runs workflows from any repo allowed to use the org-wide runner) could read
  the keys from `/proc/<pid>/cmdline` or `ps`. Recovery keys never expire, so one capture stays valid until a rekey.
- **Root cause:** the line that builds `keys_json` used `sys.argv`, contradicting the documented contract of
  `bao-admin-socket.py` ("Keys are read as JSON from stdin, never from arguments").
- **Fix:** the keys are written with the bash builtin `printf` into a pipe and read by Python from stdin, so no
  process's arguments contain them. Python also checks that exactly 2 keys were given and stops with "Expected 2
  recovery keys." otherwise (previously an empty key failed later with a `NameError` in `bao-admin-socket.py`).
- **Verification:** with dummy keys, scanned every process's command line while each version ran 40 times, twice:
  the old line exposed the key 14–17 times per run, the new line 0 times. Two keys give the same JSON as before;
  an empty key exits 1.
- **Regression risk:** low. Keys are split on whitespace, which is safe for OpenBao's base64/hex keys; a key
  format containing spaces would fail the count check loudly rather than pass wrong keys. Keys exposed by earlier
  runs are not undone by this fix: rekeying the recovery keys is a separate, manual decision.

#### Failed revoke of the temporary root token went unnoticed (audit finding S3)

- **Problem:** the bootstrap's `cleanup` trap ran `bao token revoke -self >/dev/null 2>&1 && echo ...`. If the
  revoke failed (for example OpenBao restarted or sealed during the run), the error was discarded, no message was
  printed, and the script still exited 0 after "Bootstrap done.". Root tokens from `generate-root` never expire, so
  this silently left a permanent root token valid.
- **Root cause:** the error was swallowed (`2>&1` to `/dev/null`, success-only `&&`), and the trap never changed the
  script's exit code.
- **Fix:** `cleanup` keeps bao's error output, prints two `!!` lines with the token's accessor and a pointer to
  `docs/OPENBAO.md`, "Leftover root token", and exits 1. The accessor is recorded right after the token is created
  (this also keeps the old `bao token lookup` check, which still stops the script if the token doesn't work).
- **Verification:** with a stand-in for `bao`: successful revoke exits 0 (or with the script's earlier error code);
  failed revoke prints the `!!` lines and exits 1; no token means no revoke attempt.
- **Regression risk:** low. A failed revoke now exits 1 even if the script had already failed with another code.
  Still not covered: a hard kill (power loss, `kill -9`) skips the trap entirely, so the token can still be left
  behind without a message. Making the token expire on its own (S3 option b) would close that gap.

#### Mixed line endings; local lint fails on Windows checkouts (audit open issue EOL)

- **Problem:** on a Windows checkout with `core.autocrlf=true`, every file was checked out with Windows (CRLF) line
  endings, so running `scripts/lint.sh`'s shellcheck and yamllint locally failed on every file (`SC1017 literal
  carriage return`, yamllint `new-lines`), although CI passed. Separately, `docs/agent-rules/project-knowledge.md`
  was the only file stored in the repo with CRLF (it was added through a web upload), so `git diff --check` flagged
  every edited line in it as trailing whitespace.
- **Root cause:** the repo had no `.gitattributes`, so line endings depended on each person's git settings.
- **Fix:** `.gitattributes` with `* text=auto eol=lf`: every text file is stored with LF and checked out with LF on
  every OS. `project-knowledge.md` was renormalized to LF (no content change: its diff is empty when line endings
  are ignored).
- **Verification:** after the change all 38 tracked files are stored as LF (`git ls-files --eol`), and shellcheck
  and yamllint pass on a fresh Windows checkout.
- **Regression risk:** low. No file in the repo needs CRLF (no `.bat`, `.cmd` or `.ps1`) and none is binary. A
  future Windows-only script would need its own `eol=crlf` line in `.gitattributes`. Existing clones keep their CRLF
  working files until they are checked out again; `git status` may show them as modified until then.

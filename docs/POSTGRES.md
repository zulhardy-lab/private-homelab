# PostgreSQL for apps (CloudNativePG)

Apps that need a database that keeps running when a worker goes down declare it as a CloudNativePG `Cluster` in
their own namespace. The operator runs the PostgreSQL pods, copies every write to a standby on another worker, and
promotes that standby when the primary's worker is lost. First user: devops-projects' `linux-quiz`. The reasons and
the options considered are in devops-projects' `docs/superpowers/specs/2026-12-05-linux-quiz-db-ha-proposal.md`.

## What is installed

| Piece | Where | File |
|---|---|---|
| CloudNativePG operator 1.30.2 (1 replica, 100 Mi memory request, 200 Mi limit) | Namespace `cnpg-system` | [`cnpg.yaml`](../ansible/files/k8s/cnpg.yaml), applied by [`cnpg.yml`](../ansible/playbooks/cnpg.yml) in `homelab.yml` |
| Permission for app deployers to create and change `clusters.postgresql.cnpg.io` (no delete) | `homelab-app-deployer` | [`app-platform.yaml`](../ansible/files/k8s/app-platform.yaml) |
| What a deployer may put in a `Cluster` | ValidatingAdmissionPolicy `homelab-app-postgres` | same file |
| Rebuilding a copy lost with its worker (below) | CronJob `cnpg-rebuild` in `cnpg-system`, every minute | [`cnpg-rebuild.yaml`](../ansible/files/k8s/cnpg-rebuild.yaml), script [`cnpg-rebuild/rebuild.py`](../cnpg-rebuild/rebuild.py) |

The operator is a single pod. If its worker goes down, it is recreated on another one after 30 s
(`node_failure_toleration_seconds`), like any Deployment. While it is away, running databases keep serving; only
failover and changes wait for it.

## What an app's `Cluster` may contain

The deployer may set anything the operator accepts except the following, which `homelab-app-postgres` refuses:

| Refused | Why |
|---|---|
| `enableSuperuserAccess: true`, `superuserSecret` | No database superuser reachable over the network |
| `bootstrap.initdb.postInitSQL`, `postInitApplicationSQL`, `postInitTemplateSQL` and their `*Refs` | They run SQL as the superuser |
| `bootstrap.recovery`, `bootstrap.pg_basebackup`, `bootstrap.initdb.import`, `externalClusters`, `replica`, `backup`, `plugins` | They copy data in from, or out to, somewhere outside the Cluster |
| `postgresql.pg_hba`, `pg_ident`, `ldap`, `shared_preload_libraries` | They change who may log in and how, or load code into the server |
| `managed` (roles, Services) | Extra roles and Services, e.g. a LoadBalancer exposing the database |

Sizes and replica counts are not limited by the policy: a deployer can already create PVCs and StatefulSets of any
size. To allow one of the refused fields, change the policy in a reviewed PR here.

**What the operator does with its own rights.** In the app's namespace it creates the PostgreSQL pods, their PVCs,
Services `<cluster>-rw` / `-ro` / `-r`, a PodDisruptionBudget, a ServiceAccount with a Role, and Secrets, including
`<cluster>-app` with the app user's password. The deployer can't read that Secret, but the app's pods can use it
with `secretKeyRef`, as with any Secret in their namespace. The PostgreSQL pods have a service-account token (the
instance manager talks to the API); their Role only covers that Cluster's own objects.

## Storage and failover

Each instance has its own `local-path` volume on its worker. With `instances: 2` and required pod anti-affinity the
two copies are on different workers; with synchronous replication (`method: any`, `number: 1`,
`dataDurability: preferred`) a committed write is on both while both are up, and writes keep working when only one
is left. Losing the primary's worker promotes the standby; when the worker returns, its instance rejoins as a standby.

### Rebuilding a lost copy

CloudNativePG never replaces a copy that went down with its worker: it waits for the worker to come back
(`reusePVC`, default `true`) and then lets that copy catch up. Until then the database runs on one copy. The CronJob
`cnpg-rebuild` closes that gap. Every minute it checks every Cluster with 2 or more instances. When a copy's worker
has been NotReady for **10 minutes** (`REBUILD_AFTER_SECONDS`, at least 5 minutes), it deletes that copy's PVCs, then
force-deletes its pod, which is stuck `Terminating`. That is the same order as `kubectl cnpg destroy`. The operator
then creates a new copy on the free worker, clones it from the primary, and synchronous replication resumes. So a new
copy comes up about 10 minutes after the worker went down. Check it by its worker and a new PVC, not by its name: it
may come back under the lost copy's name.

It only acts when all of these are true:

- the lost copy is **not the primary**, and no failover or switchover is in progress
  (`currentPrimary == targetPrimary`);
- the primary's pod is Ready, on a Ready worker;
- a Ready, schedulable worker holds no copy of that Cluster, so the new copy can be placed (copies never share a
  worker);
- it hasn't already acted on that Cluster in this run (at most one rebuild per Cluster per run).

Each run logs one JSON line: `kubectl -n cnpg-system logs job/<latest cnpg-rebuild job>`.

The job runs on **master01** only (the control plane), never on a worker. A job pod on the worker that goes down would
stay `Terminating`, and as runs never overlap (`concurrencyPolicy: Forbid`) no later run would start, so nothing would
ever be rebuilt. If the CronJob shows `ACTIVE 1` and a `LAST SCHEDULE` older than a few minutes, a run is stuck that
way: delete it with `kubectl -n cnpg-system delete job <that job> --wait=false` and
`kubectl -n cnpg-system delete pod <its pod> --grace-period=0 --force`; the next run starts within a minute.

**What it may do.** The ClusterRole `homelab-cnpg-rebuild` lets it read nodes and Clusters, and read and delete pods
and PVCs. The admission policy `homelab-cnpg-rebuild` refuses any delete outside app namespaces, and of anything
without the `cnpg.io/cluster` label.

**When the worker comes back**, its old copy is gone from the Cluster. `local-path` deletes the old data directory
once that worker answers again.

**Planned maintenance longer than 10 minutes** (a worker shut down on purpose) also triggers a rebuild. That is
harmless: it just copies the database. To avoid it, suspend the CronJob first:
`kubectl -n cnpg-system patch cronjob cnpg-rebuild -p '{"spec":{"suspend":true}}'`. Set `suspend` back to `false`
afterwards.

**Trying it safely:** a one-off job with `DRY_RUN=1` logs `would rebuild ...` (or `nothing to rebuild`) and deletes
nothing:

```bash
kubectl -n cnpg-system create job rebuild-check --from=cronjob/cnpg-rebuild --dry-run=client -o json   | python3 -c 'import json, sys; j = json.load(sys.stdin)
j["spec"]["template"]["spec"]["containers"][0]["env"].append({"name": "DRY_RUN", "value": "1"})
print(json.dumps(j))'   | kubectl apply -f -
kubectl -n cnpg-system logs -f job/rebuild-check
kubectl -n cnpg-system delete job rebuild-check
```

There are **no backups** yet. `backup` and `plugins` are refused until there is object storage to back up to.

## Checking it

```bash
kubectl -n cnpg-system get deploy cnpg-controller-manager
kubectl get validatingadmissionpolicy homelab-app-postgres
# As an app's deployer, superuser access must be refused (a server-side dry run creates nothing).
# Set app to any onboarded app:
app=linux-quiz
kubectl --as="system:serviceaccount:${app}-uat:deployer" -n "${app}-uat" create --dry-run=server -f - <<'EOF'
apiVersion: postgresql.cnpg.io/v1
kind: Cluster
metadata:
  name: policy-check
spec:
  instances: 1
  enableSuperuserAccess: true
  storage:
    size: 1Gi
EOF
# Expected: ... ValidatingAdmissionPolicy 'homelab-app-postgres' with binding 'homelab-app-postgres' denied request:
#           Clusters may not enable superuser access (enableSuperuserAccess, superuserSecret)
```

## Upgrading the operator

Download the new release's `cnpg-<version>.yaml`, check it against the copy in the upstream repository at that tag,
pin the operator image by digest (both `image:` and `OPERATOR_IMAGE_NAME`), update the header of `cnpg.yaml`, and
read the release notes for changes to the `Cluster` fields the policy names. An operator upgrade can roll the
PostgreSQL pods one at a time (standbys first, then a switchover), so expect a short blip in each app.

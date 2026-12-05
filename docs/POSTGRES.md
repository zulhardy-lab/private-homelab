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

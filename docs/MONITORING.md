# Monitoring

Metrics for the homelab, installed on the three VMs only (nothing on the hypervisor host). Set up by
[`monitoring.yml`](../ansible/playbooks/monitoring.yml), which the homelab pipeline runs after the `platform`
approval.

| Part | Where | Address | What it does |
|---|---|---|---|
| node_exporter | master01, k8s01, k8s02 | `<VM address>:9100` | Reports the VM's CPU, memory and disk |
| Prometheus | master01 | `127.0.0.1:9090` only | Reads node_exporter every 5 seconds and the rest every 15; keeps 15 days, at most about 4 GB (older data goes first) |
| kube-state-metrics 2.20.0 | cluster, `kube-system`, 2 replicas (one per worker) | `10.43.0.200:8080` (inside the cluster network) | Pods, deployments, autoscalers and Ingresses. May only list and watch those and the nodes |
| `homelab-status` timer | master01 | writes a file for node_exporter | Every 30 seconds: is OpenBao sealed, is the runner service up |

kube-state-metrics' compatibility table lists 2.20.0 against Kubernetes 1.36; this cluster runs 1.37.

Versions and checksums are in [`group_vars/all.yml`](../ansible/inventory/group_vars/all.yml); the kube-state-metrics
image is pinned by digest in [`kube-state-metrics.yaml`](../ansible/files/k8s/kube-state-metrics.yaml).

## Check that it works

On master01:

```bash
systemctl is-active prometheus node_exporter
```

```bash
curl -s 'http://127.0.0.1:9090/api/v1/query?query=up'
```

Each of master01, k8s01 and k8s02, and `kube-state-metrics`, should have the value `1`.

The cluster and status figures:

```bash
curl -sS 'http://127.0.0.1:9090/api/v1/query?query=kube_pod_info'
```

```bash
cat /var/lib/node_exporter/textfile/homelab.prom
```

`homelab_openbao_sealed` should be `0` and `homelab_runner_service_up` should be `1`. A missing line means the figure
couldn't be read (`journalctl -u homelab-status` says why). If the file stops updating, the old values stay: its age
is in the metric `node_textfile_mtime_seconds`.

To open Prometheus's web page from your PC, forward the port over SSH, then browse to `http://127.0.0.1:9090`:

```bash
ssh -L 9090:127.0.0.1:9090 <your-user>@192.168.0.110
```

After a day, check what it uses: `systemctl status prometheus` (memory) and `sudo du -sh /var/lib/prometheus`.

## Accepted risk

node_exporter has no login, so **anyone on the home network can read each VM's metrics** (usage, disks, network
interfaces, OS version). The homelab runs without a host firewall. Prometheus itself isn't reachable from the network.

## The first run

The VMs must be able to download from github.com. A `--check` run only partly covers this playbook: it skips
extracting, configuring and starting.

## Remove it

Reverting the change doesn't uninstall anything. On each VM, as an admin:

```bash
sudo systemctl disable --now node_exporter
```

On master01 also `sudo systemctl disable --now prometheus homelab-status.timer`, and
`kubectl delete -f /etc/homelab/kube-state-metrics.yaml`. The files are in `/opt/monitoring`, `/etc/prometheus`,
`/var/lib/prometheus` (the history) the unit files in `/etc/systemd/system`,
`/usr/local/bin/homelab-status`, `/var/lib/node_exporter` and `/etc/homelab`.

## Who reads it

The [dashboard](../dashboard/README.md) on master01 queries Prometheus and shows the result at
`http://192.168.0.110:8080`.

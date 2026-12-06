# Homelab dashboard

One page showing the homelab: the VMs, pods, applications, pipeline runs, alerts, a network diagram and a live
topology. It runs on master01: **<http://192.168.0.110:8080>** (home network only).

The VMs are not a fixed list: the dashboard shows whatever the cluster has, so a worker added later (such as `k8s03`)
appears by itself with its own colour. CPU, RAM and disk need its `node_exporter` scraped (`monitoring.yml`).

There is **no login**: anyone on your home network can see it, including pod names and application addresses. It only
reads, and holds no passwords or tokens.

## Where the data comes from

| Shown | Source |
|---|---|
| VM figures, CPU history, 7-day heatmap | Prometheus on master01 ([MONITORING.md](../docs/MONITORING.md)) |
| Pods, applications and their links, scaling events | Prometheus (kube-state-metrics) |
| Topology: nodes and running or starting pods | Prometheus (kube-state-metrics) |
| OpenBao sealed, runner service | Prometheus (the `homelab-status` timer) |
| Pipeline feed | GitHub's public API for `homelab` and `devops-projects`, read every 5 minutes (limit: 60 requests an hour) |

The graph shows CPU, memory or disk use of every VM: **Live** (the last minute, a new reading every 5 seconds)
or the last 15, 30 or 60 minutes (refreshed every 10 seconds). Points before the 5-second collection started can be
missing from the live view.

The page asks the server every 10 seconds, and every 5 for the live graph. Its badge says **LIVE**, **NO DATA** (Prometheus can't be read) or
**OFFLINE** (the server can't be reached; the last figures stay, dimmed). A figure that can't be read shows as `–`
or "unknown". The heatmap fills up over 7 days.

**Topology** shows home network → Traefik → each application (per environment) → its pods, inside the node that runs
them. The lines are the cluster's configuration, not measured traffic; an application without a web address has no
line from Traefik. New things pop in, pods that aren't ready are dashed, destroyed ones turn red and fade, and a list
notes the changes since you opened the page. A change can take about 25 seconds to show, and a pod that lives for less
time than that can be missed. System pods are hidden until you switch them on; the `master01` box appears only when it
has a pod to show.

An application appears when it runs in an `<app>-uat` or `<app>-prd` namespace; its link comes from its Ingress.

## Install and update

[`dashboard.yml`](../ansible/playbooks/dashboard.yml) installs it as the service `homelab-dashboard`. The homelab
pipeline runs it after a merge that changes `dashboard/` or `ansible/`, once you approve `platform`.

On master01:

```bash
systemctl status homelab-dashboard --no-pager
```

```bash
journalctl -u homelab-dashboard -n 50 --no-pager
```

To remove it: `sudo systemctl disable --now homelab-dashboard`, then delete `/opt/homelab-dashboard` and
`/etc/systemd/system/homelab-dashboard.service` (and take `dashboard.yml` out of the pipeline, or it comes back).

## Files

| File | What it is |
|---|---|
| `server.py` | Serves the page and `/api/state`. Python standard library only |
| `static/` | The page: plain HTML, CSS and JavaScript, no build step. Fonts (Latin subset) from Google Fonts under the SIL Open Font License |
| `tests/` | Server and page tests, with a stand-in for Prometheus and GitHub (`fake_sources.py`) |

The page loads nothing from the internet (a Content-Security-Policy enforces it). Only the server calls GitHub, and
the only outside addresses in the page are links you click.

## Work on it

Tests (also run on every pull request, by [`lint.sh`](../scripts/lint.sh) in the `lint` check):

```bash
python3 -m unittest discover -s dashboard/tests -v
```

Look at the page with made-up data, then open <http://127.0.0.1:8123>:

```bash
python3 dashboard/tests/fake_sources.py
```

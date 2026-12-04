#!/usr/bin/env python3
"""Homelab dashboard server: serves static/, GET /api/state and GET /api/graph?range=NAME.

/api/state is built from Prometheus (on this machine) and GitHub's public list of pipeline runs. Standard library only.
Anything that can't be read is reported as unknown (null or missing), never as healthy.
"""
import argparse
import json
import math
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STATIC = Path(__file__).resolve().parent / "static"

# VMs are not listed here: they are whatever Prometheus scrapes (its "instance" labels are the Ansible inventory
# names) plus whatever nodes the cluster reports, so a worker added to or removed from the inventory shows up by itself.
CONTROL = "master01"
CONTROL_ROLE = "control plane · runner · OpenBao"
WORKER_ROLE = "worker · UAT + PRD apps"
REPOS = ("zulhardy-lab/homelab-V2", "zulhardy-lab/devops-projects")

STATE_TTL = 10  # seconds one answer is reused, however many browsers ask
GRAPH_TTL = 4  # live view: browsers ask every 5 seconds
# Graph ranges: name -> (seconds shown, seconds between points, window each CPU point is averaged over).
# node_exporter is read every 5 seconds, and a CPU rate needs at least two readings in its window.
GRAPH_RANGES = {"live": (60, 5, "15s"), "15": (900, 15, "1m"), "30": (1800, 30, "1m"), "60": (3600, 60, "2m")}
MEMORY_USED = "1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes"
DISK_USED = '1 - node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"}'
GITHUB_TTL = 300  # 2 repos every 5 minutes = 24 requests an hour (GitHub allows 60 without a token)
STATUS_MAX_AGE = 120  # the status file is rewritten every 30 seconds
CPU_BUSY = '1 - avg{by} (rate(node_cpu_seconds_total{{mode="idle"}}[{window}]))'
APP_NAMESPACE = re.compile(r"^(?P<app>[a-z0-9][a-z0-9-]*)-(?P<env>uat|prd)$")
HOSTNAME = re.compile(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$")


def fetch_json(url, timeout=5):
    request = urllib.request.Request(url, headers={"User-Agent": "homelab-dashboard", "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def number(text):
    value = float(text)
    return value if math.isfinite(value) else None


class Prometheus:
    def __init__(self, base, fetch=fetch_json):
        self.base, self.fetch = base.rstrip("/"), fetch

    def _get(self, path, params):
        reply = self.fetch(f"{self.base}{path}?{urllib.parse.urlencode(params)}")
        if reply.get("status") != "success":
            raise ValueError(f"Prometheus refused the query: {reply.get('error')}")
        return reply["data"]["result"]

    def query(self, expr):
        """-> [(labels, value)]"""
        return [(r["metric"], number(r["value"][1])) for r in self._get("/api/v1/query", {"query": expr})]

    def query_range(self, expr, start, end, step):
        """-> [(labels, [(time, value)])]"""
        params = {"query": expr, "start": start, "end": end, "step": step}
        return [(r["metric"], [(int(t), number(v)) for t, v in r["values"]])
                for r in self._get("/api/v1/query_range", params)]


def by_label(samples, label):
    return {labels[label]: value for labels, value in samples if label in labels}


def name_order(name):
    """master01 first, then the others in natural order (k8s2 before k8s10)."""
    return (name != CONTROL, [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", name)])


def sorted_names(names):
    return sorted(set(names), key=name_order)


def vm_state(prom):
    up = by_label(prom.query('up{job="node"}'), "instance")
    total = by_label(prom.query("node_memory_MemTotal_bytes"), "instance")
    available = by_label(prom.query("node_memory_MemAvailable_bytes"), "instance")
    disk_size = by_label(prom.query('node_filesystem_size_bytes{mountpoint="/"}'), "instance")
    disk_free = by_label(prom.query('node_filesystem_avail_bytes{mountpoint="/"}'), "instance")
    busy = by_label(prom.query(CPU_BUSY.format(by=" by (instance)", window="1m")), "instance")
    cores = by_label(prom.query('count by (instance) (node_cpu_seconds_total{mode="idle"})'), "instance")
    # A node the cluster knows about shows up even before its exporter is scraped.
    addresses = {labels["node"]: labels.get("internal_ip", "") for labels, _ in prom.query("kube_node_info") if "node" in labels}

    vms = []
    for name in sorted_names([*up, *addresses]):
        vm = {"name": name, "ip": addresses.get(name, ""), "role": CONTROL_ROLE if name == CONTROL else WORKER_ROLE}
        alive = None if up.get(name) is None else up[name] == 1
        entry = {**vm, "up": alive, "cpu": None, "cores": None, "ramUsed": None, "ramTotal": None,
                 "diskUsed": None, "diskPct": None, "diskTotal": None}
        if busy.get(name) is not None:
            entry["cpu"] = round(busy[name] * 100, 1)
        if cores.get(name):
            entry["cores"] = int(cores[name])
        if total.get(name) and available.get(name) is not None:
            entry["ramTotal"] = round(total[name] / 2**30, 1)
            entry["ramUsed"] = round((total[name] - available[name]) / 2**30, 1)
        if disk_size.get(name) and disk_free.get(name) is not None:
            entry["diskTotal"] = round(disk_size[name] / 2**30, 1)
            entry["diskUsed"] = round((disk_size[name] - disk_free[name]) / 2**30, 1)
            entry["diskPct"] = round(100 * (1 - disk_free[name] / disk_size[name]))
        vms.append(entry)
    return vms


def graph_state(prom, name, now):
    """CPU, memory and disk use (percent) of every VM Prometheus reads over one of GRAPH_RANGES. A missing point is None."""
    seconds, step, window = GRAPH_RANGES[name]
    end = now - now % step
    start = end - seconds
    expressions = {"cpu": CPU_BUSY.format(by=" by (instance)", window=window), "mem": MEMORY_USED, "disk": DISK_USED}
    series = {}
    for metric, expr in expressions.items():
        found = {labels.get("instance"): dict(values) for labels, values in prom.query_range(expr, start, end, step)}
        series[metric] = {}
        for node in sorted_names(n for n in found if n):
            points = found[node]
            series[metric][node] = [None if points.get(t) is None else round(points[t] * 100, 1)
                                    for t in range(start, end + 1, step)]
    return {"range": name, "seconds": seconds, "series": series}


def usage_state(prom, now):
    """Average CPU of all VMs (0 to 1), one point per hour for the last 7 days."""
    end = now - now % 3600
    expr = CPU_BUSY.format(by="", window="1h")
    series = prom.query_range(expr, end - 7 * 24 * 3600 + 3600, end, 3600)
    return [[t, round(v, 3)] for _, values in series for t, v in values if v is not None]


def pod_state(prom, now):
    def keyed(expr):
        return {(m["namespace"], m["pod"]): v for m, v in prom.query(expr)}

    running = keyed('kube_pod_status_phase{phase="Running"} == 1')
    restarts = keyed("sum by (namespace, pod) (kube_pod_container_status_restarts_total)")
    created = keyed("kube_pod_created")
    pods = []
    for labels, _ in prom.query("kube_pod_info"):
        key = (labels["namespace"], labels["pod"])
        if key not in running:
            continue
        count, since = restarts.get(key), created.get(key)
        pods.append({"name": key[1], "namespace": key[0], "node": labels.get("node", ""),
                     "restarts": None if count is None else int(count),
                     "age": None if since is None else max(0, int(now - since))})
    return sorted(pods, key=lambda p: (not APP_NAMESPACE.match(p["namespace"]), p["namespace"], p["name"]))


def app_state(prom, pods):
    """Apps are what runs in <app>-uat / <app>-prd namespaces; links come from their Ingresses."""
    apps = {}

    def entry(namespace):
        match = APP_NAMESPACE.match(namespace)
        if not match:
            return None
        app = apps.setdefault(match["app"], {"name": match["app"], "uat": {"url": None, "pods": 0},
                                             "prd": {"url": None, "pods": 0}})
        return app[match["env"]]

    for pod in pods:
        target = entry(pod["namespace"])
        if target:
            target["pods"] += 1
    for labels, _ in sorted(prom.query("kube_ingress_path"), key=lambda s: (s[0].get("host", ""), s[0].get("path", ""))):
        target = entry(labels.get("namespace", ""))
        host = labels.get("host", "")
        # Only a plain host name becomes a link.
        if target and target["url"] is None and HOSTNAME.match(host):
            target["url"] = f"http://{host}"
    return sorted(apps.values(), key=lambda a: a["name"])


def topology_state(prom):
    """The cluster's nodes and its running or starting pods, for the Topology view.

    None when the cluster can't be read (no nodes at all), so the page never shows everything as destroyed.
    """
    def pairs(expr):
        return {(m.get("namespace"), m.get("pod")) for m, _ in prom.query(expr)}

    ready = by_label(prom.query('kube_node_status_condition{condition="Ready",status="true"}'), "node")
    nodes = [{"name": name, "ready": None if ready.get(name) is None else ready[name] == 1}
             for name in sorted(by_label(prom.query("kube_node_info"), "node"))]
    if not nodes:
        return None
    alive = pairs('kube_pod_status_phase{phase=~"Running|Pending"} == 1')
    ready_pods = pairs('kube_pod_status_ready{condition="true"} == 1')
    pods = [{"name": m["pod"], "namespace": m["namespace"], "node": m.get("node", ""),
             "ready": (m["namespace"], m["pod"]) in ready_pods}
            for m, _ in prom.query("kube_pod_info") if (m["namespace"], m["pod"]) in alive]
    return {"nodes": nodes, "pods": sorted(pods, key=lambda p: (p["namespace"], p["name"]))}


def status_state(prom):
    """OpenBao sealed / runner service up: True, False, or None when unknown or out of date."""
    ages = [v for _, v in prom.query('time() - node_textfile_mtime_seconds{file=~".*homelab.prom"}') if v is not None]
    fresh = bool(ages) and min(ages) <= STATUS_MAX_AGE

    def flag(metric):
        values = [v for _, v in prom.query(metric) if v is not None]
        return values[0] == 1 if fresh and values else None

    return {"openbaoSealed": flag("homelab_openbao_sealed"), "runnerUp": flag("homelab_runner_service_up")}


def scaling_events(prom, now):
    """The latest change in replicas of each autoscaler in the last 24 hours."""
    series = prom.query_range("kube_horizontalpodautoscaler_status_current_replicas", now - 24 * 3600, now, 60)
    events = []
    for labels, values in series:
        changes = [(t, old, new) for (_, old), (t, new) in zip(values, values[1:])
                   if old is not None and new is not None and old != new]
        if changes:
            t, old, new = changes[-1]
            events.append({"text": f"● {labels.get('namespace')} scaled {int(old)} → {int(new)} pods", "at": t})
    return sorted(events, key=lambda e: e["at"], reverse=True)[:3]


def alerts(vms, status, events):
    found = []

    def warn(text):
        found.append({"text": f"▲ {text}", "warn": True})

    for vm in vms:
        if vm["up"] is not True:
            warn(f"{vm['name']} " + ("is down" if vm["up"] is False else "state unknown"))
        if vm["ramTotal"] and vm["ramUsed"] / vm["ramTotal"] >= 0.8:
            warn(f"{vm['name']} memory {round(100 * vm['ramUsed'] / vm['ramTotal'])}%")
        if vm["diskPct"] is not None and vm["diskPct"] >= 80:
            warn(f"{vm['name']} disk {vm['diskPct']}%")
    sealed, runner = status["openbaoSealed"], status["runnerUp"]
    if sealed is False:
        found.append({"text": "● OpenBao sealed: no"})
    else:
        warn("OpenBao is sealed" if sealed else "OpenBao status unknown")
    if runner:
        found.append({"text": "● runner service: up"})
    else:
        warn("runner service is down" if runner is False else "runner status unknown")
    return found + events


def run_result(run):
    if run.get("status") != "completed":
        return "waiting" if run.get("status") == "waiting" else "running"
    conclusion = run.get("conclusion")
    if conclusion == "success":
        return "ok"
    return "failed" if conclusion in ("failure", "timed_out", "startup_failure") else "other"


class PipelineFeed:
    """GitHub's latest runs, refreshed in the background so a slow GitHub never delays the page."""

    def __init__(self, fetch=fetch_json, clock=time.time):
        self.fetch, self.clock = fetch, clock
        self.lock = threading.Lock()
        self.runs, self.ok, self.next_try, self.busy = {}, None, 0, False

    def refresh(self):
        ok = True
        for repo in REPOS:
            try:
                reply = self.fetch(f"https://api.github.com/repos/{repo}/actions/runs?per_page=6")
                short = repo.split("/")[1]
                self.runs[repo] = [{
                    "name": f"{short} · {run['name']} #{run['run_number']}",
                    "result": run_result(run),
                    "updated": run["updated_at"],
                    "url": run["html_url"] if run["html_url"].startswith("https://github.com/") else None,
                } for run in reply["workflow_runs"]]
            except (OSError, ValueError, KeyError, TypeError) as error:
                print(f"GitHub runs for {repo} not read: {error}", file=sys.stderr)
                ok = False
        with self.lock:
            self.ok, self.busy = ok, False

    def read(self):
        """-> (state, runs): state is "ok", "error" or "loading"; runs keeps the last good answer."""
        with self.lock:
            if not self.busy and self.clock() >= self.next_try:
                self.busy, self.next_try = True, self.clock() + GITHUB_TTL
                threading.Thread(target=self.refresh, daemon=True).start()
            state = "loading" if self.ok is None else "ok" if self.ok else "error"
        runs = sorted((r for repo in list(self.runs.values()) for r in repo), key=lambda r: r["updated"], reverse=True)
        return state, runs[:6]


class State:
    def __init__(self, prom, feed, clock=time.time):
        self.prom, self.feed, self.clock = prom, feed, clock
        self.lock = threading.Lock()
        self.cached, self.expires = None, 0
        self.graph_lock = threading.Lock()
        self.graphs = {}  # range name -> (expires, answer)

    def graph(self, name):
        with self.graph_lock:
            expires, answer = self.graphs.get(name, (0, None))
            if answer is None or self.clock() >= expires:
                try:
                    answer = {**graph_state(self.prom, name, int(self.clock())), "source": "ok"}
                except (OSError, ValueError, KeyError, TypeError) as error:
                    print(f"Prometheus not read: {error}", file=sys.stderr)
                    answer = {"range": name, "seconds": GRAPH_RANGES[name][0], "series": {}, "source": "error"}
                self.graphs[name] = (self.clock() + GRAPH_TTL, answer)
            return answer

    def get(self):
        with self.lock:
            if self.cached is None or self.clock() >= self.expires:
                self.cached = self.build()
                self.expires = self.clock() + STATE_TTL
            cluster = self.cached
        github, runs = self.feed.read()
        return {**cluster, "runs": runs, "sources": {**cluster["sources"], "github": github}}

    def build(self):
        now = int(self.clock())
        try:
            vms = vm_state(self.prom)
            pods = pod_state(self.prom, now)
            status = status_state(self.prom)
            data = {"vms": vms, "usage": usage_state(self.prom, now), "pods": pods,
                    "apps": app_state(self.prom, pods), "alerts": alerts(vms, status, scaling_events(self.prom, now)),
                    "topology": topology_state(self.prom)}
            source = "ok"
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f"Prometheus not read: {error}", file=sys.stderr)
            data = {"vms": [], "usage": [], "pods": [], "apps": [], "topology": None,
                    "alerts": [{"text": "▲ Prometheus can't be read: no live data", "warn": True}]}
            source = "error"
        return {"generated": now, "sources": {"prometheus": source}, **data}


class Handler(SimpleHTTPRequestHandler):
    timeout = 10  # drop clients that stall
    extensions_map = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
                      ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml", ".woff2": "font/woff2",
                      ".txt": "text/plain; charset=utf-8", "": "application/octet-stream"}

    def __init__(self, *args, state, **kwargs):
        self.state = state
        super().__init__(*args, directory=str(STATIC), **kwargs)

    def version_string(self):
        return "homelab-dashboard"

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; base-uri 'none'; form-action 'none'; "
                                                    "frame-ancestors 'none'")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/api/state":
            self.send_json(self.state.get())
        elif url.path == "/api/graph":
            name = urllib.parse.parse_qs(url.query).get("range", [""])[0]
            if name in GRAPH_RANGES:
                self.send_json(self.state.graph(name))
            else:
                self.send_error(400, "Unknown range")
        else:
            super().do_GET()

    def send_json(self, data):
        body = json.dumps(data, allow_nan=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def list_directory(self, path):
        self.send_error(404)

    def log_request(self, code="-", size="-"):
        # Every open browser asks every few seconds: only problems are worth a log line.
        if not str(code).startswith(("2", "3")):
            super().log_request(code, size)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--prometheus", default="http://127.0.0.1:9090")
    args = parser.parse_args()
    state = State(Prometheus(args.prometheus), PipelineFeed())
    with ThreadingHTTPServer((args.bind, args.port), partial(Handler, state=state)) as server:
        print(f"Dashboard on http://{args.bind}:{args.port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()

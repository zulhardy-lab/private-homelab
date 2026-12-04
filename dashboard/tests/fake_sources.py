"""Made-up Prometheus and GitHub answers, for the tests and for looking at the page without a homelab.

python3 dashboard/tests/fake_sources.py   serves the dashboard on http://127.0.0.1:8123 with this data.
"""
import math
import sys
import urllib.parse
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path

NOW = 1_800_000_000
GIB = 2**30
VM_FIGURES = {"master01": (4, 2.0, 0.20), "k8s01": (2, 1.7, 0.45), "k8s02": (2, 1.0, 0.10)}  # RAM, used, CPU
PODS = [  # namespace, pod, node, running, restarts
    ("kube-system", "coredns-x", "master01", True, 0),
    ("hpa-demo-uat", "hpa-demo-a", "k8s01", True, 2),
    ("hpa-demo-prd", "hpa-demo-b", "k8s02", True, 0),
    ("kube-system", "helm-install-done", "master01", False, 0),
]


class FakeSources:
    def __init__(self, now=NOW, down=(), sealed=0, status_age=10, prometheus_fails=False):
        self.now, self.down, self.sealed, self.status_age = now, down, sealed, status_age
        self.prometheus_fails, self.github_fails, self.prometheus_calls = prometheus_fails, False, 0
        self.wave = False
        self.pods = list(PODS) + [("hpa-demo-uat", "hpa-demo-new", "", "Pending", 0)]
        self.nodes = {name: 1 for name in VM_FIGURES}

    def fetch(self, url, timeout=5):
        parts = urllib.parse.urlsplit(url)
        if parts.netloc == "api.github.com":
            return self.github(parts.path)
        self.prometheus_calls += 1
        if self.prometheus_fails:
            raise OSError("connection refused")
        params = dict(urllib.parse.parse_qsl(parts.query))
        if parts.path.endswith("query_range"):
            result = self.range(params["query"], int(params["start"]), int(params["end"]), int(params["step"]))
        else:
            result = [{"metric": m, "value": [self.now, str(v)]} for m, v in self.instant(params["query"])]
        return {"status": "success", "data": {"result": result}}

    def instant(self, query):
        vms = VM_FIGURES.items()
        if query.startswith("up{"):
            return [({"instance": n}, 0 if n in self.down else 1) for n, _ in vms]
        if query == "node_memory_MemTotal_bytes":
            return [({"instance": n}, ram * GIB) for n, (ram, _, _) in vms]
        if query == "node_memory_MemAvailable_bytes":
            return [({"instance": n}, (ram - used) * GIB) for n, (ram, used, _) in vms]
        if query.startswith("node_filesystem_size"):
            return [({"instance": n}, 40 * GIB) for n, _ in vms]
        if query.startswith("node_filesystem_avail"):
            return [({"instance": n}, 30 * GIB) for n, _ in vms]
        if query.startswith("time() - node_textfile"):
            return [({"instance": "master01"}, self.status_age)]
        if query == "homelab_openbao_sealed":
            return [({}, self.sealed)]
        if query == "homelab_runner_service_up":
            return [({}, 1)]
        if "node_cpu_seconds_total" in query and query.startswith("count"):
            return [({"instance": n}, 4) for n, _ in vms]
        if "node_cpu_seconds_total" in query:
            return [({"instance": n}, cpu) for n, (_, _, cpu) in vms]
        if query == "kube_ingress_path":
            return [({"namespace": "hpa-demo-uat", "host": "hpa-demo.192.168.0.111.nip.io", "path": "/"}, 1),
                    ({"namespace": "hpa-demo-prd", "host": "bad host/<script>", "path": "/"}, 1)]
        if query == "kube_node_info":
            return [({"node": n}, 1) for n in self.nodes]
        if query.startswith("kube_node_status_condition"):
            return [({"node": n}, ready) for n, ready in self.nodes.items()]
        rows = [({"namespace": ns, "pod": pod, "node": node}, running, restarts)
                for ns, pod, node, running, restarts in self.pods]
        if "Running|Pending" in query:
            return [(m, 1) for m, running, _ in rows if running]
        if query.startswith("kube_pod_status_ready"):
            return [(m, 1) for m, running, _ in rows if running is True]
        if query == "kube_pod_info":
            return [(m, 1) for m, _, _ in rows]
        if query.startswith("kube_pod_status_phase"):
            return [(m, 1) for m, running, _ in rows if running is True]
        if "restarts_total" in query:
            return [(m, restarts) for m, _, restarts in rows]
        if query == "kube_pod_created":
            return [(m, self.now - 3600) for m, _, _ in rows]
        raise AssertionError(f"unexpected query {query}")

    def range(self, query, start, end, step):
        times = range(start, end + 1, step)
        if query.startswith("kube_horizontalpodautoscaler"):
            values = [[t, "1" if t < end - 600 else "3"] for t in times]
            return [{"metric": {"namespace": "hpa-demo-uat"}, "values": values}]
        if "by (instance)" in query or query.startswith("1 - node_"):
            def share(ram, used, cpu):
                return used / ram if "MemAvailable" in query else 0.25 if "filesystem" in query else cpu

            # A small wave, so the graph visibly moves when looked at with made-up data.
            return [{"metric": {"instance": n},
                     "values": [[t, str(round(share(*figures) + 0.02 * math.sin(t / (step * 3) + i), 4)
                                        if self.wave else share(*figures))] for t in times]}
                    for i, (n, figures) in enumerate(VM_FIGURES.items())]
        return [{"metric": {}, "values": [[t, str(0.1 + (t // 3600 % 24) / 40)] for t in times]}]

    def github(self, path):
        if self.github_fails:
            raise OSError("no route to host")
        homelab = path.startswith("/repos/zulhardy-lab/homelab-V2/")
        return {"workflow_runs": [{
            "name": "homelab" if homelab else "apps", "run_number": 1 if homelab else 2,
            "status": "completed" if homelab else "waiting", "conclusion": "success" if homelab else None,
            "updated_at": "2026-11-30T08:00:00Z" if homelab else "2026-11-30T09:00:00Z",
            "html_url": "https://github.com/zulhardy-lab/example",
        }]}


if __name__ == "__main__":
    import time

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import server

    fake = FakeSources(now=int(time.time()))
    fake.wave = True
    clock = time.time

    def live_clock():
        fake.now = int(clock())
        return clock()

    state = server.State(server.Prometheus("http://prom", fake.fetch), server.PipelineFeed(fake.fetch), live_clock)
    print("Made-up data on http://127.0.0.1:8123", flush=True)
    ThreadingHTTPServer(("127.0.0.1", 8123), partial(server.Handler, state=state)).serve_forever()

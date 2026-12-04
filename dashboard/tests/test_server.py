"""The server against a stand-in Prometheus and GitHub: no network needed."""
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server  # noqa: E402
import fake_sources  # noqa: E402
from fake_sources import NOW, FakeSources  # noqa: E402


def build(**changes):
    fake = FakeSources(**changes)
    state = server.State(server.Prometheus("http://prom", fake.fetch), server.PipelineFeed(fake.fetch, lambda: NOW),
                         lambda: NOW)
    return fake, state


class StateTests(unittest.TestCase):
    def test_vm_figures(self):
        vms = {vm["name"]: vm for vm in build()[1].get()["vms"]}
        self.assertEqual([True, True, True], [vm["up"] for vm in vms.values()])
        self.assertEqual((2.0, 4.0), (vms["master01"]["ramUsed"], vms["master01"]["ramTotal"]))
        self.assertEqual(25, vms["master01"]["diskPct"])
        self.assertEqual((20.0, 4), (vms["master01"]["cpu"], vms["master01"]["cores"]))
        self.assertEqual(10.0, vms["master01"]["diskUsed"])

    def test_a_new_worker_appears_by_itself_in_natural_order(self):
        with mock.patch.dict(fake_sources.VM_FIGURES, {"k8s10": (2, 1.0, 0.1), "k8s03": (2, 1.0, 0.1)}):
            state = build()[1]
            self.assertEqual(["master01", "k8s01", "k8s02", "k8s03", "k8s10"], [v["name"] for v in state.get()["vms"]])
            self.assertEqual(["master01", "k8s01", "k8s02", "k8s03", "k8s10"], list(state.graph("live")["series"]["cpu"]))

    def test_a_removed_worker_disappears(self):
        with mock.patch.dict(fake_sources.VM_FIGURES) as figures:
            del figures["k8s02"]
            self.assertEqual(["master01", "k8s01"], [v["name"] for v in build()[1].get()["vms"]])

    def test_only_running_pods_apps_first(self):
        pods = build()[1].get()["pods"]
        self.assertEqual(["hpa-demo-prd", "hpa-demo-uat", "kube-system"], [p["namespace"] for p in pods])
        self.assertEqual((2, 3600), (pods[1]["restarts"], pods[1]["age"]))

    def test_topology_has_nodes_and_running_or_starting_pods(self):
        topology = build(down=())[1].get()["topology"]
        self.assertEqual([("k8s01", True), ("k8s02", True), ("master01", True)],
                         [(n["name"], n["ready"]) for n in topology["nodes"]])
        pods = {p["name"]: (p["node"], p["ready"]) for p in topology["pods"]}
        self.assertEqual(("k8s01", True), pods["hpa-demo-a"])
        self.assertEqual(("", False), pods["hpa-demo-new"], "a pending pod is shown as not ready")
        self.assertNotIn("helm-install-done", pods, "a finished pod is not shown")

    def test_node_not_ready(self):
        fake, state = build()
        fake.nodes["k8s01"] = 0
        ready = {n["name"]: n["ready"] for n in state.get()["topology"]["nodes"]}
        self.assertEqual({"k8s01": False, "master01": True, "k8s02": True}, ready)

    def test_topology_is_unknown_when_the_cluster_cannot_be_read(self):
        fake, state = build()
        fake.nodes = {}
        self.assertIsNone(state.get()["topology"])

    def test_app_links_come_from_ingresses_and_reject_odd_hosts(self):
        apps = build()[1].get()["apps"]
        self.assertEqual("http://hpa-demo.192.168.0.111.nip.io", apps[0]["uat"]["url"])
        self.assertEqual(1, apps[0]["prd"]["pods"])
        self.assertIsNone(apps[0]["prd"]["url"], "a host with other characters must not become a link")

    def test_alerts(self):
        texts = [a["text"] for a in build()[1].get()["alerts"]]
        self.assertIn("▲ k8s01 memory 85%", texts)
        self.assertIn("● OpenBao sealed: no", texts)
        self.assertIn("● runner service: up", texts)
        self.assertIn("● hpa-demo-uat scaled 1 → 3 pods", texts)

    def test_old_status_file_is_unknown_not_healthy(self):
        texts = [a["text"] for a in build(status_age=600)[1].get()["alerts"]]
        self.assertIn("▲ OpenBao status unknown", texts)
        self.assertIn("▲ runner status unknown", texts)

    def test_vm_down_and_vault_sealed(self):
        texts = [a["text"] for a in build(down=("k8s02",), sealed=1)[1].get()["alerts"]]
        self.assertIn("▲ k8s02 is down", texts)
        self.assertIn("▲ OpenBao is sealed", texts)

    def test_prometheus_failure_gives_no_data(self):
        state = build(prometheus_fails=True)[1].get()
        self.assertEqual("error", state["sources"]["prometheus"])
        self.assertEqual([], state["vms"])
        self.assertIsNone(state["topology"])
        self.assertTrue(state["alerts"][0]["warn"])

    def test_answer_is_cached(self):
        fake, state = build()
        state.get()
        first = fake.prometheus_calls
        state.get()
        self.assertEqual(first, fake.prometheus_calls)


class GraphTests(unittest.TestCase):
    def test_every_range_has_all_metrics_for_all_vms(self):
        state = build()[1]
        for name, points in (("live", 13), ("15", 61), ("30", 61), ("60", 61)):
            with self.subTest(range=name):
                graph = state.graph(name)
                self.assertEqual(("ok", name), (graph["source"], graph["range"]))
                self.assertEqual({"cpu", "mem", "disk"}, set(graph["series"]))
                for metric in graph["series"].values():
                    self.assertEqual([points] * 3, [len(v) for v in metric.values()])
        self.assertEqual((20.0, 50.0, 25.0),
                         tuple(graph["series"][m]["master01"][-1] for m in ("cpu", "mem", "disk")))

    def test_answer_is_cached_per_range(self):
        fake, state = build()
        state.graph("live")
        first = fake.prometheus_calls
        state.graph("live")
        self.assertEqual(first, fake.prometheus_calls)
        state.graph("15")
        self.assertGreater(fake.prometheus_calls, first)

    def test_prometheus_failure_gives_no_series(self):
        graph = build(prometheus_fails=True)[1].graph("live")
        self.assertEqual(("error", {}), (graph["source"], graph["series"]))


class PipelineTests(unittest.TestCase):
    def test_runs_are_merged_newest_first(self):
        fake = FakeSources()
        feed = server.PipelineFeed(fake.fetch, lambda: NOW)
        feed.refresh()
        state, runs = feed.read()
        self.assertEqual("ok", state)
        self.assertEqual(["devops-projects · apps #2", "homelab-V2 · homelab #1"], [r["name"] for r in runs])
        self.assertEqual(["waiting", "ok"], [r["result"] for r in runs])

    def test_failure_keeps_the_last_answer(self):
        fake = FakeSources()
        feed = server.PipelineFeed(fake.fetch, lambda: NOW)
        feed.refresh()
        fake.github_fails = True
        feed.refresh()
        state, runs = feed.read()
        self.assertEqual(("error", 2), (state, len(runs)))


class HttpTests(unittest.TestCase):
    def setUp(self):
        handler = partial(server.Handler, state=build()[1])
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)

    def get(self, path):
        return urllib.request.urlopen(f"http://127.0.0.1:{self.http.server_port}{path}", timeout=5)

    def test_page_and_state(self):
        with self.get("/") as page:
            self.assertIn(b"<title>Homelab</title>", page.read())
        with self.get("/api/state") as reply:
            self.assertEqual("application/json", reply.headers["Content-Type"])
            self.assertIn("default-src 'self'", reply.headers["Content-Security-Policy"])
            self.assertEqual(3, len(json.load(reply)["vms"]))

    def test_graph_takes_only_known_ranges(self):
        with self.get("/api/graph?range=live") as reply:
            self.assertEqual("live", json.load(reply)["range"])
        for path in ("/api/graph", "/api/graph?range=1", "/api/graph?range=1h%22"):
            with self.subTest(path=path), self.assertRaises(urllib.error.HTTPError) as caught:
                self.get(path)
            self.assertEqual(400, caught.exception.code)
            caught.exception.close()

    def test_nothing_outside_static_is_served(self):
        for path in ("/fonts/", "/../server.py", "/%2e%2e/server.py", "/nope"):
            with self.subTest(path=path), self.assertRaises(urllib.error.HTTPError) as caught:
                self.get(path)
            self.assertEqual(404, caught.exception.code)
            caught.exception.close()


if __name__ == "__main__":
    unittest.main()

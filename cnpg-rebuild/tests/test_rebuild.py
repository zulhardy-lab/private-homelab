"""The rebuild decision and its API calls, against hand-made cluster state: no cluster needed."""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import rebuild  # noqa: E402

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
DELAY = timedelta(minutes=10)
MASTER_TAINT = {"key": "node-role.kubernetes.io/control-plane", "effect": "NoSchedule"}


def ts(delta: timedelta) -> str:
    return (NOW - delta).strftime("%Y-%m-%dT%H:%M:%SZ")


def node(name, ready=True, since=timedelta(hours=1), taints=None, unschedulable=False):
    spec = {"taints": taints} if taints else {}
    if unschedulable:
        spec["unschedulable"] = True
    return {"metadata": {"name": name}, "spec": spec,
            "status": {"conditions": [{"type": "Ready", "status": "True" if ready else "Unknown",
                                       "lastTransitionTime": ts(since)}]}}


def cluster(name="quiz-pg", ns="quiz-uat", instances=2, primary="quiz-pg-2", target=None):
    return {"metadata": {"name": name, "namespace": ns}, "spec": {"instances": instances},
            "status": {"currentPrimary": primary, "targetPrimary": target or primary}}


def pod(name, node_name, ready=True, cluster_name="quiz-pg"):
    return {"metadata": {"name": name, "labels": {"cnpg.io/cluster": cluster_name, "cnpg.io/instanceName": name}},
            "spec": {"nodeName": node_name},
            "status": {"conditions": [{"type": "Ready", "status": "True" if ready else "False"}]}}


def pvc(name, instance, cluster_name="quiz-pg"):
    return {"metadata": {"name": name, "labels": {"cnpg.io/cluster": cluster_name, "cnpg.io/instanceName": instance}}}


def nodes(k8s01_down_for=timedelta(minutes=11), extra=None):
    down = node("k8s01", ready=False, since=k8s01_down_for)
    return [node("master01", taints=[MASTER_TAINT]), down, node("k8s02"), node("k8s03")] + (extra or [])


def state(cl=None, pods=None, pvcs=None):
    cl = cl or cluster()
    key = (cl["metadata"]["namespace"], cl["metadata"]["name"])
    return [cl], {key: pods if pods is not None else [pod("quiz-pg-1", "k8s01", ready=False),
                                                       pod("quiz-pg-2", "k8s02")]}, \
        {key: pvcs if pvcs is not None else [pvc("quiz-pg-1", "quiz-pg-1"), pvc("quiz-pg-2", "quiz-pg-2")]}


def plan(node_list=None, **kw):
    clusters, pods, pvcs = state(**kw)
    return rebuild.plan(node_list or nodes(), clusters, pods, pvcs, NOW, DELAY)


class PlanTests(unittest.TestCase):
    def test_lost_standby_is_rebuilt_after_the_delay(self):
        (action,) = plan()
        self.assertEqual((action.namespace, action.cluster, action.instance, action.node),
                         ("quiz-uat", "quiz-pg", "quiz-pg-1", "k8s01"))
        self.assertEqual(action.pvcs, ["quiz-pg-1"])

    def test_wal_volume_is_removed_too(self):
        (action,) = plan(pvcs=[pvc("quiz-pg-1", "quiz-pg-1"), pvc("quiz-pg-1-wal", "quiz-pg-1"),
                               pvc("quiz-pg-2", "quiz-pg-2")])
        self.assertEqual(action.pvcs, ["quiz-pg-1", "quiz-pg-1-wal"])

    def test_nothing_before_the_delay(self):
        self.assertEqual(plan(nodes(k8s01_down_for=timedelta(minutes=9))), [])

    def test_nothing_when_every_node_is_ready(self):
        all_ready = [node("master01", taints=[MASTER_TAINT]), node("k8s01"), node("k8s02"), node("k8s03")]
        self.assertEqual(plan(all_ready), [])

    def test_never_the_primary(self):
        # The failover has not happened (e.g. the operator was on the lost worker too): the lost copy is the primary.
        self.assertEqual(plan(cl=cluster(primary="quiz-pg-1")), [])

    def test_nothing_during_a_failover_or_switchover(self):
        self.assertEqual(plan(cl=cluster(primary="quiz-pg-2", target="quiz-pg-3")), [])

    def test_nothing_without_a_ready_primary(self):
        self.assertEqual(plan(pods=[pod("quiz-pg-1", "k8s01", ready=False), pod("quiz-pg-2", "k8s02", ready=False)]),
                         [])

    def test_nothing_when_the_primary_is_also_on_a_lost_node(self):
        both_down = [node("master01", taints=[MASTER_TAINT]), node("k8s01", ready=False, since=DELAY * 2),
                     node("k8s02", ready=False, since=DELAY * 2), node("k8s03")]
        self.assertEqual(plan(both_down), [])

    def test_nothing_without_a_free_worker(self):
        # k8s03 already holds a copy: a new one could not be placed (copies never share a worker).
        self.assertEqual(plan(pods=[pod("quiz-pg-1", "k8s01", ready=False), pod("quiz-pg-2", "k8s02"),
                                    pod("quiz-pg-3", "k8s03")], cl=cluster(instances=3)), [])

    def test_tainted_or_cordoned_workers_are_not_free(self):
        cordoned = [node("master01", taints=[MASTER_TAINT]), node("k8s01", ready=False, since=DELAY * 2),
                    node("k8s02"), node("k8s03", unschedulable=True)]
        self.assertEqual(plan(cordoned), [])
        tainted = cordoned[:3] + [node("k8s03", taints=[{"key": "x", "effect": "NoExecute"}])]
        self.assertEqual(plan(tainted), [])
        prefer = cordoned[:3] + [node("k8s03", taints=[{"key": "x", "effect": "PreferNoSchedule"}])]
        self.assertEqual(len(plan(prefer)), 1)

    def test_single_instance_clusters_are_left_alone(self):
        self.assertEqual(plan(cl=cluster(instances=1, primary="quiz-pg-1"),
                              pods=[pod("quiz-pg-1", "k8s01", ready=False)]), [])

    def test_at_most_one_rebuild_per_cluster_per_run(self):
        four_workers = nodes(extra=[node("k8s04", ready=False, since=DELAY * 2), node("k8s05")])
        actions = plan(four_workers, cl=cluster(instances=3),
                       pods=[pod("quiz-pg-1", "k8s01", ready=False), pod("quiz-pg-2", "k8s02"),
                             pod("quiz-pg-3", "k8s04", ready=False)])
        self.assertEqual(len(actions), 1)

    def test_each_cluster_gets_its_own_rebuild(self):
        uat, prd = cluster(ns="quiz-uat"), cluster(ns="quiz-prd")
        pods = [pod("quiz-pg-1", "k8s01", ready=False), pod("quiz-pg-2", "k8s02")]
        pvcs = [pvc("quiz-pg-1", "quiz-pg-1")]
        actions = rebuild.plan(nodes(), [uat, prd], {("quiz-uat", "quiz-pg"): pods, ("quiz-prd", "quiz-pg"): pods},
                               {("quiz-uat", "quiz-pg"): pvcs, ("quiz-prd", "quiz-pg"): pvcs}, NOW, DELAY)
        self.assertEqual(sorted(a.namespace for a in actions), ["quiz-prd", "quiz-uat"])

    def test_missing_ready_condition_counts_as_not_down(self):
        # A node that has never reported has no lastTransitionTime to measure from: never act on it.
        odd = nodes()
        odd[1]["status"]["conditions"] = []
        self.assertEqual(plan(odd), [])


class FakeApi:
    def __init__(self, cluster_state):
        self.state = cluster_state
        self.calls = []

    def get(self, path):
        self.calls.append(("GET", path))
        return self.state[path]

    def delete(self, path, body=None):
        self.calls.append(("DELETE", path, body))


class RunTests(unittest.TestCase):
    def api(self):
        clusters, pods, pvcs = state()
        key = ("quiz-uat", "quiz-pg")
        selector = "?labelSelector=cnpg.io%2Fcluster%3Dquiz-pg%2Ccnpg.io%2FpodRole%3Dinstance"
        return FakeApi({
            "/api/v1/nodes": {"items": nodes()},
            "/apis/postgresql.cnpg.io/v1/clusters": {"items": clusters},
            "/api/v1/namespaces/quiz-uat/pods" + selector: {"items": pods[key]},
            "/api/v1/namespaces/quiz-uat/persistentvolumeclaims?labelSelector=cnpg.io%2Fcluster%3Dquiz-pg":
                {"items": pvcs[key]},
        })

    def test_deletes_the_volume_then_the_stuck_pod(self):
        api = self.api()
        self.assertEqual(rebuild.run(api, NOW, DELAY, dry_run=False), 1)
        deletes = [c for c in api.calls if c[0] == "DELETE"]
        self.assertEqual(deletes, [
            ("DELETE", "/api/v1/namespaces/quiz-uat/persistentvolumeclaims/quiz-pg-1", None),
            ("DELETE", "/api/v1/namespaces/quiz-uat/pods/quiz-pg-1", {"gracePeriodSeconds": 0}),
        ])

    def test_dry_run_deletes_nothing(self):
        api = self.api()
        self.assertEqual(rebuild.run(api, NOW, DELAY, dry_run=True), 1)
        self.assertFalse([c for c in api.calls if c[0] == "DELETE"])


class SettingsTests(unittest.TestCase):
    def test_delay_from_environment(self):
        self.assertEqual(rebuild.delay_from_env({"REBUILD_AFTER_SECONDS": "600"}), timedelta(minutes=10))
        self.assertEqual(rebuild.delay_from_env({}), timedelta(minutes=10))

    def test_delay_below_five_minutes_is_refused(self):
        # A rebuild copies the whole database: never for a worker that is just rebooting.
        with self.assertRaises(ValueError):
            rebuild.delay_from_env({"REBUILD_AFTER_SECONDS": "60"})


if __name__ == "__main__":
    unittest.main()

"""Rebuild a CloudNativePG standby lost with its worker, once the worker has been down for a while.

Each instance of a CloudNativePG Cluster keeps its data on its own worker (local-path). When a worker goes down, the
operator promotes a standby if needed, but it never replaces the lost copy: it waits for the worker to come back
(spec.nodeMaintenanceWindow.reusePVC, default true). Until then the Cluster runs on one copy fewer.

Run every minute by the CronJob cnpg-rebuild (ansible/files/k8s/cnpg-rebuild.yaml). For each Cluster with 2 or more
instances, if an instance's worker has been NotReady for REBUILD_AFTER_SECONDS (default 600, at least 300), it
deletes that instance's PVCs, then force-deletes its pod (stuck Terminating on the lost worker). The operator then
sees one instance missing and creates a new one on a free worker, cloned from the primary. It acts only when:
  - the lost instance is not the primary, and no failover or switchover is in progress;
  - the primary's pod is Ready, on a Ready worker;
  - a Ready, schedulable worker holds no instance of that Cluster (a new copy can be placed);
and at most once per Cluster per run. Docs: docs/POSTGRES.md, "Rebuilding a lost copy".

Python standard library only. Talks to the API with the pod's ServiceAccount token.
"""
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

SA_DIR = "/var/run/secrets/kubernetes.io/serviceaccount"
DEFAULT_DELAY = timedelta(minutes=10)
MIN_DELAY = timedelta(minutes=5)
BLOCKING_TAINTS = {"NoSchedule", "NoExecute"}


@dataclass
class Action:
    namespace: str
    cluster: str
    instance: str
    node: str
    pvcs: list[str] = field(default_factory=list)


def _condition(obj: dict, kind: str) -> dict | None:
    for cond in obj.get("status", {}).get("conditions") or []:
        if cond.get("type") == kind:
            return cond
    return None


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def node_is_ready(node: dict) -> bool:
    cond = _condition(node, "Ready")
    return cond is not None and cond.get("status") == "True"


def node_down_for(node: dict, now: datetime) -> timedelta | None:
    """How long the node has not been Ready, or None if it is Ready (or has never reported)."""
    cond = _condition(node, "Ready")
    if cond is None or cond.get("status") == "True" or not cond.get("lastTransitionTime"):
        return None
    return now - _parse_time(cond["lastTransitionTime"])


def node_is_schedulable(node: dict) -> bool:
    spec = node.get("spec", {})
    if spec.get("unschedulable"):
        return False
    return not any(t.get("effect") in BLOCKING_TAINTS for t in spec.get("taints") or [])


def pod_is_ready(pod: dict) -> bool:
    cond = _condition(pod, "Ready")
    return cond is not None and cond.get("status") == "True"


def plan(nodes: list[dict], clusters: list[dict], pods: dict, pvcs: dict, now: datetime,
         delay: timedelta) -> list[Action]:
    """What to rebuild. pods and pvcs map (namespace, cluster) to that Cluster's instance pods and PVCs."""
    ready = {n["metadata"]["name"] for n in nodes if node_is_ready(n)}
    schedulable = {n["metadata"]["name"] for n in nodes if node_is_ready(n) and node_is_schedulable(n)}
    lost = {n["metadata"]["name"] for n in nodes if (node_down_for(n, now) or timedelta(0)) >= delay}

    actions = []
    for cl in clusters:
        ns, name = cl["metadata"]["namespace"], cl["metadata"]["name"]
        status = cl.get("status", {})
        primary = status.get("currentPrimary")
        if cl.get("spec", {}).get("instances", 1) < 2 or not primary or status.get("targetPrimary") != primary:
            continue
        instance_pods = pods.get((ns, name), [])
        by_name = {p["metadata"]["name"]: p for p in instance_pods}
        primary_pod = by_name.get(primary)
        if primary_pod is None or not pod_is_ready(primary_pod) or primary_pod["spec"].get("nodeName") not in ready:
            continue
        occupied = {p["spec"].get("nodeName") for p in instance_pods}
        if not schedulable - occupied:
            continue
        for p in sorted(instance_pods, key=lambda p: p["metadata"]["name"]):
            pod_name, node_name = p["metadata"]["name"], p["spec"].get("nodeName")
            if pod_name == primary or node_name not in lost:
                continue
            claims = sorted(c["metadata"]["name"] for c in pvcs.get((ns, name), [])
                            if c["metadata"].get("labels", {}).get("cnpg.io/instanceName") == pod_name)
            actions.append(Action(ns, name, pod_name, node_name, claims))
            break
    return actions


def _selector(**labels: str) -> str:
    return "?labelSelector=" + urllib.parse.quote(",".join(f"{k}={v}" for k, v in labels.items()), safe="")


def run(api, now: datetime, delay: timedelta, dry_run: bool) -> int:
    nodes = api.get("/api/v1/nodes")["items"]
    clusters = api.get("/apis/postgresql.cnpg.io/v1/clusters")["items"]
    pods, pvcs = {}, {}
    lost = [n for n in nodes if (node_down_for(n, now) or timedelta(0)) >= delay]
    if lost:  # only look closer when a worker has been down long enough
        for cl in clusters:
            ns, name = cl["metadata"]["namespace"], cl["metadata"]["name"]
            pods[(ns, name)] = api.get(f"/api/v1/namespaces/{ns}/pods"
                                       + _selector(**{"cnpg.io/cluster": name, "cnpg.io/podRole": "instance"}))["items"]
            pvcs[(ns, name)] = api.get(f"/api/v1/namespaces/{ns}/persistentvolumeclaims"
                                       + _selector(**{"cnpg.io/cluster": name}))["items"]
    actions = plan(nodes, clusters, pods, pvcs, now, delay)
    for a in actions:
        log("rebuild" if not dry_run else "would rebuild", namespace=a.namespace, cluster=a.cluster,
            instance=a.instance, node=a.node, pvcs=a.pvcs)
        if dry_run:
            continue
        # PVCs first: if the pod went first, the operator would recreate it on the same PVC, on the lost worker.
        for claim in a.pvcs:
            api.delete(f"/api/v1/namespaces/{a.namespace}/persistentvolumeclaims/{claim}")
        # The pod is stuck Terminating on a worker that can't confirm it stopped: remove it without waiting.
        api.delete(f"/api/v1/namespaces/{a.namespace}/pods/{a.instance}", {"gracePeriodSeconds": 0})
    if not actions:
        log("nothing to rebuild", lost_nodes=[n["metadata"]["name"] for n in lost])
    return len(actions)


def delay_from_env(env: dict) -> timedelta:
    delay = timedelta(seconds=int(env.get("REBUILD_AFTER_SECONDS", DEFAULT_DELAY.total_seconds())))
    if delay < MIN_DELAY:
        raise ValueError(f"REBUILD_AFTER_SECONDS must be at least {int(MIN_DELAY.total_seconds())}")
    return delay


def log(message: str, **fields) -> None:
    print(json.dumps({"msg": message, **fields}), flush=True)


class InClusterApi:
    def __init__(self, sa_dir: str = SA_DIR):
        host, port = os.environ["KUBERNETES_SERVICE_HOST"], os.environ["KUBERNETES_SERVICE_PORT"]
        self.base = f"https://{host}:{port}"
        with open(f"{sa_dir}/token", encoding="utf-8") as f:
            self.token = f.read().strip()
        self.ctx = ssl.create_default_context(cafile=f"{sa_dir}/ca.crt")

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Authorization": f"Bearer {self.token}",
                                              "Content-Type": "application/json", "Accept": "application/json"})
        with urllib.request.urlopen(req, context=self.ctx, timeout=20) as resp:
            return json.loads(resp.read() or b"{}")

    def get(self, path: str) -> dict:
        return self._request("GET", path)

    def delete(self, path: str, body: dict | None = None) -> None:
        try:
            self._request("DELETE", path, body)
        except urllib.error.HTTPError as err:
            if err.code != 404:  # already gone: what we wanted
                raise


def main() -> int:
    delay = delay_from_env(os.environ)
    dry_run = os.environ.get("DRY_RUN", "") == "1"
    run(InClusterApi(), datetime.now(timezone.utc), delay, dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())

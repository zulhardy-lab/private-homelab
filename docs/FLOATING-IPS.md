# Floating IPs for web traffic (keepalived)

Apps are reached at `<app>.<address>.nip.io`. Until 2026-12-05 the address was a worker's own IP (UAT k8s01, PRD
k8s02), so when that worker was down the app was unreachable even though its pods had moved to the other workers.
Now each environment has a **floating IP** that is always held by a healthy worker:

| Address | Environment | Worker that takes it first |
|---|---|---|
| `192.168.0.120` | UAT | k8s01 |
| `192.168.0.121` | PRD | k8s02 |

Both are set in `floating_ips` in [`group_vars/all.yml`](../ansible/inventory/group_vars/all.yml). devops-projects'
`scripts/lib/envs.sh` builds each app's address from them.

## How it works

- [`keepalived.yml`](../ansible/playbooks/keepalived.yml) installs keepalived on k8s01–k8s03 from
  [`keepalived.conf.j2`](../ansible/playbooks/templates/keepalived.conf.j2). Each address is one VRRP instance.
  The workers send each other a heartbeat every second over unicast VRRP (IP protocol 112, which the firewall allows
  from the cluster nodes only), and exactly one of them holds the address.
- **Health check:** a worker is healthy while Traefik answers HTTP on its own address
  ([`check-traefik.sh.j2`](../ansible/playbooks/templates/check-traefik.sh.j2); any status counts, e.g. 404).
  After two failed checks (about 6 s), or about 3 s without heartbeats (the worker is off), another worker takes
  the address and announces it on the network.
- Traefik already answers on every worker (Klipper-lb), so whichever worker holds the address can serve every app.
- **nopreempt:** when the first worker comes back, the address stays where it is. It only moves when it has to.

## Apply it (first time, or after changing `floating_ips`)

1. **Check the addresses are free:** `ping -c 2 192.168.0.120` and `ping -c 2 192.168.0.121` from master01 must get
   no answer. They must also be outside the router's DHCP range.
2. **Firewall first, by hand** (the pipeline doesn't run `network.yml`), one worker at a time:
   ```bash
   cd ansible
   ansible-playbook -i inventory/hosts.ini playbooks/network.yml --limit k8s03
   ansible-playbook -i inventory/hosts.ini playbooks/network.yml --limit k8s02
   ansible-playbook -i inventory/hosts.ini playbooks/network.yml --limit k8s01
   ```
3. **Then approve `homelab.yml`.** It runs `keepalived.yml`, which stops with a clear message if step 2 was skipped.
   Every worker must be up: the pipeline stops on an unreachable VM.
4. **Check:** each address answers through Traefik (404 for an unknown host is fine), and shows on one worker:
   ```bash
   curl -s -o /dev/null -w '%{http_code}\n' http://192.168.0.120/
   curl -s -o /dev/null -w '%{http_code}\n' http://192.168.0.121/
   for w in 192.168.0.111 192.168.0.112 192.168.0.113; do ssh "$w" ip -brief address | grep -E '\.12[01]/'; done
   ```
5. Only then switch devops-projects to the new addresses (`scripts/lib/envs.sh`).

## Testing a failover

Shut down the worker that holds `192.168.0.120` (step 4 shows which). Within a few seconds,
`curl http://192.168.0.120/` answers again, from another worker. Apps whose pods were on the lost worker are back
after Kubernetes moves them (about 30 s, `node_failure_toleration_seconds`).

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| An address answers from two workers, or flaps | VRRP heartbeats are blocked: `network.yml` not applied on one worker (`nft list chain inet homelab_fw input` should show `ip protocol vrrp`) |
| No worker holds an address | Every worker fails the health check: Traefik is down (`kubectl -n kube-system get pods -l app.kubernetes.io/name=traefik`). `journalctl -u keepalived` shows `FAULT` |
| Another device stops working when the address is taken | The address was not free. Pick others in `floating_ips` and in devops-projects' `envs.sh` |

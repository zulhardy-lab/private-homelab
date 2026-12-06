# Host firewall and Tailscale

Until now every device on the home network could reach every VM: the Kubernetes API, the kubelets, SSH, the
dashboard. The home network has no VLANs, so the VMs have to protect themselves. This guide covers two things:

- **A firewall on each VM** (nftables): inbound traffic is dropped unless it is on the list below.
- **Tailscale** on each VM: a private network (the *tailnet*) so you can reach the VMs from anywhere without opening
  a single port on your router.

`ansible/playbooks/network.yml` does both. It installs and starts Tailscale but does **not** join the tailnet:
joining needs a login that must never be in this repo.

## Contents

- [What is allowed](#what-is-allowed)
- [Before you start](#before-you-start)
- [Apply it](#apply-it)
- [Join the tailnet](#join-the-tailnet)
- [Tailnet policy](#tailnet-policy)
- [Check that it works](#check-that-it-works)
- [Make SSH tailnet-only](#make-ssh-tailnet-only)
- [Adding a worker](#adding-a-worker)
- [If you are locked out](#if-you-are-locked-out)
- [What this does not cover yet](#what-this-does-not-cover-yet)

## What is allowed

Everything else coming in is dropped. Only traffic **to the VM itself** is filtered; traffic to pods and Services
(including Traefik's ports 80/443 on the workers) is handled by Kubernetes.

| Port | From | Why |
|---|---|---|
| 6443/tcp, 10250/tcp, 8472/udp | The three VMs | Kubernetes API, kubelet, Flannel networking |
| 9100/tcp | master01 | Prometheus reads node_exporter |
| 22/tcp | Home network (step 1), later the VMs only | SSH |
| 80/tcp, 443/tcp | Home network | Web traffic |
| 8080/tcp (master01 only) | Home network | Dashboard |
| 41641/udp | Anyone | Lets Tailscale connect directly |
| Everything | The tailnet (`tailscale0`) | Tailscale's policy decides who may do what |
| Everything | Pods on that VM (`cni0`, `flannel.1`) | Pods reach their node |
| ping, IPv6 neighbour discovery | Anyone | Basic networking |

The home network is `homelab_lan_cidr` and the SSH switch is `firewall_ssh_from_lan`, both in
`ansible/inventory/group_vars/all.yml`.

## Before you start

1. You have a Tailscale account (the free plan is enough). Create the tailnet at <https://login.tailscale.com>.
2. You can reach each VM's **console** (the hypervisor's console window), not only SSH. If a rule is wrong, the
   console is how you get back in.
3. A backup exists (this change was made after one: see the changelog entry).

## Apply it

One VM at a time, workers first, so a mistake never takes out the control plane. Run on master01, in the
repo's `ansible/` folder:

```bash
ansible-playbook -i inventory/hosts.ini playbooks/network.yml --limit k8s02 --check --diff
ansible-playbook -i inventory/hosts.ini playbooks/network.yml --limit k8s02
```

Check the VM is still fine (next section, "Check that it works"), then repeat with `--limit k8s01` and finally
`--limit master01`.

The rules are checked with `nft -c` before they replace `/etc/nftables.conf`; a syntax error stops the playbook and
leaves the old file. The previous file is kept next to it as a dated backup.

## Join the tailnet

Do this on each VM, after the playbook ran there. `--accept-dns=false` keeps Tailscale from replacing the VM's DNS
settings (the cluster's DNS must not change). `--ssh=false` keeps SSH as plain sshd, with your existing keys.
`--netfilter-mode=off` keeps Tailscale from adding its own firewall rules: the playbook already sets this, and `tailscale up`
refuses to run without the flag once it is set. Tailscale's rules break k3s's NetworkPolicy sync (see below).

```bash
sudo tailscale up --hostname=master01 --accept-dns=false --ssh=false --netfilter-mode=off
```

It prints a login link; open it in a browser and approve the machine. Use `--hostname=k8s01` and `--hostname=k8s02` on
the workers. For a scripted join, create a **one-off, tagged auth key** in the Tailscale admin page and type it
yourself; never store it in this repo (use OpenBao if it must be kept).

Install Tailscale on your PC and phone too, signed in to the same account.

## Tailnet policy

The firewall lets the whole tailnet in, so the tailnet's own policy is the lock. In the Tailscale admin page,
**Access controls**, start from something like this (replace the email), then tag the three VMs `tag:homelab`:

```json
{
  "tagOwners": { "tag:homelab": ["you@example.com"] },
  "acls": [
    { "action": "accept", "src": ["you@example.com"], "dst": ["tag:homelab:22,6443,8080,80,443"] }
  ]
}
```

With a policy like this the VMs cannot start connections to each other or to your devices through Tailscale, and
only your own devices reach the listed ports. This is the same idea as the firewall, one layer up, and it scales:
a new node only needs the tag.

## Check that it works

On each VM after applying:

```bash
sudo nft list table inet homelab_fw        # the rules are loaded
systemctl is-enabled nftables              # enabled
systemctl is-active tailscaled             # active
sudo tailscale status                      # lists the other VMs once all have joined
kubectl get nodes                          # on master01: all three Ready
```

From your PC on the home network: the dashboard at `http://192.168.0.110:8080` and your apps still open, and
`ssh` still works. From a device that is **not** on your home network but is on the tailnet (a phone on mobile data):
`ssh <user>@master01` and the dashboard at `http://master01:8080` open.

A port that must now be closed, from your PC: `curl -m 3 https://192.168.0.110:6443` and
`curl -m 3 http://192.168.0.111:9100/metrics` both time out.

Tailscale must not own firewall rules, or k3s cannot update its NetworkPolicy rules. On each VM:

```bash
sudo nft list ruleset 2>/dev/null | grep -c "ts-input"                       # 0
sudo journalctl -u k3s-agent --since "10 minutes ago" --no-pager | grep -c "meta sreg"   # 0 (on master01: -u k3s)
```

If a count is not `0`, check `tailscale debug prefs | grep NetfilterMode` (it must be `0`) and run
`sudo tailscale set --netfilter-mode=off`.

## Make SSH tailnet-only

Only after SSH over Tailscale works from your PC **and** from outside your home network, and a console is open:

1. Set `firewall_ssh_from_lan: false` in `ansible/inventory/group_vars/all.yml`.
2. Apply `network.yml` again, one VM at a time, workers first.

From then on SSH reaches the VMs only through the tailnet (and from the VMs themselves, which Ansible and the
pipeline use).

## Adding a worker

The rules list the VMs from the inventory plus `firewall_extra_node_ips` in `group_vars/all.yml`. The worker added by
hand (`k8s03`, 192.168.0.113) is in that list, so it stays allowed even when the playbook runs with the pipeline's
inventory, which does not know it. To keep it out of the pipeline but still firewalled and on the tailnet, run
`network.yml` against it by hand with your local inventory (the one that lists it).

The rules list the VMs from the inventory. After adding a worker to the inventory, run `network.yml` (all VMs, not
`--limit`) **before** `k3s.yml`, or the new worker is blocked from the API on master01 and cannot join. Then join it to
the tailnet. `docs/AddNodeManual.md` has the full order. Removing a worker: remove it from the inventory and run
`network.yml` again.

## If you are locked out

Use the VM's console, then:

```bash
sudo nft delete table inet homelab_fw      # removes the firewall until the next boot or reload
```

Fix the cause, and apply the playbook again. To go back to the previous rules file: copy the newest
`/etc/nftables.conf.*~` backup over `/etc/nftables.conf`.

## What this does not cover yet

- **Traefik is still reachable from the whole home network** (ports 80/443), because that traffic is forwarded to the
  Traefik pod and not filtered by a host firewall. Making apps tailnet-only needs the Tailscale Kubernetes operator
  or per-app NetworkPolicies; both are separate changes.
- **No NetworkPolicies yet**: any pod can still talk to any pod.
- **No public access**: nothing here opens the router. Public apps would use Cloudflare Tunnel, also separately.

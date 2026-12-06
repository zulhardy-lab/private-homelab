# Adding a worker node by hand

This guide is for you if you want an **extra worker** on top of the homelab's standard layout (master01 plus the workers
k8s01 and k8s02). It is optional. **In the template repository (homelab-V2) the setup stays three VMs**: nothing here is
meant to be merged, and the homelab pipeline does not manage the extra node (see
[What the pipeline will and won't do](#what-the-pipeline-will-and-wont-do)). **In this repository (private-homelab),
`k8s03` is in both inventories** (`hosts.ini` and `automation.ini`), so the pipeline manages it like the others; the
section below describes the three-VM case.

The example adds a worker called `k8s03` at `192.168.0.113`. Use your own name and address.

All commands run on **master01**, in `~/homelab-V2/ansible`, unless a step says otherwise.

## Before you start

- A VM built like k8s01 and k8s02 ([BOOTSTRAP.md](BOOTSTRAP.md)): Debian 13.8 with only "SSH server" and
  "standard system utilities", a **static** address (not NAT), and your admin user with sudo.
- UFW off (or the k3s ports opened on purpose) and the `vxlan` kernel module available. The playbook stops if
  either is wrong.

## 1. Add the node to your inventory

Edit `inventory/hosts.ini` on master01. Add the node to `[runtime]` and to `[k3s_agent]`:

```ini
[runtime]
k8s03 ansible_host=192.168.0.113 ansible_user=<your-user> k3s_node_ip=192.168.0.113

[k3s_agent]
k8s03
```

The name you use here becomes the Kubernetes node name (`k3s.yml` pins it), so pick it once.

⚠️ **Do not commit this change.** It is a local edit. When you next `git pull`, Git may refuse because the file is
changed. Set it aside, pull, and put it back:

```bash
git stash && git pull && git stash pop
```

## 2. Trust the new VM's SSH host key

Ansible refuses to connect to a machine whose SSH host key it has never seen (`host_key_checking = True`), and it
cannot type a password.

Fetch the key and show its fingerprint:

```bash
ssh-keyscan -t ed25519 192.168.0.113 > /tmp/k8s03.key
ssh-keygen -lf /tmp/k8s03.key
```

On the **new VM's console**, show the fingerprint it really has:

```bash
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

✅ The two `SHA256:...` fingerprints must be identical. If they differ, **stop**: something else is answering at that
address, or the address is wrong.

If they match, trust the key:

```bash
cat /tmp/k8s03.key >> ~/.ssh/known_hosts
```

## 3. Let master01 log in without a password

```bash
ssh-copy-id <your-user>@192.168.0.113      # asks for the user's password on the new VM, once
ssh <your-user>@192.168.0.113 hostname     # must print the VM's name and not ask for a password
```

If your key has a passphrase, load it into the agent so Ansible can use it:

```bash
eval "$(ssh-agent -s)" && ssh-add
```

## 4. Install Python on the new VM

Ansible runs its modules with Python, and a minimal Debian install has none (the same reason as step 5.3b of
[BOOTSTRAP.md](BOOTSTRAP.md)):

```bash
ssh -t <your-user>@192.168.0.113 'sudo apt-get update && sudo apt-get install -y python3 python3-apt'
ansible k8s03 -m ping
```

✅ `ping` answers `pong`.

## 5. Install k3s and join the cluster

```bash
ansible-playbook playbooks/base.yml playbooks/network.yml playbooks/k3s.yml -K
```

`-K` asks for your sudo password. `base.yml` sets the hostname, `k3s.yml` installs k3s on the new VM and joins it using
the join token from master01 (kept in memory, never written to a file). `network.yml` (the host firewall and Tailscale,
[TAILSCALE.md](TAILSCALE.md)) must come **before** `k3s.yml`: the firewall only lets the VMs in the inventory reach
6443, 10250 and 8472, so it has to learn about the new one first, on every VM. Skip it only if you have never applied
`network.yml` to this cluster. Then join the new VM to the tailnet as in [TAILSCALE.md](TAILSCALE.md#join-the-tailnet).

✅ The `PLAY RECAP` shows `failed=0` and `unreachable=0` for every VM, and:

```bash
kubectl get nodes
```

shows the new node `Ready`.

## 6. Add monitoring (optional)

```bash
ansible-playbook playbooks/monitoring.yml -K
```

This installs node_exporter on the new VM and adds it to Prometheus. The playbook waits until Prometheus can reach
every VM, so a clean finish means it is collecting.

## What the pipeline will and won't do

The pipeline uses `inventory/automation.ini` from the repository, which lists only master01, k8s01 and k8s02, so:

- It does **not** manage the extra node. It never runs `base.yml` or `k3s.yml` against it.
- **Monitoring can drop the node.** Prometheus's list of VMs is built from the inventory the playbook runs with. The
  next pipeline run of `monitoring.yml` rebuilds it without your node. To bring it back, run step 6 again by hand.
- `k3s.yml` in the pipeline prints `Old node entries: ['k8s03']. Remove them yourself`. That message is a notice, not
  an error, and it does not remove anything. Ignore it while you keep the node.
- The dashboard follows the cluster's nodes (what Prometheus scrapes and the cluster reports), so the extra node appears
  in its totals, graph and topology with its own colour. It is missing from the CPU, RAM and disk figures while Prometheus
  does not scrape it (see the monitoring point above).

## Will apps use the new node?

Not automatically. Apps run 2 pods with `maxSkew: 1`. With three workers, one pod each on two of them and none on the
third is still allowed, so neither the scheduler nor the [descheduler](K3S.md#keeping-pods-spread) moves a running pod.
The new node takes pods when an autoscaler adds replicas, when a new app starts, and when an existing pod restarts. To
use it for an app, raise that app's replica count.

## Removing the node again

[Unverified] This was not run on the homelab.

```bash
kubectl drain k8s03 --ignore-daemonsets --delete-emptydir-data
kubectl delete node k8s03
```

Then remove the node's lines from `inventory/hosts.ini`, and on the VM stop k3s with `sudo systemctl stop k3s-agent`.
Run `ansible-playbook playbooks/monitoring.yml -K` so Prometheus forgets it.

## If something goes wrong

| What you see | Cause and fix |
|---|---|
| `Host key verification failed` | Step 2 was skipped, or the key was only saved to `/tmp` and not added to `~/.ssh/known_hosts`. |
| `ssh` asks for a password | Step 3: the key is not on the new VM yet. |
| `/usr/bin/python3: not found` | Step 4: Python is not installed on the new VM. |
| `REMOTE HOST IDENTIFICATION HAS CHANGED` | An old entry exists for that address (for example from an earlier VM). Remove it with `ssh-keygen -R 192.168.0.113`, then repeat step 2, including the fingerprint check. |
| Playbook stops about UFW or `vxlan` | See [Before you start](#before-you-start). It stops on purpose so nothing is opened for you. |

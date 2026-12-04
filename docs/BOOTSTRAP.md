# Build your own homelab: a step-by-step guide

This guide takes you from **nothing** to a working DevOps homelab: three Linux virtual machines (VMs) running
Kubernetes, with a CI/CD pipeline that tests, builds and deploys apps after you merge a pull request.

It's written for people who are new to this. Every step says **what to do**, **why**, and **how to check it worked**.
Take it one part at a time. If something doesn't match what you see, stop and check the
[Troubleshooting](#troubleshooting) table before carrying on.

> **Time needed** [estimate]: about 3–5 hours the first time, spread over a few sittings. You can stop after any part.

## Contents

- [What you'll build](#what-youll-build)
- [How to read this guide](#how-to-read-this-guide)
- [Words you'll see](#words-youll-see)
- [Part 1 — What you need](#part-1--what-you-need)
- [Part 2 — Plan your network](#part-2--plan-your-network)
- [Part 3 — Create the three VMs](#part-3--create-the-three-vms)
- [Part 4 — Set up GitHub](#part-4--set-up-github)
- [Part 5 — Prepare master01](#part-5--prepare-master01)
- [Part 6 — Check Ansible can reach every VM](#part-6--check-ansible-can-reach-every-vm)
- [Part 7 — Install Kubernetes (k3s)](#part-7--install-kubernetes-k3s)
- [Part 8 — Install the secrets vault (OpenBao)](#part-8--install-the-secrets-vault-openbao)
- [Part 9 — Install the GitHub runner](#part-9--install-the-github-runner)
- [Part 10 — Run the one-time bootstrap](#part-10--run-the-one-time-bootstrap)
- [Part 11 — Test everything](#part-11--test-everything)
- [Part 12 — What next](#part-12--what-next)
- [Troubleshooting](#troubleshooting)
- [Appendix: moving a repo-level runner to the organization](#appendix-moving-a-repo-level-runner-to-the-organization)

## What you'll build

```mermaid
flowchart TB
    subgraph GH["GitHub (cloud)"]
        ORG["Your organization"]
        HL["Repo: homelab (the platform)"]
        DP["Repo: devops-projects (the apps)"]
        ORG --- HL
        ORG --- DP
    end
    subgraph LAN["Your home network"]
        OPS["master01: Kubernetes control plane, runner, OpenBao, Ansible"]
        W2["k8s02: UAT + PRD apps"]
        W1["k8s01: UAT + PRD apps"]
    end
    OPS -.->|"runner connects OUT to GitHub"| GH
    OPS --> W2
    OPS --> W1
```

- **master01** is the "control room". You type almost every command there.
- **k8s01** and **k8s02** only run apps. Both host UAT (for trying things) and PRD (the "real" copy), in separate namespaces, with every app's pods spread over both.
- **homelab** (repo) describes how the machines are set up. **devops-projects** (repo) holds the apps.
- After setup, the only things you do by hand are: **review and merge pull requests**, and **approve** risky steps
  (production deploys, changes to the machines).

## How to read this guide

| You see | It means |
|---|---|
| 🌐 **In your browser** | Do this on github.com, on your own PC |
| 💻 **On your PC** | Do this on your own computer (the one running the VMs) |
| 🖥️ **On master01** | Type this in a terminal on the master01 VM (Part 5 shows how to open one) |
| `<your-user>` | Replace with **your own** value, without the `< >`. E.g. `<your-user>` → `alex` |
| ✅ **Check** | What you should see if it worked. Don't skip these |
| ⚠️ | Something to be careful with |

Code blocks are meant to be **copied and pasted**. In most terminals, paste is `Ctrl+Shift+V` (Linux) or a
right-click (Windows Terminal).

## Words you'll see

| Word | Meaning |
|---|---|
| **VM** (virtual machine) | A computer simulated inside your real one. You'll make three |
| **Hypervisor** | The program that runs VMs: Hyper-V, VirtualBox, Proxmox, VMware… |
| **SSH** | A secure way to open a terminal on another machine over the network |
| **Ansible** | A tool that sets up machines from a description (a "playbook"), the same way every time |
| **Kubernetes / k3s** | Runs apps in containers and keeps them running. k3s is a small, easy Kubernetes |
| **OpenBao** | A secrets vault. It hands the pipeline short-lived passwords (10 minutes) so none are stored |
| **Runner** | A program on master01 that runs GitHub Actions jobs inside your home network |
| **Pull request (PR)** | A proposed change. Checks run on it, then a person reviews and merges it |
| **Repo** (repository) | A project folder on GitHub, with its full history |

---

## Part 1 — What you need

### 1.1 Hardware

Your PC (the "host") runs all three VMs **at the same time**, so it needs enough memory for all three **plus** for
itself.

**The three VMs:**

| VM | Its job | RAM: minimum | RAM: recommended | CPUs: min / rec | Disk: min / rec |
|---|---|---|---|---|---|
| master01 | Kubernetes control plane, vault, runner, Ansible | 3 GB | 4 GB | 2 / 2–4 | 15 GB / 25 GB |
| k8s02 | Runs UAT and PRD apps | 1.5 GB | 2 GB | 1 / 2 | 15 GB / 25 GB |
| k8s01 | Runs UAT and PRD apps | 1.5 GB | 2 GB | 1 / 2 | 15 GB / 25 GB |
| **Total** | | **6 GB** | **8 GB** | **4 / 6–8** | **45 GB / 75 GB** |

**Your PC:**

| | Minimum | Recommended |
|---|---|---|
| RAM | 12 GB (tight: close other programs while the VMs run) | 16 GB or more |
| CPU | 4 cores / threads, with virtualization (Intel VT-x / AMD-V) turned on in the BIOS/UEFI | 6 or more threads |
| Free disk | 50 GB | 80 GB or more, on an SSD |

Where these numbers come from:
- Kubernetes (k3s) itself: k3s's own documentation sets the minimum at 2 CPU cores and 2 GB RAM for the server (master01)
  and 1 core and 512 MB for each agent (k8s02, k8s01), recommends 2 CPUs and 4 GB for a small cluster's server, and
  recommends an SSD ([k3s requirements](https://docs.k3s.io/installation/requirements)).
- On top of that [estimate]: Debian itself (roughly 0.3 GB per VM), and on master01 the vault and pipeline jobs
  (a runner job used about 0.4 GB on the author's homelab). The VMs' minimums above include that.
- Your PC's own operating system usually needs 3–4 GB while you work [estimate], hence 12 GB as the host minimum.

> ⚠️ **Only 8 GB RAM?** [Inference] That's not enough to run all three VMs at once: after Windows or macOS takes its
> share, about 4 GB is left, and the VMs need at least 6 GB. Options:
> - use a computer with more memory (a home desktop, a school lab PC, an old PC you can install Proxmox on);
> - build **one** homelab together with a classmate on the bigger machine, and both work through its repos;
> - add RAM, if your laptop allows it.
>
> Running the VMs with less memory than the minimum usually ends with Kubernetes failing in confusing ways, so don't
> squeeze them.

If your hypervisor says virtualization isn't available, it's usually switched off in the BIOS/UEFI settings
(look for "Intel Virtualization Technology", "VT-x", "SVM" or "AMD-V").

### 1.2 Software and accounts

- [ ] **A hypervisor** you're comfortable with: Hyper-V, VirtualBox, Proxmox, VMware Workstation, or similar.
- [ ] **Debian 13.8 (trixie)** netinst installer image (ISO) from [debian.org/distrib](https://www.debian.org/distrib/netinst).
      ⚠️ It must be **Debian 13**: `base.yml` checks this and stops on any other version, because the pinned software
      versions were tested on it.
- [ ] **A GitHub account** (free).
- [ ] **A password manager** (e.g. Bitwarden, KeePassXC, 1Password). You'll store a few keys that must not be lost
      and must not end up in chat, screenshots or the repo.
- [ ] **Your home network**, not a school, office, hotel or phone-hotspot network. [Inference] Those often don't let
      VMs get their own addresses.

## Part 2 — Plan your network

**Why:** the machines talk to each other by IP address, so each one needs a **fixed** address that never changes.
To choose those addresses, you first need to know how your home network is numbered.

### 2.1 Find your home network details

💻 **On your PC**, connected to your home network (Wi-Fi or cable), find four things:

| What | What it is |
|---|---|
| **IPv4 address** | Your PC's own address on the network, e.g. `192.168.0.50` |
| **Subnet mask** | Which part of the address is "the network". Almost always `255.255.255.0` at home |
| **Default gateway** | Your router's address, e.g. `192.168.0.1` |
| **DNS servers** | Who turns names like github.com into addresses. Often the router itself |

<details open>
<summary><b>Windows</b></summary>

Open **Windows Terminal** or **PowerShell** (Start → type "terminal") and run:

```powershell
ipconfig /all
```

Scroll to the adapter you're actually connected through: **"Wireless LAN adapter Wi-Fi"** for Wi-Fi or
**"Ethernet adapter Ethernet"** for a cable. It's the one that **has a Default Gateway**. Ignore adapters named
`vEthernet`, `VirtualBox`, `VMware` or `Bluetooth`. Example:

```
Wireless LAN adapter Wi-Fi:
   IPv4 Address. . . . . . . . . . . : 192.168.0.50(Preferred)
   Subnet Mask . . . . . . . . . . . : 255.255.255.0
   Default Gateway . . . . . . . . . : 192.168.0.1
   DNS Servers . . . . . . . . . . . : 192.168.0.1
```
</details>

<details>
<summary><b>macOS</b></summary>

**System Settings → Wi-Fi** (or **Network → Ethernet**) → **Details…** next to your network:
- **TCP/IP** tab: IP address, Subnet mask, Router (= default gateway)
- **DNS** tab: DNS servers
</details>

<details>
<summary><b>Linux</b></summary>

```bash
ip -4 addr        # look for "inet 192.168.0.50/24" on your Wi-Fi or Ethernet interface (/24 = 255.255.255.0)
ip route          # "default via 192.168.0.1" = the default gateway
resolvectl status | grep 'DNS Servers'
```
</details>

Now turn them into the values you'll type into the Debian installer (Part 3.3). Fill in the last column:

| Installer field | How to work it out | Example | Yours |
|---|---|---|---|
| **Subnet** | Your PC's address with the last number replaced by `0`, then `/24` (when the mask is `255.255.255.0`) | `192.168.0.0/24` | `____________` |
| **Gateway** | The default gateway, as is | `192.168.0.1` | `____________` |
| **Name servers** | The DNS server(s). If it shows something odd (e.g. starting with `fe80`), use the gateway | `192.168.0.1` | `____________` |

> ⚠️ If your subnet mask is **not** `255.255.255.0` (e.g. `255.255.254.0`), stop and ask for help: the `/24` part and
> the address choices below would be different.

### 2.2 Pick three addresses

Pick three free addresses in the same network. They must have the **same first three numbers** as your PC
(e.g. `192.168.0.x`). The author's setup:

| VM | Author's address | Yours |
|---|---|---|
| master01 | 192.168.0.110 | `____________` |
| k8s02 | 192.168.0.112 | `____________` |
| k8s01 | 192.168.0.111 | `____________` |

- The last number must be between 2 and 254, and not your PC's or the router's.
- Pick numbers **outside your router's automatic (DHCP) range**, so the router never gives them to another device.
  To see the range, open the gateway address in your browser (e.g. `http://192.168.0.1`), log in (often printed on a
  sticker on the router), and look for **DHCP** settings ("start address" / "address pool"). If you can't check,
  numbers around 100–120 are often outside it [Inference], but test first.
- 💻 Test each address is free: `ping 192.168.0.110` should **fail** ("Request timed out" / "Destination host
  unreachable"). If something replies, that address is taken: pick another.
- Also choose **one username** you'll use on all three VMs (e.g. `alex`). In this guide it's `<your-user>`.

Write your values down; you'll use them many times.

## Part 3 — Create the three VMs

**Why:** each VM is a separate "computer" with its own job.

### 3.1 What every VM needs (any hypervisor)

| Setting | Value | Why |
|---|---|---|
| Operating system | Debian 13.8 (64-bit, "standard system utilities" + "SSH server" only, no desktop) | The setup is built and tested for it |
| Memory | master01 4 GB, k8s02 2 GB, k8s01 2 GB (at least 3 / 1.5 / 1.5 GB, see Part 1.1), **fixed** (no "dynamic memory" / "ballooning") | Kubernetes plans around the memory it sees at start; memory that changes later confuses it |
| CPUs | master01 at least 2; k8s02 and k8s01 at least 1 (2 recommended) | The k3s server needs 2 cores, an agent 1 |
| Disk | 25 GB each (at least 15 GB) [estimate] | OS, Kubernetes and container images. Let the disk grow as needed ("dynamically allocated") to save space |
| Network | **Bridged** to your home network (not NAT) | Each VM needs its own address on your home network, reachable from your PC and from each other |

### 3.2 Notes for your hypervisor

Only read the one you use. Menu names change between versions; look for the setting by meaning.

<details>
<summary><b>Hyper-V</b> (Windows Pro/Enterprise)</summary>

1. **Hyper-V Manager → Virtual Switch Manager → New virtual network switch → External** → pick your physical network
   adapter → OK. This is the "bridge" to your home network. Create it once and use it for all three VMs.
2. **New → Virtual Machine**: choose **Generation 2**; Startup memory 4096 MB (master01) or 2048 MB (k8s02/k8s01) and
   **untick "Use Dynamic Memory"**; connect to the External switch; attach the Debian ISO.
3. Before starting: VM **Settings → Security → Secure Boot → Template: "Microsoft UEFI Certificate Authority"**.
   With the default Windows template, Debian won't boot.
4. **Settings → Processor**: 2 to 4 virtual processors.
</details>

<details>
<summary><b>VirtualBox</b></summary>

1. **New**: type Linux, version Debian (64-bit), memory 4096 MB / 2048 MB, 2+ CPUs, disk ~25 GB. Attach the ISO.
   If it offers "Unattended install", **skip it**: you need to set the network by hand during the install.
2. **Settings → Network → Adapter 1 → Attached to: Bridged Adapter**, Name: your physical network card.
   ⚠️ **NAT won't work**: with NAT, the VMs can't reach each other at their own addresses and you can't SSH in.
3. Bridging over Wi-Fi sometimes fails on laptops. If the VMs get no network in Part 3.3, try a cable, or ask for help.
</details>

<details>
<summary><b>Proxmox VE</b></summary>

1. Upload the Debian ISO to a storage (e.g. **local → ISO Images → Upload**).
2. **Create VM**: OS = the ISO; Disk ~25 GB; CPU 2+ cores; Memory 4096 / 2048 MiB.
   In the Memory tab, tick **Advanced** and **untick "Ballooning Device"** (that's Proxmox's dynamic memory).
3. Network: bridge **vmbr0** (the default bridge to your home network), model VirtIO.
4. Proxmox itself already runs on your network, so the VMs sit next to it with their own addresses.
</details>

<details>
<summary><b>VMware Workstation / Player / Fusion</b></summary>

1. Create a VM from the ISO, choosing "I will install the operating system later" if it offers an easy install, so you
   can set the network by hand.
2. Memory 4 GB / 2 GB, 2+ CPUs, disk ~25 GB.
3. **Network adapter: Bridged** (not NAT, not host-only).
</details>

<details>
<summary><b>Something else</b> (other hypervisor, old PCs, Raspberry Pi…)</summary>

Anything works if it meets the table in 2.1: three Debian 13 machines (64-bit x86 — the pinned downloads
are for `amd64`), fixed memory, each with its own fixed address on the same network, able to reach the internet.
</details>

### 3.3 Install Debian on each VM

Start the VM and go through the Debian installer ("Install", not "Graphical install", is fine). Mostly accept the
defaults, except:

1. **Hostname**: `master01`, `k8s01` or `k8s02` (one per VM). **Domain name**: leave empty.
2. **Root password**: **leave it empty**. Debian then installs `sudo` and gives your user admin rights. (If you set a
   root password, `sudo` isn't installed and you have to add it yourself: `su -`, `apt install sudo`,
   `usermod -aG sudo <your-user>`.)
3. **User**: username = `<your-user>` (the same on all three); a strong password. Using the **same password** on all
   three keeps later steps to one password prompt.
4. **Software selection**: tick only **SSH server** and **standard system utilities**. No desktop environment.
5. The installer sets the network by DHCP. That's fine for now: the next step makes the addresses fixed.
6. Reboot when it says so, and remove the ISO if the VM boots into the installer again.

Repeat for all three VMs.

### 3.4 Give each VM its fixed IP address

**Why:** DHCP gives the VM *some* address, which can change. k3s, OpenBao and the inventory all need fixed ones.

For each VM, log in on the hypervisor's console (or `ssh <your-user>@<its current DHCP address>`), then find the
interface name and which tool manages the network:

```bash
ip -br addr            # the interface name, e.g. ens18 or eth0, and its current address
ls /etc/network/interfaces && sudo systemctl is-active NetworkManager
```

A minimal Debian 13 install uses **`/etc/network/interfaces`** (ifupdown); that is what the steps below assume.
(If `NetworkManager` says `active`, use `sudo nmtui` → Edit a connection → IPv4 **Manual** with the same values.)

Replace `ens18` with **your** interface name. Pick the matching block:

| VM | Address (`address` line) |
|---|---|
| master01 | `192.168.0.110/24` |
| k8s01 | `192.168.0.111/24` |
| k8s02 | `192.168.0.112/24` |

```bash
sudo cp /etc/network/interfaces /etc/network/interfaces.bak
sudo tee /etc/network/interfaces >/dev/null <<'EOF'
# The loopback network interface
auto lo
iface lo inet loopback

# Fixed address (see docs/BOOTSTRAP.md, Part 3.4)
auto ens18
iface ens18 inet static
    address 192.168.0.110/24
    gateway 192.168.0.1
EOF
echo 'nameserver 192.168.0.1' | sudo tee /etc/resolv.conf >/dev/null
```

⚠️ Change the `address` line for k8s01 / k8s02. Applying the change drops your SSH session if you're connected over
the old address, so do it from the hypervisor console, or reboot afterwards:

```bash
sudo systemctl restart networking     # or: sudo reboot
ip -br addr                           # should now show the fixed address
```

(If `/etc/resolv.conf` is managed by `systemd-resolved` or `resolvconf` on your install, set the DNS server there
instead; `resolvectl status` tells you which. The gateway doubles as the DNS server on most home routers.)

✅ **Check** (💻 on your PC, in a terminal such as Windows Terminal or PowerShell):

```bash
ping 192.168.0.110      # use YOUR addresses; each should reply
ping 192.168.0.112
ping 192.168.0.111
ssh <your-user>@192.168.0.110     # answer "yes" to the fingerprint question, then your password
```

You should land at a prompt like `<your-user>@master01:~$`. Type `exit` to leave.

---

## Part 4 — Set up GitHub

Everything in this part is 🌐 **in your browser**.

### 4.1 Create an organization

**Why:** one self-hosted runner can then serve both of your repos.

1. Go to [github.com/organizations/plan](https://github.com/organizations/plan) → **Free** → pick a name.
   In this guide it's `<your-org>`.
2. It belongs to your account; you're its owner.

### 4.2 Copy the two repos into your organization

1. Open [github.com/zulhardy-lab/homelab-V2](https://github.com/zulhardy-lab/homelab) → green **Use this template** →
   **Create a new repository**.
   - Owner: `<your-org>`, name: `homelab`, **Public**. Then **Create repository**.
2. Do the same for [github.com/zulhardy-lab/devops-projects](https://github.com/zulhardy-lab/devops-projects) →
   name `devops-projects`, **Public**.

> Why public: GitHub-hosted runners and environments with approvals are free for public repos.
> Why "template" and not "fork": a fork stays linked to the original, and its pull requests point at the original
> repo by default. A template copy is fully yours.

### 4.3 Create the approval gates (environments)

**Why:** the pipeline pauses at risky steps until you approve. OpenBao checks these names, so spell them exactly.

In **homelab → Settings → Environments → New environment**:

| Name | Required reviewers | Allow administrators to bypass | Deployment branches and tags |
|---|---|---|---|
| `platform` | ✅ yourself | ❌ unticked | **Selected branches and tags** → add rule `main` |

In **devops-projects → Settings → Environments**:

| Name | Required reviewers | Allow administrators to bypass | Deployment branches and tags |
|---|---|---|---|
| `uat` | ❌ none | (doesn't matter) | **Selected** → `main` |
| `prd` | ✅ yourself | ❌ unticked | **Selected** → `main` |

Click **Save protection rules** after each change.

### 4.4 Put in your own values

**Why:** the copied code contains the author's addresses, username and organization. Change them **before** running
anything.

First get each repo's **ID** (a number that never changes, even if the repo is renamed). Open these addresses in your
browser and copy the number after `"id":` near the top:

- `https://api.github.com/repos/<your-org>/homelab-V2`
- `https://api.github.com/repos/<your-org>/devops-projects`

Now edit the files on GitHub: open the file → pencil icon (**Edit**) → make the change → **Commit changes…** →
**Commit directly to the `main` branch**. (Only during setup. From Part 4.5 on, every change goes through a PR.)

**In `homelab`:**

| File | Change |
|---|---|
| `ansible/inventory/hosts.ini` | The three addresses (`ansible_host=` and `k3s_node_ip=`); `ansible_user=` on k8s01 and k8s02 → `<your-user>` |
| `ansible/inventory/automation.ini` | The three addresses (`ansible_host=` for k8s01/k8s02, and every `k3s_node_ip=`). Keep `ansible_user=automation` |
| `ansible/inventory/group_vars/all.yml` | `runner_org_url` → `https://github.com/<your-org>`; `k3s_server_ip` → master01's address; `k3s_admin_user` → `<your-user>` |
| `scripts/bootstrap-automation.sh` | Near the top: `REPO` → `<your-org>/homelab-V2`, `REPO_ID` → homelab-V2's ID, `PROJECTS_REPO` → `<your-org>/devops-projects`, `PROJECTS_REPO_ID` → devops-projects' ID. Further down, in the line `for h in 127.0.0.1 192.168.0.111 192.168.0.112`: k8s01's and k8s02's addresses |
| `scripts/lib/ci-openbao-login.sh` | `GITHUB_REPO_API` → `https://api.github.com/repos/<your-org>/homelab-V2` |

**In `devops-projects`:**

| File | Change |
|---|---|
| `scripts/lib/ci-openbao-login.sh` | `GITHUB_REPO_API` → `https://api.github.com/repos/<your-org>/devops-projects` |
| `scripts/lib/envs.sh` | uat → k8s01's address, prd → k8s02's address (or Traefik on either worker) |
| `scripts/image-tag.sh` | `ghcr.io/zulhardy-lab/` → `ghcr.io/<your-org>/` (lowercase) |
| `scripts/build-image.sh`, `apps/hpa-demo/app/Dockerfile` | `https://github.com/zulhardy-lab/devops-projects` → `https://github.com/<your-org>/devops-projects` |

> Each commit may start a run in the **Actions** tab. That's expected during setup:
> - Runs that say **Waiting** (for approval) or **Queued** (no runner yet): open them and click **Cancel workflow**.
>   Don't approve anything yet.
> - A failed `apps` run in devops-projects (e.g. it couldn't push an image because not all names were changed yet) is
>   harmless. It runs again after your next change.

✅ **Check:** search each repo for the old values. On the repo page, press `/` and search `zulhardy-lab`, then your
old example address `192.168.0.10`. Only docs and comments should still mention them.

### 4.5 Protect `main`

**Why:** from now on, nothing reaches `main` without a pull request and passing checks.

In **each repo → Settings → Rules → Rulesets → New ruleset → New branch ruleset**:

- Name `protect-main`, Enforcement status **Active**.
- Target branches → **Add target** → **Include default branch**.
- ✅ **Restrict deletions**, ✅ **Block force pushes**.
- ✅ **Require a pull request before merging**, Required approvals **0**. (GitHub doesn't count approvals from the
  PR's author, so with 1 you'd lock yourself out. The PR itself is still required.)
- ✅ **Require status checks to pass** → **Add checks** → `lint` and `quality`. If they aren't listed yet, open any small
  test PR first so they run once, then come back.
- **Create**.

### 4.6 Actions and security settings

In **each repo → Settings**:

- **Actions → General → Approval for running fork pull request workflows from contributors** → **Require approval for
  all external contributors** → **Save**. Strangers' PRs can't run anything until you approve them.
- **Actions → General → Actions permissions** → ✅ **Require actions to be pinned to a full-length commit SHA** → **Save**
  (the workflows already do this).
- **Advanced Security** (or **Code security**) → enable **Secret Protection / secret scanning** and **Push protection**.
  GitHub then blocks pushes that contain known kinds of secrets.

In **your organization → Settings → Actions → Runner groups → Default**:

- ✅ **Allow public repositories** (off by default, because anyone can open PRs on public repos. Here, PR checks never use
  your runner, and fork PRs need your approval).
- **Repository access**: if offered, **Selected repositories** → `homelab` and `devops-projects`.
- **Save**.

---

## Part 5 — Prepare master01

### 5.1 Open a terminal on master01

💻 On your PC: `ssh <your-user>@<master01-address>`. Use this instead of the hypervisor's console window: copy and paste
work properly. Everything in Parts 4 to 10 marked 🖥️ is typed here.

### 5.2 Install the tools

🖥️ **On master01:**

```bash
sudo apt update
sudo apt install -y ansible git
```

`sudo` asks for your password. Nothing shows while you type it; that's normal.

### 5.3 Let master01 log in to k8s02 and k8s01 without a password

**Why:** Ansible on master01 sets up the other two VMs over SSH. A key is safer and smoother than typing passwords.

🖥️ **On master01** (replace the addresses with yours):

```bash
ssh-keygen -t ed25519 -C "master01-admin"
# Press Enter for the default file. Then type a passphrase (and remember it / store it in your password manager).

ssh-copy-id <your-user>@192.168.0.112     # k8s02: answer "yes", then k8s02's password (the last time you'll need it)
ssh-copy-id <your-user>@192.168.0.111     # k8s01: same
```

Now load the key into the **ssh-agent**, a small helper that remembers the unlocked key, so neither you nor Ansible
is asked for the passphrase again:

```bash
eval "$(ssh-agent -s)"
ssh-add                    # type the key's passphrase once
```

⚠️ The agent only lasts for this terminal session. During setup (Parts 6 to 10), **run those two lines again
whenever you log in to master01**. After setup you rarely need them: the pipeline runs Ansible for you (see Part 12).

✅ **Check:**

```bash
ssh <your-user>@192.168.0.112 hostname     # prints k8s02, no questions asked
ssh <your-user>@192.168.0.111 hostname     # prints k8s01
```

- Asks "Enter passphrase for key"? The agent isn't loaded: run the two `ssh-agent` lines again.
- Asks for `<your-user>@...'s password`? `ssh-copy-id` didn't work: run it again.

### 5.3b Install Python on k8s01 and k8s02

**Why:** Ansible runs its modules with Python on every machine it manages. A minimal Debian install has no Python
(master01 gets it with Ansible), so `ansible all -m ping` fails on the workers with *"/usr/bin/python3: not found"*.

🖥️ **On master01:**

```bash
ssh -t <your-user>@192.168.0.111 'sudo apt-get update && sudo apt-get install -y python3 python3-apt'
ssh -t <your-user>@192.168.0.112 'sudo apt-get update && sudo apt-get install -y python3 python3-apt'
sudo apt-get install -y python3-apt      # master01 itself
```

`python3-apt` is needed by Ansible's `apt` module for dry runs (`--check`); a real run would install it by itself.

### 5.4 Get your homelab repo onto master01

🖥️ **On master01:**

```bash
git clone https://github.com/<your-org>/homelab-V2.git ~/homelab-V2-V2
cd ~/homelab-V2
git log --oneline -3      # your own commits from Part 4.4 should be at the top
```

The repo is public, so no password is needed. master01 only ever **reads** from GitHub; changes go through PRs on
github.com.

---

## Part 6 — Check Ansible can reach every VM

**Why:** a quick, harmless test before Ansible changes anything.

🖥️ **On master01:**

```bash
cd ~/homelab-V2/ansible
ansible all -m ping -K
```

`-K` asks for your **sudo password** ("BECOME password"). You type it; it's never stored.

✅ **Check:** three green results (`master01 | SUCCESS`, `k8s02 | SUCCESS`, `k8s01 | SUCCESS`, each with `"ping": "pong"`).

Then a dry run of the first playbook, which shows what it *would* change without changing anything:

```bash
ansible-playbook playbooks/base.yml -K --check --diff
```

✅ **Check:** it ends with a `PLAY RECAP` where every machine has `failed=0`. If it says *"This homelab targets Debian
13"*, that VM has a different Debian version: reinstall it with Debian 13.

---

## Part 7 — Install Kubernetes (k3s)

**Why:** Kubernetes is what runs the apps. master01 becomes the "brain" (control plane); k8s02 and k8s01 run the apps.

🖥️ **On master01**, first check that the firewall is off on all three (k3s needs its ports open between the VMs; the
playbook stops if a firewall is active, instead of opening ports behind your back):

```bash
sudo ufw status
ssh -t <your-user>@192.168.0.112 'sudo ufw status'     # -t lets sudo ask for your password
ssh -t <your-user>@192.168.0.111 'sudo ufw status'
```

✅ Debian ships without UFW, so `sudo: ufw: command not found` is fine too (no firewall). If one says `Status: active`, ask for help before changing it.

Now install:

```bash
cd ~/homelab-V2/ansible
ansible-playbook playbooks/base.yml playbooks/k3s.yml -K
```

This takes a few minutes. It downloads k3s, checks its fingerprint (checksum), installs it on all three VMs, joins
them into one cluster, and taints master01 so it runs no apps.

✅ **Check:** log out and back in (`exit`, then `ssh` again, and re-run the two `ssh-agent` lines), so your terminal
picks up the new settings. Then:

```bash
kubectl get nodes
```

You should see all three **Ready**:

```
NAME       STATUS   ROLES           AGE   VERSION
k8s01      Ready    <none>          2m    v1.37.2+k3s1
k8s02      Ready    <none>          2m    v1.37.2+k3s1
master01   Ready    control-plane   3m    v1.37.2+k3s1
```

More detail: [K3S.md](K3S.md).

---

## Part 8 — Install the secrets vault (OpenBao)

**Why:** the pipeline needs credentials to change your machines. Instead of storing passwords in GitHub, OpenBao
checks each pipeline job's identity and hands out credentials that expire after **10 minutes**.

🖥️ **On master01:**

```bash
cd ~/homelab-V2/ansible
ansible-playbook playbooks/openbao.yml -K
```

Log out and back in (so `bao` knows where OpenBao is), then initialise it:

> ⚠️ **The next command prints 3 recovery keys and an initial root token. They are like master passwords.**
> Copy each one straight into your password manager (e.g. one entry "OpenBao homelab"). **Don't** screenshot them,
> paste them into chat or AI tools, or save them in a file. Then run `clear`.

```bash
bao operator init -recovery-shares=3 -recovery-threshold=2
```

- **Recovery keys 1–3**: keep forever. Any **2** of them are needed for admin work (like the bootstrap in Part 10).
- **Initial root token**: keep it **only until the end of Part 10**, where you'll revoke (cancel) it.

```bash
clear
bao status
```

✅ **Check:** `Initialized true`, `Sealed false`, `Seal Type static`, `Recovery Seal true`.
If it says `certificate signed by unknown authority`, run `source /etc/profile.d/openbao.sh` and try again.

More detail: [OPENBAO.md](OPENBAO.md).

---

## Part 9 — Install the GitHub runner

**Why:** the **runner** runs pipeline jobs that must happen inside your home network (changing the VMs, deploying apps).
It connects **out** to GitHub, so nothing on your network is opened to the internet.

1. 🌐 Open `https://github.com/organizations/<your-org>/settings/actions/runners` → **New runner** →
   **New self-hosted runner** → **Linux**, **x64**.
2. Scroll to **Configure**. Find the line `./config.sh --url https://github.com/<your-org> --token XXXXXXXX`.
   - Check the URL ends in your **org name only** (not `/homelab`): that's how you know it's the org page.
   - Copy only the token (after `--token`). Ignore the other commands; the playbook does them for you.
   - The token expires quickly, so go straight to the next step.
3. 🖥️ **On master01:**

   ```bash
   cd ~/homelab-V2/ansible
   ansible-playbook playbooks/runner.yml -K
   ```

   It asks for your sudo password, then the token (hidden while you paste).

✅ **Check:** 🌐 refresh the org's runners page: `master01` is listed as **Idle**, with labels `self-hosted`, `homelab`,
`master01`. And 🖥️ `systemctl list-units 'actions.runner.*'` shows it **running**.

---

## Part 10 — Run the one-time bootstrap

**Why:** this script connects everything: it lets OpenBao create Kubernetes tokens and SSH certificates, tells OpenBao
which GitHub repos and workflows to trust (by repo ID, branch, workflow file and environment), creates the pipeline's
`automation` user on every VM, and then tests all of it.

🖥️ **On master01** (as yourself, **not** with `sudo`):

```bash
eval "$(ssh-agent -s)" && ssh-add          # if not already done in this terminal
cd ~/homelab-V2 && git pull
scripts/bootstrap-automation.sh
```

It asks for your **sudo password** and **2 of your 3 recovery keys** (hidden while you paste). It takes a few minutes.

✅ **Check** the end of the output:

```
  127.0.0.1        master01: automation can sudo
  192.168.0.112    k8s02: automation can sudo
  192.168.0.111    k8s01: automation can sudo
  No onboarded apps: UAT/PRD deployer tests skipped ...
  app-onboarder                  new app:yes  wrong env label:no  kube-guard-uat:no  label kube-system:no  secrets:no
  ...
  <your-org>/homelab               id 1234567890 (expected 1234567890)  OK
  <your-org>/devops-projects       id 1234567891 (expected 1234567891)  OK
  <your-org>/homelab/platform          required reviewers: yes (expected yes)  OK
  <your-org>/devops-projects/uat       required reviewers: no (expected no)  OK
  <your-org>/devops-projects/prd       required reviewers: yes (expected yes)  OK
...
== Temporary root token revoked.
```

Every line should end in **OK** (or say `automation can sudo`). A **CHECK** or **MISSING** points at the GitHub
setting or ID to fix; fix it and run the script again (it's safe to re-run).

### 10.1 Revoke the initial root token

The bootstrap made and cancelled its own temporary token. Now cancel the one from Part 8 too, so no all-powerful
token exists:

```bash
read -rsp "Initial root token (hidden): " BAO_TOKEN; echo; export BAO_TOKEN
bao token revoke -self && echo "Revoked."
unset BAO_TOKEN
```

Then delete the initial root token from your password manager. (Keep the 3 recovery keys.)

### 10.2 Back up the auto-unseal key

OpenBao unlocks itself after a reboot using a key file on master01. **If master01's disk is lost without a copy of this key,
the vault can't be opened again, not even with the recovery keys.**

> ⚠️ Same rules as before: password manager only, no screenshots, then `clear`.

```bash
sudo base64 -w0 /etc/openbao/seal/homelab-1.key; echo
clear
```

Save the output in your password manager as "OpenBao seal key homelab-1".

---

## Part 11 — Test everything

### 11.1 A pull request runs checks (and not on your runner)

🌐 In `homelab`, edit any doc (e.g. add a line to `README.md`) → **Commit changes…** → **Create a new branch** →
**Propose changes** → **Create pull request**.

✅ **Check:** the PR shows checks `lint`, `repo-scan` and `quality` running and passing. In **Actions**, the jobs say
they ran on GitHub's machines, not on `master01`. That's on purpose: code that hasn't been reviewed never runs at home.
Merge the PR (or close it).

### 11.2 Direct pushes to `main` are blocked

🌐 Open any file in `homelab` → pencil → change something → **Commit changes…**.

✅ **Check:** the option **Commit directly to the `main` branch** is blocked (or GitHub says the branch is protected).
Cancel.

### 11.3 The homelab pipeline works, with approval

🌐 `homelab` → **Actions** → **homelab** (left) → **Run workflow** → branch `main` → **Run workflow**.

✅ **Check:**
1. The run says **Waiting** → click **Review deployments** → tick `platform` → **Approve and deploy**.
2. It runs on `master01` and ends **green**. In the log: `== 1. OpenBao login` passes, every `PLAY RECAP` shows
   `failed=0`, and the last step prints `No onboarded apps yet (devops-projects onboards them).`

### 11.4 The emergency stop works

If a pipeline ever does something you don't want, you stop the runner. Try it once now:

🖥️ **On master01:**

```bash
systemctl list-units 'actions.runner.*'                 # note the full service name
sudo systemctl stop 'actions.runner.*'                  # STOP
```

✅ 🌐 The org's runners page shows `master01` **Offline**. Then start it again with the **full** name
(a pattern like `actions.runner.*` works for stop, but not for start):

```bash
sudo systemctl start <the full name you noted>      # e.g. actions.runner.<your-org>.master01.service
```

✅ Back to **Idle**.

🎉 **Your homelab is ready.** From now on: change things through pull requests, review, merge, approve.

---

## Part 12 — What next

- **Run an app on the homelab** (e.g. the hpa-demo autoscaling demo):
  1. In `devops-projects`, a PR that deletes `apps/hpa-demo/deploy.disabled` → merge. Its pipeline creates the
     app's UAT and PRD spaces by itself ("onboarding"), deploys to UAT, and to PRD after you approve `prd`.
     Nothing to change in `homelab`.
  2. Open `http://hpa-demo.<k8s01-address>.nip.io` in your browser.
- **Add your own app**: see the [devops-projects README](https://github.com/zulhardy-lab/devops-projects#adding-a-project).
- **How the pipelines work, and why**: [AUTOMATION.md](AUTOMATION.md).
- **You don't run Ansible by hand any more.** After setup, merging a PR that changes `ansible/` starts the homelab
  pipeline, which runs the playbooks for you (after your `platform` approval). It logs in with its own 10-minute
  certificate, so it doesn't need your key or the ssh-agent.
  You only work on master01 by hand for the few things the pipeline deliberately doesn't do:
  - **updating the runner** (`runner.yml`): the pipeline can't restart the runner it's running on;
  - **re-running the bootstrap** (e.g. after renaming a repo or workflow): it needs your recovery keys;
  - **deleting** things and **fixing** problems.

  Only then: `eval "$(ssh-agent -s)" && ssh-add` first.

---

## Troubleshooting

| You see | Likely cause | What to do |
|---|---|---|
| VMs can't `ping` each other or your PC | VM network is NAT / host-only, or wrong address | Use **Bridged** (Part 3.1); check the address, subnet and gateway you typed in the installer |
| Debian won't boot on Hyper-V ("no operating system" / Secure Boot error) | Wrong Secure Boot template | VM Settings → Security → template **Microsoft UEFI Certificate Authority** |
| `sudo: command not found` / user not in sudoers | A root password was set during install, so `sudo` wasn't installed | `su -`, `apt install sudo`, `usermod -aG sudo <your-user>`, log out and in |
| `Enter passphrase for key` during Ansible | ssh-agent not loaded in this terminal | `eval "$(ssh-agent -s)" && ssh-add` |
| `Permission denied (publickey,password)` to k8s02/k8s01 | Key not copied | `ssh-copy-id <your-user>@<address>` again |
| `This homelab targets Debian 13` | A VM runs another Debian version | Reinstall that VM with Debian 13 |
| `Stop if UFW is active` | Firewall on | Ask for help: the k3s ports must be opened on purpose (see K3S.md) |
| A node stays `NotReady` | VMs can't reach each other on the k3s ports, or the node is still starting | Wait 2 minutes; check `ping`; on that VM, `sudo journalctl -u k3s-agent -n 50` |
| `kubectl`: "connection refused" / "permission denied" on master01 | Terminal from before k3s was installed, or `k3s_admin_user` isn't you | Log out and in; check `k3s_admin_user` in `group_vars/all.yml` |
| `bao`: `certificate signed by unknown authority` | Terminal from before OpenBao was installed | `source /etc/profile.d/openbao.sh` |
| `bao status` shows `Sealed true` after a reboot | Seal key file missing or damaged | See [OPENBAO.md](OPENBAO.md), "Back up the auto-unseal key" (restore it) |
| Runner registration fails (the error is hidden as `no_log`) | Expired token, token from a repo page instead of the org page, or `runner_org_url` not updated | Get a fresh **org** token (Part 9); check `runner_org_url`; the runner's own log: `sudo bash -c 'tail -n 30 "$(ls -t /opt/actions-runner/_diag/Runner_*.log \| head -1)"'` |
| Bootstrap: `... CHECK` / `MISSING` | A GitHub setting or repo ID doesn't match | Fix the named environment (Part 4.3) or ID (Part 4.4), re-run the bootstrap |
| Pipeline: `error validating claims` / `job_workflow_ref does not match` | OpenBao trusts a different repo/workflow than the job came from | Check `REPO`/`REPO_ID`/`PROJECTS_*` in the bootstrap (Part 4.4), commit via PR, `git pull` on master01, re-run the bootstrap |
| Pipeline: `has no required reviewers. Refusing to continue` | An approval gate lost its reviewer | Re-add yourself (Part 4.3) |
| Job stuck on **Queued** | Runner offline, or the runner group doesn't allow this repo / public repos | Runner page shows Idle? Runner group settings (Part 4.6) |
| Job stuck on **Waiting** | It needs your approval | Open the run → **Review deployments** → approve |

Still stuck? Note **which Part and step**, the **exact command**, and the **last 20 lines** of output.
⚠️ Before sharing output with anyone (or any AI tool), check it contains no keys, tokens or passwords.

---

## Appendix: moving a repo-level runner to the organization

Only for older setups where the runner was registered to **one repo** instead of the organization.
`runner.yml` skips registration while an old registration exists, so remove it first.

1. 🌐 The repo the runner belongs to → **Settings → Actions → Runners** → the runner → **Remove**. Copy only the
   token from the Linux removal command.
2. 🖥️ On master01:

   ```bash
   sudo bash -c 'cd /opt/actions-runner && ./svc.sh stop && ./svc.sh uninstall'
   sudo -u gha-runner bash -c 'cd /opt/actions-runner && ./config.sh remove --token PASTE_TOKEN_HERE'
   ```

3. If step 2 fails with **404 Not Found** (the repo was renamed or moved since the runner was registered):
   🌐 on the runner's page, use **Remove → Force remove this runner**, then 🖥️ clear the old registration:

   ```bash
   sudo rm -f /opt/actions-runner/.runner /opt/actions-runner/.credentials /opt/actions-runner/.credentials_rsaparams /opt/actions-runner/.service
   ls /etc/systemd/system/ | grep actions.runner    # should print nothing
   ```

4. Do [Part 9](#part-9--install-the-github-runner). While the runner is away, post-merge jobs wait in the queue.

## Security notes

- The runner runs as its own user, `gha-runner`, which has no admin rights. Docker isn't installed on the VMs.
- Your runner is used **only** by workflows that run after a merge to `main`. PR checks run on GitHub's machines.
- The inventory files contain private home-network addresses (192.168.x.x) and your username. They're not secrets,
  but they are public in your repo.
- Your admin SSH key on master01 can reach k8s02 and k8s01. The pipeline doesn't use it: it uses the `automation` user with
  10-minute certificates from OpenBao ([AUTOMATION.md](AUTOMATION.md)).
- Never commit or share: SSH private keys, the recovery keys, the seal key, runner tokens, `~/.kube/config`.

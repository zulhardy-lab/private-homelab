# Publishing an app with a Cloudflare Tunnel

Some apps are meant to be seen by people outside your home: a game, a profile page. This guide publishes **one app** to
the internet without opening a single port on your router.

```
Visitor ─HTTPS─► Cloudflare ─► cloudflared (2 pods in the cluster) ─► the app's Service only
   <app>.<your-domain>          (the pods connect OUT to Cloudflare; nothing connects in)
```

The example app is `dreadnought` (production copy, namespace `dreadnought-prd`, Service `dreadnought`, port 80).

## Contents

- [Why a tunnel](#why-a-tunnel)
- [What you need](#what-you-need)
- [Step 1: create the tunnel (browser)](#step-1-create-the-tunnel-browser)
- [Step 2: install the connector (master01)](#step-2-install-the-connector-master01)
- [Step 3: store the tunnel token (master01)](#step-3-store-the-tunnel-token-master01)
- [Step 4: add the public hostname (browser)](#step-4-add-the-public-hostname-browser)
- [Step 5: limit who can open it (browser)](#step-5-limit-who-can-open-it-browser)
- [Step 6: test it](#step-6-test-it)
- [Publishing another app](#publishing-another-app)
- [Rotating or removing the tunnel](#rotating-or-removing-the-tunnel)
- [What this does not do](#what-this-does-not-do)

## Why a tunnel

| Option | Problem |
|---|---|
| Forward 80/443 on the router to Traefik | Shows your home IP, serves plain HTTP unless you set up certificates, and any app with an Ingress becomes reachable |
| **Cloudflare Tunnel** | Outbound only, free HTTPS, Cloudflare's DDoS and WAF in front, and **only the Service you name** is reachable |

It is separate from Tailscale (`docs/TAILSCALE.md`): Tailscale is for you, the tunnel is for visitors. Keep admin
things (SSH, the API, the dashboard, ArgoCD) off the tunnel.

## What you need

- A domain on Cloudflare (its nameservers are Cloudflare's, shown as **Active**).
- A Cloudflare account with **Zero Trust** (the free plan is enough).
- The app is deployed and works on the home network.

## Step 1: create the tunnel (browser)

In the Cloudflare dashboard, **Zero Trust**, **Networks**, **Tunnels**, **Create a tunnel**, type **Cloudflared**:

1. Name it `homelab`. The page shows install commands for Windows, macOS, Debian and Docker: **ignore them, do not
   install anything on your PC**. The connector runs in the cluster (steps 2 and 3).
2. The **token** is the long text starting with `eyJ` at the end of the command (after `install ` or `--token `). It is
   a secret: do not paste it into chat, a file or the repo. Keep this page open: the **Next** button stays locked
   ("Waiting for tunnel to connect") until the connector runs, so continue with step 2, then come back.

## Step 2: install the connector (master01)

Run on master01, in `~/private-homelab/ansible` (after `git pull`). It asks for your sudo password:

```bash
ansible-playbook -i inventory/hosts.ini playbooks/cloudflared.yml -K
```

This creates the `cloudflared` namespace and two pods. They wait until the token exists (next step). The playbook is
**not** part of the pipeline: it is run by hand, like `network.yml`. ArgoCD does not manage it either, because the
`platform` project may only deploy into `kube-system` (`docs/ARGOCD.md`).

## Step 3: store the tunnel token (master01)

On the Cloudflare page, click the **copy** button next to the command. Run on master01. Paste the copied command at the
hidden prompt (nothing is shown while you paste); the last word of it is the token and the rest is dropped. It prints the
length of what it kept (a token is over 100 characters; a small number means the paste was wrong, see below). The token
never appears in a file or in the process list:

```bash
read -rsp "Paste the copied command: " T; echo; T="${T##* }"; echo "token length: ${#T}"; kubectl -n cloudflared create secret generic tunnel-token --from-literal=token="$T"; unset T
```

If the length is small, delete the Secret (`kubectl -n cloudflared delete secret tunnel-token`) and run it again.

Run on master01. Both pods should show `1/1 Running` within a minute, on two different workers:

```bash
kubectl -n cloudflared get pods -o wide
```

Back on the Cloudflare page, **Connection Status** changes to connected and **Next** unlocks.

## Step 4: add the public hostname (browser)

Cloudflare no longer asks for the hostname during setup: the tunnel's page (**Zero Trust**, **Networks**, **Tunnels**,
the tunnel) opens on **Overview**. Click **Add route** (or the **Routes** tab), then choose **Published application**
("publish local applications to the Internet via public hostname"). Not **Private hostname**, **Private CIDR** or
**Workers VPC**, which are for private access. Enter subdomain `dreadnought`, your domain, service type `HTTP`, URL
`dreadnought.dreadnought-prd.svc.cluster.local:80`, and save. Cloudflare creates the DNS record for you. The hostname
works for everyone right away, so do step 5 straight after. **Overview** should show 2 active replicas and **Healthy**.

## Step 5: limit who can open it (browser)

Do this **before** telling anyone the address. In **Zero Trust**, **Access**, **Applications**, **Add an application**,
**Self-hosted**: the hostname from step 1, and an **Allow** policy for the email addresses you choose (visitors get a
one-time code by email). Later, to open it to everyone, change the policy to **Bypass** for everyone.

## Step 6: test it

From a phone on **mobile data** (not your home Wi-Fi), open `https://dreadnought.<your-domain>`. You should get the
Access email prompt, then the game. On the home network `http://dreadnought.192.168.0.112.nip.io` keeps working.

## Publishing another app

1. In the dashboard, add another **Published application** route on the same tunnel, pointing at that app's Service.
2. In `ansible/files/k8s/cloudflared.yaml`, add a rule to the `cloudflared-egress` NetworkPolicy for that app's
   namespace and pod label, and port (the container port, not the Service port). Without it the connector cannot reach it.
3. Re-run step 2, and add an Access policy for the new hostname.

## Rotating or removing the tunnel

- **Rotate the token** (if it may have leaked): in the dashboard, the tunnel's **Refresh token**, then delete and
  re-create the Secret as in step 3 and run `kubectl -n cloudflared rollout restart deployment cloudflared` on master01.
- **Take the app offline**: delete its route in the dashboard (instant), or on master01
  `kubectl -n cloudflared scale deployment cloudflared --replicas=0`.
- **Remove everything**: delete the tunnel in the dashboard, then on master01 `kubectl delete namespace cloudflared`.

## What this does not do

- It does not protect the app's own bugs: anything the app serves is reachable by whoever Access lets in (or by
  everyone if you use Bypass).
- Cloudflare terminates HTTPS, so it sees the traffic between visitors and the app. That is normal for tunnels.
- The `cloudflared-egress` NetworkPolicy is only enforced if the cluster's network policy controller is on (it is in
  k3s by default). It limits where the connector can connect; it does not filter visitors.
- Verified on the homelab on 2026-12-04 with `dreadnought` (PRD): the tunnel showed Healthy with 2 replicas on two workers
  and the game loaded through Cloudflare. That the NetworkPolicy blocks other destinations was not tested (the image has no
  shell to test from).

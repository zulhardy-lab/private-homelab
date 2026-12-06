# Agent Instructions — homelab-V2

This file is the entry point for AI agents working in this
repository. Shared, repo-agnostic standards live in
`docs/agent-rules/` and apply in full; this file holds only what is
specific to the `homelab` repository.

## Shared standards

Read these first — they are not restated below.

| File | Covers |
|---|---|
| [`docs/agent-rules/coding-rules.md`](docs/agent-rules/coding-rules.md) | Engineering principles: correctness, simplicity, surgical changes, testing, error handling, code review |
| [`docs/agent-rules/security-rules.md`](docs/agent-rules/security-rules.md) | Secrets, credentials, authentication, input validation, least privilege, logging |
| [`docs/agent-rules/repository-rules.md`](docs/agent-rules/repository-rules.md) | Git workflow, PR process, commit authorship, CI/CD change approval |
| [`docs/agent-rules/azure-terraform-rules.md`](docs/agent-rules/azure-terraform-rules.md) | Terraform/Azure operating mode, restrictions, region/tags, cost controls, PR requirements for infra changes |
| [`docs/agent-rules/project-knowledge.md`](docs/agent-rules/project-knowledge.md) | Preserves project knowledge and reduces regressions when making changes. |

## Purpose

Platform repository: VM inventory, Ansible provisioning/bootstrap,
and the onboarding mechanism that other repos (`devops-projects`,
`homelab-lite`) deploy apps into.

## Layout

- Hosts: `master01` (192.168.0.110 — control plane: k3s server, GitHub
  Actions runner, OpenBao, Ansible), `K8s01` (.111 — Node01),
  `K8s02` (.112 — Node02). No Docker on any VM. All VMs are on Debian 13.8.0
- K8s01 and K8s02 are a cluster hosting both UAT and PRD namespaces
- Each app should have a minimum of 2 pods.
- ArgoCD (namespace `argocd`, `ansible/playbooks/argocd.yml`, `docs/ARGOCD.md`): the platform files `kube-state-metrics` and
  `descheduler` are only **observed**, with manual sync; Ansible still applies both, so do not give ArgoCD auto-sync for a
  file without removing its Ansible apply task. Apps from `devops-projects` that opt in (`apps/<app>/argocd.yaml`) are
  deployed by ArgoCD (Phase 2: project `apps`, ApplicationSet `apps`, Image Updater, account `approver`); the project must
  stay limited to the app deployer's kinds in `*-uat` / `*-prd`, never a Secret. Keep OpenBao, `app-platform.yaml` and the
  RBAC bootstrap files out of ArgoCD.
- OpenBao GitHub-login roles (set up by
  `scripts/bootstrap-automation.sh`; there are no Ansible roles, only
  playbooks in `ansible/playbooks/`): `platform` (accepts only
  `homelab.yml`) and `projects-check` / `projects-onboard` /
  `projects-uat` / `projects-prd` (accept only `devops-projects`'
  `apps.yml`).
- There is no app allowlist. `devops-projects` onboards every app under
  its `apps/` itself, as the `app-onboarder` account, by running this
  repo's `scripts/onboard-app.sh`. What onboarding may create is
  decided here: `ansible/files/k8s/app-deployer-rbac.yaml.tmpl` and
  `ansible/files/k8s/app-platform.yaml` (shared app ClusterRoles, the
  onboarder's RBAC and the ValidatingAdmissionPolicy that confines it).
  Keep the template and the admission policy in step; changing either
  needs the platform approval.
- Runner `master01` is registered at the GitHub **org** level (not this
  repo), labels `self-hosted`/`homelab`/`master`, so other repos in
  `zulhardy-lab` can use it too.

## Cross-repo rule

Any VM or cluster setup a project needs (new roles, playbooks,
inventory changes) is proposed here as a PR to `ansible/`.
`devops-projects` keeps no Ansible copies of its own.

## Change Tracking

All significant repository changes must be recorded in:

- `docs/changelog/changelog.md`
- `docs/changelog/bugfixes.md`

When making changes:
- New features go to "Added"
- Behavior changes go to "Changed"
- Defects go to "Fixed"
- Removed functionality goes to "Removed"

Bug investigations and remediations should also be recorded in `bugfixes.md`.

#!/usr/bin/env bash
# onboard-app.sh APP -> lets the devops-projects pipeline deploy APP to UAT and PRD:
#   namespaces APP-uat and APP-prd (both environments run on both workers, k8s01 and k8s02), each with a
#   ServiceAccount "deployer" bound to the shared deployer rules (only inside that namespace), which the OpenBao
#   broker may mint tokens for. Everything comes from ansible/files/k8s/app-deployer-rbac.yaml.tmpl.
# Safe to run again (everything is "apply").
#
# No OpenBao step: OpenBao's uat-deployer / prd-deployer roles pick the namespace by its env label, so a new app
# needs no new OpenBao role.
#
# Who runs it, with KUBECONFIG set:
#   - devops-projects' apps pipeline, for every app under apps/, as app-onboarder (limited by the admission policy
#     in ansible/files/k8s/app-platform.yaml). It checks out this script from this repo's main.
#   - this repo's pipeline (scripts/ci-homelab.sh) and the bootstrap, with an admin token, to re-apply the template
#     to the apps that are already onboarded.
set -euo pipefail
cd "$(dirname "$0")/.."
app="${1:?usage: onboard-app.sh APP}"

if ! [[ "${app}" =~ ^[a-z0-9]([-a-z0-9]{0,38}[a-z0-9])?$ ]]; then  # + "-uat"/"-prd" stays a valid namespace
  echo "App name '${app}' must be lowercase letters, digits and '-', 1-40 characters (it becomes a namespace)." >&2
  exit 1
fi
case "${app}" in default|openbao|kube-*) echo "'${app}' is a reserved namespace name." >&2; exit 1 ;; esac

for env in uat prd; do
  echo "== Onboarding ${app} (${env}, namespace ${app}-${env})"
  sed -e "s|__APP__|${app}|g" -e "s|__ENV__|${env}|g" ansible/files/k8s/app-deployer-rbac.yaml.tmpl | kubectl apply -f -
done
echo "Onboarded ${app} (uat and prd)."

#!/usr/bin/env bash
# Lint checks and the dashboard's unit tests, for every PR. Pipeline YAML only calls this script, so the same
# checks can move to Azure Pipelines later without rewriting the logic.
set -euo pipefail

cd "$(dirname "$0")/.."

echo "== yamllint =="
yamllint -d relaxed .

echo "== ansible syntax-check =="
cd ansible
for pb in playbooks/*.yml; do
  ansible-playbook --syntax-check "$pb"
done

echo "== ansible-lint =="
ansible-lint playbooks/

echo "== shellcheck =="
cd ..
command -v shellcheck >/dev/null || { echo "shellcheck not installed" >&2; exit 1; }
shellcheck scripts/*.sh scripts/lib/*.sh

echo "== ArgoCD manifests (namespaces, Image Updater limits, apps project and ApplicationSet, approver account) =="
python3 -I scripts/lib/check-argocd-namespaces.py ansible/files/k8s/argocd.yaml
python3 -I scripts/lib/check-argocd-image-updater.py ansible/files/k8s/argocd-image-updater.yaml
python3 -I scripts/lib/check-argocd-apps.py ansible/files/k8s/argocd-apps.yaml ansible/files/k8s/argocd-image-updater-apps.yaml
python3 -I scripts/lib/check-argocd-rbac.py ansible/files/k8s/argocd.yaml

echo "== dashboard tests =="
python3 -B -m unittest discover -s dashboard/tests -v

echo "== cnpg-rebuild tests =="
python3 -B -m unittest discover -s cnpg-rebuild/tests -v

echo "All checks passed."

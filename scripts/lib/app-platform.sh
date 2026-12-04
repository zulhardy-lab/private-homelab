# shellcheck shell=bash
# Sourced. Needs an ADMIN kubeconfig in KUBECONFIG. Run from the repo root.
#
#   onboarded_apps     -> prints the apps that are onboarded (namespaces labelled homelab.zulhardy/app), one per line
#   apply_app_platform -> applies ansible/files/k8s/app-platform.yaml (shared ClusterRoles, app-onboarder, the
#                         admission policy), moves app namespaces off the old per-namespace Roles, then re-applies
#                         the template to every onboarded app. Safe to repeat.
#
# Which apps exist is decided by devops-projects (a folder under apps/ is enough): its pipeline onboards new apps
# itself, as app-onboarder. This repo no longer keeps a list; it only keeps the onboarded apps up to date with the
# template.

onboarded_apps() {
  kubectl get namespaces -l homelab.zulhardy/app \
    -o jsonpath='{range .items[*]}{.metadata.labels.homelab\.zulhardy/app}{"\n"}{end}' | sed '/^$/d' | sort -u
}

apply_app_platform() {
  kubectl apply -f ansible/files/k8s/app-platform.yaml

  # One-time migration (no-op afterwards): app namespaces used to get their own Roles. A RoleBinding's roleRef
  # can't be changed, so the old bindings are deleted and the template recreates them below, pointing at the
  # shared ClusterRoles. Each binding is missing for a few seconds only.
  local ns name kind
  for ns in $(kubectl get namespaces -l homelab.zulhardy/app -o jsonpath='{.items[*].metadata.name}'); do
    for name in deployer openbao-mint-deployer-token app-reader; do
      kind="$(kubectl -n "${ns}" get rolebinding "${name}" -o jsonpath='{.roleRef.kind}' 2>/dev/null || true)"
      if [ "${kind}" = "Role" ]; then
        echo "  ${ns}: replacing RoleBinding ${name} (old per-namespace Role)"
        kubectl -n "${ns}" delete rolebinding "${name}"
      fi
      kubectl -n "${ns}" delete role "${name}" --ignore-not-found
    done
  done

  local apps app
  apps="$(onboarded_apps)"
  [ -n "${apps}" ] || { echo "  No onboarded apps yet (devops-projects onboards them)."; return 0; }
  while read -r app; do
    scripts/onboard-app.sh "${app}"
  done <<< "${apps}"
}

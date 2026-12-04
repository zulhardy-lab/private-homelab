#!/usr/bin/env bash
# Managed by Ansible (homelab repo). Run every 30 seconds on master01 by homelab-status.timer, as node_exporter.
# Writes two metrics for node_exporter's textfile collector:
#   homelab_openbao_sealed      1 = sealed, 0 = unsealed (from OpenBao's health endpoint, which needs no token)
#   homelab_runner_service_up   1 = the GitHub runner's service is active (says nothing about idle or busy)
# A figure that can't be read is left out, so it shows as unknown instead of healthy.
set -uo pipefail

dir="${TEXTFILE_DIR:-/var/lib/node_exporter/textfile}"
bao_url="${BAO_HEALTH_URL:-https://127.0.0.1:8200/v1/sys/health}"
bao_ca="${BAO_CA:-/etc/openbao/tls-ca.crt}"

tmp="$(mktemp "${dir}/.homelab.XXXXXX")" || exit 1
trap 'rm -f "${tmp}"' EXIT

# No --fail: a sealed OpenBao answers with an error status and still says "sealed": true.
if sealed="$(curl -sS --max-time 5 --cacert "${bao_ca}" "${bao_url}" | python3 -I -c '
import json, sys
value = json.load(sys.stdin)["sealed"]
if not isinstance(value, bool):
    sys.exit("sealed is not true or false")
print(int(value))')"; then
  printf '# TYPE homelab_openbao_sealed gauge\nhomelab_openbao_sealed %s\n' "${sealed}" >> "${tmp}"
else
  echo "Could not read OpenBao's status." >&2
fi

if units="$(systemctl list-unit-files --no-legend 'actions.runner.*.service')" && [ -n "${units}" ]; then
  up=0
  while read -r unit _; do
    if systemctl is-active --quiet "${unit}"; then up=1; fi
  done <<< "${units}"
  printf '# TYPE homelab_runner_service_up gauge\nhomelab_runner_service_up %s\n' "${up}" >> "${tmp}"
else
  echo "No GitHub runner service found." >&2
fi

# Readable by node_exporter, and replaced in one step so it is never read half-written.
chmod 0644 "${tmp}" && mv "${tmp}" "${dir}/homelab.prom"

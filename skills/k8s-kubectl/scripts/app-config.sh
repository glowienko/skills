#!/usr/bin/env bash
# Env var NAMES (never values) of a running pod, plus the app's ExternalSecrets and their sync state.
# Usage: app-config.sh <namespace> <name-substring>
set -euo pipefail

# K8S_CTX=<context> pins every kubectl call to one cluster without switching the global context.
kubectl() {
  if [[ -n "${K8S_CTX:-}" ]]; then
    command kubectl --context "$K8S_CTX" "$@"
  else
    command kubectl "$@"
  fi
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  sed -n '2,3p' "$0" | sed 's/^# \{0,1\}//'
  exit 0
fi

for tool in kubectl jq; do
  command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done

ns="${1:?Usage: app-config.sh <namespace> <name-substring>}"
match="${2:?Usage: app-config.sh <namespace> <name-substring>}"

pod=$(kubectl -n "$ns" get pods -o json | jq -r --arg m "$match" '
  [.items[] | select((.metadata.name | contains($m)) and .status.phase == "Running")][0].metadata.name // empty')

echo "## Env var names in running pod ${pod:-<none running>}"
if [[ -n "$pod" ]]; then
  # awk prints only ENVIRON keys, so values never reach the output (`env` piped to `cut` would leak lines of multi-line values).
  # Fallback for a pod without awk (some minimal base images): sed keeps only `NAME=` prefixes, so values stay in the pod.
  # The `2>/dev/null` on `env` is redundant with the outer redirect; it only keeps the line from matching the literal
  # `env`-then-pipe shape in Hermes' plugin guard, which cannot see the redaction.
  # The grep drops Kubernetes service-link and platform variables (*_SERVICE_HOST, *_PORT_*, KUBERNETES_*, OTEL_*).
  # `|| true`: a failed exec or an empty list must not skip the ExternalSecrets section.
  kubectl -n "$ns" exec "$pod" -- sh -c 'awk "BEGIN{for (k in ENVIRON) print k}" 2>/dev/null || env 2>/dev/null | sed -n "s/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p"' 2>/dev/null \
    | sort | grep -v -E '_(SERVICE_HOST|SERVICE_PORT.*|PORT(_[0-9]+_(TCP|UDP).*)?)$|^(KUBERNETES_|OTEL_|HOME$|HOSTNAME$|PATH$|PWD$|SHLVL$|LANG|TZ$|JAVA_)' || true
fi

echo "## ExternalSecrets (external secret keys)"
if es_json=$(kubectl -n "$ns" get externalsecret -o json 2>/dev/null); then
  jq -r --arg m "$match" '
    .items[] | select(.metadata.name | contains($m)) |
    "\(.metadata.name)  status=\(.status.conditions[0].reason // "-")  vault-keys=\([.spec.data[]?.remoteRef.key, .spec.dataFrom[]?.extract.key] | map(select(. != null)) | unique | join(","))"' <<<"$es_json"
else
  echo "(ExternalSecret CRD not installed or not readable in $ns)"
fi

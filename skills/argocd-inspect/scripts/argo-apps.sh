#!/usr/bin/env bash
# List Argo CD Applications whose name, repo URL or destination matches a substring.
# Reads the Application CRs from the `argocd` namespace of the current kube context
# (switch context first with `kubectl config use-context <context>`).
# Usage: argo-apps.sh <substring>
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
  sed -n '2,5p' "$0" | sed 's/^# \{0,1\}//'
  exit 0
fi

for tool in kubectl jq; do
  command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done

match="${1:?Usage: argo-apps.sh <substring>}"

kubectl -n argocd get applications.argoproj.io -o json | jq -r --arg m "$match" '
  .items[]
  | select((.metadata.name | contains($m))
        or any((.spec.sources // [.spec.source])[]?; .repoURL // "" | contains($m))
        or (.spec.destination.namespace // "" | contains($m)))
  | (.spec.sources // [.spec.source]) as $src
  | "\(.metadata.name)
    sync=\(.status.sync.status)  health=\(.status.health.status)  revisions=\(.status.sync.revisions // [.status.sync.revision] | join(","))
    appset=\([.metadata.ownerReferences[]? | .name] | join(",") | if . == "" then "-" else . end)  created=\(.metadata.creationTimestamp)  finalizers=\(.metadata.finalizers // [] | join(",") | if . == "" then "none" else . end)
    dest=\(.spec.destination.namespace)  syncPolicy=\(.spec.syncPolicy | tojson)
    sources=\([$src[] | (.repoURL + " " + (.targetRevision // "") + " " + (.chart // .path // ""))] | join(" | "))
    lastOp=\(.status.operationState.phase // "-"): \((.status.operationState.message // "-")[0:300])
    conditions=\([.status.conditions[]? | "\(.type): \(.message[0:200])"] | unique | join(" | ") | if . == "" then "none" else . end)
    drift=\([(.status.resources // [])[] | select(.status == "OutOfSync" or (.health.status? and .health.status != "Healthy")) | "\(.kind)/\(.name) \(.status)/\(.health.status // "-")"] | join(", ") | if . == "" then "none" else . end)"'

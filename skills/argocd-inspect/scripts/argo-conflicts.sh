#!/usr/bin/env bash
# Find Kubernetes objects claimed by more than one Argo CD Application in a namespace.
# Two apps owning the same Deployment/Service/Ingress overwrite each other on every sync;
# the classic cause is a renamed GitHub repo that left its old app definition behind.
# Usage: argo-conflicts.sh <destination-namespace>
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

ns="${1:?Usage: argo-conflicts.sh <destination-namespace>}"

kubectl -n argocd get applications.argoproj.io -o json | jq -r --arg ns "$ns" '
  [ .items[] | select(.spec.destination.namespace == $ns) | .metadata.name as $app
    | (.status.resources // [])[] | {key: "\(.kind)/\(.name)", app: $app} ]
  | group_by(.key) | map(select(length > 1))
  | if length == 0 then "No objects claimed by more than one app in \($ns)."
    else .[] | "\(.[0].key)  <- \(map(.app) | join("  AND  "))" end'

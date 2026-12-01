#!/usr/bin/env bash
# What our identity may do on the current Kubernetes cluster: Argo CD objects, workloads in a namespace, Cilium.
# Usage: k8s-access.sh <namespace>
# Decides the route for a change: Argo patch denied -> git or argo-manual-sync.sh; workload apply allowed -> manual sync works.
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
  sed -n '2,4p' "$0" | sed 's/^# \{0,1\}//'
  exit 0
fi

command -v kubectl >/dev/null || { echo "Missing kubectl" >&2; exit 1; }

ns="${1:?Usage: k8s-access.sh <namespace>}"

checks=(
  "get applications.argoproj.io -n argocd"
  "patch applications.argoproj.io -n argocd"
  "get deployments -n $ns"
  "patch deployments -n $ns"
  "create deployments -n $ns"
  "delete pods -n $ns"
  "create pods/exec -n $ns"
  "create pods/ephemeralcontainers -n $ns"
  "get secrets -n $ns"
  "list ciliumnetworkpolicies.cilium.io -n $ns"
  "list ciliumendpoints.cilium.io -n $ns"
)
for check in "${checks[@]}"; do
  # shellcheck disable=SC2086 # word-splitting the check into verb/resource/flags is intended
  answer=$(kubectl auth can-i $check 2>&1 | grep -vE '^(Warning:|$)' | head -1 | cut -c1-40) || true
  printf '%-4s %s\n' "${answer%% *}" "$check"
done

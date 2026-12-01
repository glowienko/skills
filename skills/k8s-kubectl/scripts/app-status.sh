#!/usr/bin/env bash
# One-shot status of an app: deployments, active ReplicaSets, pods, and warning events.
# Usage: app-status.sh <namespace> <name-substring>
# The substring matches Kubernetes object names, which come from helm `metadata.name`
# and can differ from the GitHub repo name (e.g. after a repo rename).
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

ns="${1:?Usage: app-status.sh <namespace> <name-substring>}"
match="${2:?Usage: app-status.sh <namespace> <name-substring>}"

echo "## Deployments"
kubectl -n "$ns" get deploy -o json | jq -r --arg m "$match" '
  .items[] | select(.metadata.name | contains($m)) |
  "\(.metadata.name)  ready=\(.status.readyReplicas // 0)/\(.spec.replicas)  image=\(.spec.template.spec.containers[0].image)  argo-instance=\(.metadata.labels["app.kubernetes.io/instance"] // "-")"'

echo "## ReplicaSets with replicas > 0"
kubectl -n "$ns" get rs -o json | jq -r --arg m "$match" '
  .items[] | select((.metadata.name | contains($m)) and (.spec.replicas > 0)) |
  "\(.metadata.name)  desired=\(.spec.replicas) ready=\(.status.readyReplicas // 0)  image=\(.spec.template.spec.containers[0].image)  created=\(.metadata.creationTimestamp)"'

echo "## Pods"
pods_json=$(kubectl -n "$ns" get pods -o json)
jq -r --arg m "$match" '
  .items[] | select(.metadata.name | contains($m)) |
  (.status.containerStatuses // [])[0] as $c |
  .spec.containers[0].resources as $r |
  "\(.metadata.name)  phase=\(.status.phase)  ready=\($c.ready // false)  restarts=\($c.restartCount // 0)  state=\(($c.state // {}) | keys[0] // "-")/\($c.state.waiting.reason // $c.state.terminated.reason // "-")  node=\(.spec.nodeName // "-")  started=\(.status.startTime // "-")
    last-exit=\($c.lastState.terminated.reason // "-")/\($c.lastState.terminated.exitCode // "-")  mem=\($r.requests.memory // "-")/\($r.limits.memory // "-") (request/limit)"' <<<"$pods_json"

# CrashLoopBackOff hides the cause in lastState: OOMKilled/137 means the memory limit, Error/1 means the app exited.
echo "## Routing (ingress host -> service -> ready endpoints)"
kubectl -n "$ns" get ingress -o json | jq -r --arg m "$match" '
  .items[] | select(.metadata.name | contains($m)) |
  "ingress \(.metadata.name)  hosts=\([.spec.rules[]?.host] | join(","))  backends=\([.spec.rules[]?.http.paths[]?.backend.service | "\(.name):\(.port.number // .port.name)"] | unique | join(","))"'
for svc in $(kubectl -n "$ns" get svc -o json | jq -r --arg m "$match" '.items[] | select(.metadata.name | contains($m)) | .metadata.name'); do
  # Zero ready endpoints means no pod passes readiness or the selector matches no pod labels.
  kubectl -n "$ns" get endpointslices -l "kubernetes.io/service-name=$svc" -o json | jq -r --arg s "$svc" '
    [.items[].endpoints[]?] | "service \($s)  endpoints ready=\(map(select(.conditions.ready)) | length)/\(length)"'
done

echo "## Warning events (latest per object; events linger ~1h, so compare 'last' with pod start times)"
kubectl -n "$ns" get events --field-selector type=Warning -o json | jq -r --arg m "$match" '
  [.items[] | select(.involvedObject.name | contains($m))]
  | group_by(.involvedObject.name) | .[] | max_by(.lastTimestamp // .eventTime)
  | "\(.involvedObject.kind)/\(.involvedObject.name)  \(.reason) x\(.count // 1)  last=\(.lastTimestamp // .eventTime)  \(.message[0:400])"'

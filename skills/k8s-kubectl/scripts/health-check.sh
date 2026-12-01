#!/usr/bin/env bash
# Port-forward a deployment and probe Spring Boot actuator health plus one API path.
# Usage: health-check.sh <namespace> <deployment> [api-path] [mgmt-port] [app-port]
# <deployment> may also be kind/name, e.g. statefulset/my-service.
# Defaults: api-path=/ mgmt-port=8081 app-port=8080 HEALTH_BASE_PATH=/actuator
# Set HEALTH_BASE_PATH=/manage (or similar) if your service overrides management.endpoints.web.base-path.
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
  sed -n '2,6p' "$0" | sed 's/^# \{0,1\}//'
  exit 0
fi

for tool in kubectl curl; do
  command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done

ns="${1:?Usage: health-check.sh <namespace> <deployment> [api-path] [mgmt-port] [app-port]}"
deploy="${2:?Usage: health-check.sh <namespace> <deployment> [api-path] [mgmt-port] [app-port]}"
api="${3:-/}"
api="/${api#/}"
target="$deploy"
[[ "$target" == */* ]] || target="deploy/$target"
mgmt="${4:-8081}"
app="${5:-8080}"
base_path="${HEALTH_BASE_PATH:-/actuator}"
base_path="/${base_path#/}"
base_path="${base_path%/}"

# ":port" lets kubectl pick free local ports, so busy ports or concurrent runs cannot hit another forward.
log=$(mktemp "${TMPDIR:-/tmp}/k8s-health-pf.XXXXXX")
if [[ "$mgmt" == "$app" ]]; then
  kubectl -n "$ns" port-forward "$target" ":$mgmt" >"$log" 2>&1 &
else
  kubectl -n "$ns" port-forward "$target" ":$mgmt" ":$app" >"$log" 2>&1 &
fi
pf=$!
trap '{ kill "$pf" && wait "$pf"; } 2>/dev/null || true; rm -f "$log"' EXIT

lm=""; la=""
for _ in $(seq 1 40); do
  lm=$(sed -n "s/^Forwarding from 127.0.0.1:\([0-9]*\) -> $mgmt\$/\1/p" "$log" | head -1)
  if [[ "$mgmt" == "$app" ]]; then
    la="$lm"
  else
    la=$(sed -n "s/^Forwarding from 127.0.0.1:\([0-9]*\) -> $app\$/\1/p" "$log" | head -1)
  fi
  [[ -n "$lm" && -n "$la" ]] && break
  kill -0 "$pf" 2>/dev/null || break
  sleep 0.5
done
if [[ -z "$lm" || -z "$la" ]]; then
  echo "port-forward to $target failed:" >&2
  cat "$log" >&2
  exit 1
fi

echo "health:     $(curl -s -m 10 "localhost:$lm${base_path}/health")"
echo "liveness:   HTTP $(curl -s -m 10 -o /dev/null -w '%{http_code}' "localhost:$lm${base_path}/health/liveness")"
echo "readiness:  HTTP $(curl -s -m 10 -o /dev/null -w '%{http_code}' "localhost:$lm${base_path}/health/readiness")"
echo "api $api:  HTTP $(curl -s -m 10 -o /dev/null -w '%{http_code}' "localhost:$la$api")  (401 without a token is expected for secured APIs)"

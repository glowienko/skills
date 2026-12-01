#!/usr/bin/env bash
# Logs of every pod of an app, JSON log lines flattened to "LEVEL logger message".
# Usage: app-logs.sh <namespace> <name-substring> [regex] [--previous] [--since=<duration>]
#   regex       only print lines whose message, logger, level or stack trace match (Python regex)
#   --previous  read the previous container instance (after a crash/restart)
#   --since=10m only lines newer than the duration (is the failure still happening?)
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

for tool in kubectl jq python3; do
  command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done

usage="Usage: app-logs.sh <namespace> <name-substring> [regex] [--previous] [--since=<duration>]"
ns="${1:?$usage}"
match="${2:?$usage}"
shift 2
regex=""
since=""
# --previous with --all-containers fails on the never-restarted otel init container, so read only the default container then.
opts="--all-containers"
for arg in "$@"; do
  case "$arg" in
    --previous) opts="--previous" ;;
    --since=*) since="$arg" ;;
    *) regex="$arg" ;;
  esac
done
opts="$opts $since"

pods=$(kubectl -n "$ns" get pods -o json | jq -r --arg m "$match" '.items[] | select(.metadata.name | contains($m)) | .metadata.name')
if [[ -z "$pods" ]]; then
  echo "No pods matching '$match' in $ns." >&2
  exit 1
fi

for pod in $pods; do
  echo "######## $pod"
  # kubectl errors (e.g. no previous container) go to stderr unfiltered; one failing pod must not stop the loop.
  # shellcheck disable=SC2086
  { kubectl -n "$ns" logs "$pod" $opts | REGEX="$regex" python3 -c '
import json, os, re, sys
sys.stdin.reconfigure(errors="replace")
rx = re.compile(os.environ["REGEX"]) if os.environ["REGEX"] else None
for raw in sys.stdin:
    raw = raw.rstrip("\n")
    try:
        m = json.loads(raw)
        lvl, lg, msg = m.get("level", ""), m.get("logger_name", "").split(".")[-1], m.get("message", "")
        st = m.get("stack_trace", "")
    except (ValueError, AttributeError):
        lvl, lg, msg, st = "", "", raw, ""
    line = f"{lvl:5} {lg[:30]:30} {msg[:300]}"
    if rx and not rx.search(f"{lvl} {lg} {msg} {st}"):
        continue
    print(line)
    if st:
        print("      " + st[:600].replace("\n", "\n      "))
'; } || true
done

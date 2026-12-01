#!/usr/bin/env bash
# Cilium network policies of an app: whether they are enforced, and which peers they allow.
# Usage: app-netpol.sh <namespace> <name-substring> [host...]
#   host  check each host against the app's toFQDNs egress rules (e.g. a Kafka bootstrap or HTTP client host)
# If the namespace carries an `allow-all` CiliumNetworkPolicy, apps listed in its NotIn selector
# are excluded from it so only their own CiliumNetworkPolicy applies.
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

for tool in kubectl jq; do
  command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }
done

ns="${1:?Usage: app-netpol.sh <namespace> <name-substring> [host...]}"
match="${2:?Usage: app-netpol.sh <namespace> <name-substring> [host...]}"

if ! cnp=$(kubectl -n "$ns" get ciliumnetworkpolicies.cilium.io -o json 2>/dev/null); then
  echo "CiliumNetworkPolicy CRD not installed or not readable in $ns." >&2
  exit 0
fi
if ! jq -e --arg m "$match" 'any(.items[]; .metadata.name != "allow-all" and (.metadata.name | contains($m)))' <<<"$cnp" >/dev/null; then
  echo "No CiliumNetworkPolicy matching '$match' in $ns: only namespace default policy (if any) applies."
  exit 0
fi

echo "## Enforcement"
jq -r --arg m "$match" '
  [.items[] | select(.metadata.name == "allow-all") | .spec.endpointSelector.matchExpressions[]?
    | select(.key == "app.kubernetes.io/name" and .operator == "NotIn") | .values[]] as $excluded
  | if ([.items[] | select(.metadata.name == "allow-all")] | length) == 0
    then "no allow-all policy in namespace: app policies are enforced"
    else ([$excluded[] | select(contains($m))] as $hit
      | if ($hit | length) > 0 then "ENFORCED  \($hit | join(",")) excluded from allow-all: undeclared traffic is dropped"
        else "allow-all still covers apps matching \($m): app policies are not limiting traffic yet" end)
    end' <<<"$cnp"

echo "## Allowed peers per policy rule"
jq -r --arg m "$match" '
  .items[] | select(.metadata.name != "allow-all" and (.metadata.name | contains($m))) | .metadata.name as $p
  | ((.specs // []) + (if .spec then [.spec] else [] end))[]
  | "\($p): \(.description // "-")",
    (.ingress[]? | "    in  from=\([.fromEndpoints[]?.matchLabels | "\(.["io.kubernetes.pod.namespace"] // "?")/\(.["app.kubernetes.io/name"] // .["app.kubernetes.io/instance"] // "?")"] + [.fromEntities[]?] | join(","))  ports=\([.toPorts[]?.ports[]?.port] | join(","))"),
    (.egress[]? | "    out to=\([.toEndpoints[]?.matchLabels | "\(.["io.kubernetes.pod.namespace"] // "?")/\(.["app.kubernetes.io/name"] // .["app.kubernetes.io/instance"] // "?")"] + [.toServices[]?.k8sService | "svc:\(.namespace)/\(.serviceName)"] + [.toFQDNs[]? | .matchName // .matchPattern] + [.toCIDR[]?, .toEntities[]?] | join(","))  ports=\([.toPorts[]?.ports[]?.port] | join(","))")' <<<"$cnp"

# Cilium switches an endpoint to default-deny egress as soon as ANY rule selecting it has an egress section.
# Charts that inject an OpenTelemetry egress rule for every pod with the otel inject annotation
# cause an app with no egress of its own in helm values to reach only the OTel collector.
echo "## Egress verdict"
jq -r --arg m "$match" '
  [.items[] | select(.metadata.name != "allow-all" and (.metadata.name | contains($m)))
   | ((.specs // []) + (if .spec then [.spec] else [] end))[] | select(.egress) | .description // "-"] as $rules
  | if ($rules | length) == 0 then "egress open: no rule of this app restricts egress"
    else "egress DEFAULT-DENY (rules with egress: \($rules | join("; "))): every host, service and FQDN not listed above is dropped" end' <<<"$cnp"

# Optional: check named hosts against the toFQDNs rules (Cilium `*` matches within one DNS label).
shift 2
for host in "$@"; do
  jq -r --arg m "$match" --arg h "$host" '
    [.items[] | select(.metadata.name != "allow-all" and (.metadata.name | contains($m)))
     | ((.specs // []) + (if .spec then [.spec] else [] end))[] | .egress[]?.toFQDNs[]?
     | if .matchName then select(.matchName == $h) | .matchName
       else .matchPattern as $p | select($h | test("^" + ($p | gsub("\\."; "\\.") | gsub("\\*"; "[^.]*")) + "$")) | $p end] as $hit
    | if ($hit | length) > 0 then "host \($h): allowed by \($hit | join(","))" else "host \($h): NOT in any toFQDNs rule" end' <<<"$cnp"
done

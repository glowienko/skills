#!/usr/bin/env bash
# Sync an Argo CD Application by hand: render it exactly as Argo does, diff it, and (with --apply) apply it.
# For when Argo will not sync and we cannot make it: `automated` without `selfHeal` never retries a revision
# whose sync failed, a redeploy of an unchanged revision is a no-op, and our RBAC denies patching Applications.
# Workload namespaces do allow apply, so this does Argo's job with Argo's tracking metadata kept intact.
# Usage: argo-manual-sync.sh <app-name> [--apply --yes]
#   default        render + reference check + kubectl diff (read-only)
#   --apply --yes  kubectl apply the render, then wait for every Deployment rollout. Needs explicit approval.
# Supports the multi-source shape: a `ref: values` git source + a helm chart source from an OCI registry.
# Needs helm, yq, jq, gh (and az only for Azure ACR OCI charts); work dir ${TMPDIR:-/tmp}/argo-manual-sync/<app>.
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
  sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'
  exit 0
fi

app="${1:?Usage: argo-manual-sync.sh <app-name> [--apply --yes]}"
shift
if ! [[ "$app" =~ ^[a-z0-9]([-a-z0-9]*[a-z0-9])?$ ]]; then
  echo "ERROR: invalid Argo CD app name '$app' (expected Kubernetes DNS label: ^[a-z0-9]([-a-z0-9]*[a-z0-9])?\$)" >&2
  exit 2
fi

mode="diff"
confirmed=false
while [[ $# -gt 0 ]]; do
  case "$1" in
    --apply) mode="apply"; shift ;;
    --yes)   confirmed=true; shift ;;
    -h|--help) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "ERROR: unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [[ "$mode" == "apply" && "$confirmed" != true ]]; then
  echo "REFUSED: --apply requires --yes (confirm explicitly with the user before mutating the cluster)." >&2
  exit 2
fi

for tool in helm yq jq gh kubectl; do
  command -v "$tool" >/dev/null || { echo "Missing $tool (install via your package manager, e.g. brew install $tool)" >&2; exit 1; }
done

work="${TMPDIR:-/tmp}/argo-manual-sync/$app"
rm -rf "$work" && mkdir -p "$work/values"

app_json=$(kubectl -n argocd get applications.argoproj.io "$app" -o json)
ns=$(jq -r '.spec.destination.namespace' <<<"$app_json")
values_src=$(jq -c '.spec.sources[]? | select(.ref == "values")' <<<"$app_json")
chart_src=$(jq -c '.spec.sources[]? | select(.chart)' <<<"$app_json")
if [[ -z "$values_src" || -z "$chart_src" ]]; then
  echo "Unsupported source shape; expected a 'ref: values' source plus a helm chart source:" >&2
  jq '.spec.source // .spec.sources' <<<"$app_json" >&2
  exit 1
fi

repo=$(jq -r '.repoURL | sub("^https://github.com/"; "") | sub("^git@github.com:"; "") | sub("\\.git$"; "")' <<<"$values_src")
rev=$(jq -r '.targetRevision' <<<"$values_src")
registry=$(jq -r '.repoURL' <<<"$chart_src")
chart=$(jq -r '.chart' <<<"$chart_src")
chart_version=$(jq -r '.targetRevision' <<<"$chart_src")
release=$(jq -r '.helm.releaseName // empty' <<<"$chart_src")
release="${release:-$app}"
echo "## Source: $repo@$rev  chart=$registry/$chart:$chart_version  release=$release  namespace=$ns"

# Value files in Argo's order; a file listed twice is passed twice, as Argo does.
helm_args=()
i=0
while read -r vf; do
  path="${vf#\$values/}"; path="${path#./}"
  i=$((i + 1)); out="$work/values/$i.yml"
  gh api "repos/$repo/contents/$path?ref=$rev" --jq .content | base64 -d >"$out"
  helm_args+=(-f "$out")
  echo "values $i: $path"
done < <(jq -r '.helm.valueFiles[]?' <<<"$chart_src")
if jq -e '.helm.valuesObject // empty' <<<"$chart_src" >/dev/null; then
  jq '.helm.valuesObject' <<<"$chart_src" | yq -P >"$work/values/inline.yml"
  helm_args+=(-f "$work/values/inline.yml")
fi
while IFS=$'\t' read -r pname pval; do
  [[ -n "$pname" ]] || continue
  escaped_val="${pval//,/\\,}"
  helm_args+=(--set-string "${pname}=${escaped_val}")
done < <(jq -r '.helm.parameters[]? | "\(.name)\t\(.value)"' <<<"$chart_src")

if ! helm pull "oci://$registry/$chart" --version "$chart_version" --untar -d "$work" >/dev/null 2>&1; then
  if [[ "$registry" == *.azurecr.io ]] && command -v az >/dev/null; then
    az acr login -n "${registry%%.*}" >/dev/null
    helm pull "oci://$registry/$chart" --version "$chart_version" --untar -d "$work" >/dev/null
  else
    echo "Failed to pull oci://$registry/$chart:$chart_version — log in to the OCI registry first (e.g. helm registry login $registry)." >&2
    exit 1
  fi
fi

kube_version=$(kubectl version -o json 2>/dev/null | jq -r '.serverVersion.gitVersion')
api_args=()
while read -r api; do api_args+=("--api-versions=$api"); done < <(kubectl api-versions)
rendered="$work/rendered.yaml"
helm template "$release" "$work/$(basename "$chart")" -n "$ns" --kube-version "$kube_version" \
  "${api_args[@]}" "${helm_args[@]}" >"$rendered"

# Keep Argo's ownership: copy its tracking scheme from a live object of this app.
first=$(jq -r '.status.resources[0] | "\(.kind).\(.group // "" | if . == "" then "" else . end)/\(.name)" | sub("\\./"; "/")' <<<"$app_json")
live_ann=$(kubectl -n "$ns" get "$first" -o json 2>/dev/null | jq -r '.metadata.annotations["argocd.argoproj.io/tracking-id"] // empty')
if [[ -n "$live_ann" ]]; then
  APP="$app" NS="$ns" yq -i 'select(. != null) | .metadata.annotations."argocd.argoproj.io/tracking-id" =
    strenv(APP) + ":" + ((.apiVersion | split("/") | select(length == 2) | .[0]) // "") + "/" + .kind + ":"
    + (.metadata.namespace // strenv(NS)) + "/" + .metadata.name' "$rendered"
  echo "tracking: annotation"
else
  APP="$app" yq -i 'select(. != null) | .metadata.labels."app.kubernetes.io/instance" = strenv(APP)' "$rendered"
  echo "tracking: label app.kubernetes.io/instance"
fi

echo "## Objects: rendered vs owned by the app"
rendered_ids=$(yq -r 'select(. != null) | .kind + "/" + .metadata.name' "$rendered" | grep -v '^---' | sort)
owned_ids=$(jq -r '.status.resources[] | "\(.kind)/\(.name)"' <<<"$app_json" | sort)
comm -3 <(echo "$rendered_ids") <(echo "$owned_ids") | sed -e 's/^\t/  prune candidate (owned, not rendered; left in place): /' -e 's/^\([^ ]\)/  new: \1/'
echo "  rendered=$(wc -l <<<"$rendered_ids" | tr -d ' ') owned=$(wc -l <<<"$owned_ids" | tr -d ' ')"

echo "## Deployments: image and referenced objects"
missing=0
while IFS=$'\t' read -r kind name key; do
  case "$kind" in
    image) echo "  $name image=$key"; continue ;;
    secret) out=$(kubectl -n "$ns" describe secret "$name" 2>&1) || { echo "  MISSING secret/$name"; missing=1; continue; }
            [[ -z "$key" ]] || grep -qE "^$key:" <<<"$out" || { echo "  MISSING key $key in secret/$name"; missing=1; continue; } ;;
    configmap) out=$(kubectl -n "$ns" get configmap "$name" -o json 2>&1) || { echo "  MISSING configmap/$name"; missing=1; continue; }
               [[ -z "$key" ]] || jq -e --arg k "$key" '.data | has($k)' <<<"$out" >/dev/null || { echo "  MISSING key $key in configmap/$name"; missing=1; continue; } ;;
    serviceaccount) kubectl -n "$ns" get serviceaccount "$name" >/dev/null 2>&1 || { echo "  MISSING serviceaccount/$name"; missing=1; continue; } ;;
  esac
  echo "  ok $kind/$name${key:+ key=$key}"
done < <(yq -o=json 'select(.kind == "Deployment")' "$rendered" | jq -r '
  .metadata.name as $d | .spec.template.spec as $s
  | ($s.containers[] | "image\t\($d)/\(.name)\t\(.image)"),
    ([$s.containers[].env[]?.valueFrom.secretKeyRef | select(.) | "secret\t\(.name)\t\(.key)"]
     + [$s.containers[].envFrom[]?.secretRef | select(.) | "secret\t\(.name)\t"]
     + [$s.containers[].env[]?.valueFrom.configMapKeyRef | select(.) | "configmap\t\(.name)\t\(.key)"]
     + [$s.containers[].envFrom[]?.configMapRef | select(.) | "configmap\t\(.name)\t"]
     + [$s.volumes[]?.secret.secretName | select(.) | "secret\t\(.)\t"]
     + [$s.volumes[]?.configMap.name | select(.) | "configmap\t\(.)\t"]
     + ["serviceaccount\t\($s.serviceAccountName // "default")\t"] | unique[])')

if [[ "$mode" == "diff" ]]; then
  echo "## Diff against the cluster (server-side dry run)"
  kubectl -n "$ns" diff -f "$rendered" >"$work/diff.txt" 2>&1 || true
  grep -E '^[+-] ' "$work/diff.txt" | grep -vE 'generation:|resourceVersion|helm.sh/chart' | head -150 || true
  echo "## Full diff: $work/diff.txt   render: $rendered"
  [[ $missing -eq 0 ]] || echo "## Fix the MISSING references before --apply: the new pods would hit CreateContainerConfigError."
  exit 0
fi

[[ $missing -eq 0 ]] || { echo "Refusing to apply: MISSING references above." >&2; exit 1; }
echo "## Apply"
kubectl -n "$ns" apply -f "$rendered"
for d in $(yq -r 'select(.kind == "Deployment") | .metadata.name' "$rendered" | grep -v '^---'); do
  kubectl -n "$ns" rollout status "deploy/$d" --timeout=300s
done
echo "## Applied. Argo reports Synced on its next refresh (about 3 min); a Sync in the Argo UI then clears the old failed operation."
